"""Wiki page helpers: permissions, link rebuilding, and slug resolution.

Split out of ``wiki.py`` (which was 980 lines) so the endpoint handlers there
read as handlers. This module holds the logic they lean on: who may view, edit,
or delete a page; which pages a user has hidden; and the `[[Page Title]]` link
graph that is rebuilt on every save. See ``wikilinks.py`` for the target grammar.
"""

from bisect import bisect_right
from typing import Optional

from fastapi import HTTPException
from ...auth import CurrentUser
from ...models import WikiPage, WikiPageHidden, WikiPageLink, WikiPageShare
from ...services.campaigns.schedule import parse_iso_date
from ._helpers import campaign_secrets, can_view, is_gm, runs_now, strip_gm_secrets
from ...text.gm_secrets import is_for_all_gms, secret_spans
from ...text.wikilinks import (
    MAX_TITLE_LENGTH,
    LinkTarget,
    build_target,
    clean_title,
    is_embed,
    link_key,
    parse_page_links,
    parse_target,
    slugify,
    sub_links,
    sub_links_at,
    title_is_linkable,
)


def check_page_title(title: Optional[str]) -> str:
    """A submitted page title, stripped, or a 400 if a `[[link]]` can't hold it."""
    title = (title or "").strip() or "Untitled"
    if not title_is_linkable(title):
        raise HTTPException(400, "A page title can't contain |, [, ] or a line break")
    if len(title) > MAX_TITLE_LENGTH:
        raise HTTPException(422, f"A page title can be at most {MAX_TITLE_LENGTH} characters")
    return title


def check_session_date(value: Optional[str]) -> Optional[str]:
    """A submitted session date, None for none, or a 400 if it isn't a date.

    Every way a page gets one comes through here: created, updated or imported.
    """
    if not value:
        return None
    if parse_iso_date(value) is None:
        raise HTTPException(400, "session_date must be YYYY-MM-DD")
    return value


def parse_page_link_titles(body: str) -> list:
    """Return the distinct page-title targets referenced by [[...]] in body.

    Kept as a thin title-only view over `parse_page_links` for callers (and tests)
    that only care about which titles a body mentions.
    """
    return [link.title for link in parse_page_links(body)]


def _share_for(db, page: WikiPage, user_id: str):
    """The share row granting `user_id` access to `page`, if any."""
    return db.query(WikiPageShare).filter_by(page_id=page.id, user_id=user_id).first()


def page_shares(db, campaign_id: str, user_id: str) -> dict[str, bool]:
    """Every page in the campaign shared with `user_id`: page id -> may write.

    One query for the whole campaign, so a list can decide each page's
    visibility in memory with `page_visible` / `page_editable` instead of
    asking the database once per page.
    """
    rows = (
        db.query(WikiPageShare.page_id, WikiPageShare.can_write)
        .join(WikiPage, WikiPage.id == WikiPageShare.page_id)
        .filter(WikiPage.campaign_id == campaign_id, WikiPageShare.user_id == user_id)
        .all()
    )
    return {page_id: bool(can_write) for page_id, can_write in rows}


def page_visible(
    page: WikiPage, user_id: str, shares: dict[str, bool], *, runs_it: bool = False
) -> bool:
    """Who may read a page, for a user already known to have campaign access.

    The author always can. Beyond that, visibility decides:

    - ``group`` ("Public")  — every campaign viewer.
    - ``members`` ("Private") — the users the author shared it with.
    - ``gms`` ("All GMs") — everyone who runs the campaign (`runs_it`).
    - ``gm`` ("author only") — nobody else, *including the campaign's GMs*.

    That last one is the change from the original model, where ``gm`` meant "the
    campaign owner" rather than "the author" and so the GM read every page in the
    campaign. It is now symmetric: a GM's own notes are labelled "GM only" and a
    player's are labelled "Self only", but both mean the same thing — only the
    person who wrote it. A GM who wants to read a player's note needs it shared
    with them (issue #232).

    `shares` is the user's `page_shares` (only the keys are read here). Pure:
    the caller checks campaign access once, which is what makes a list of
    pages cost a fixed number of queries.
    """
    if page.created_by_id == user_id:
        return True
    if page.visibility == "group":
        return True
    if page.visibility == "members":
        return page.id in shares
    if page.visibility == "gms":
        return runs_it
    return False  # gm / self-only, and this user isn't the author


def page_editable(
    page: WikiPage, user_id: str, shares: dict[str, bool], *, acts_as_gm: bool = False
) -> bool:
    """Who may edit a page, for a user already known to have campaign access.

    The author always can. A ``group`` page is editable by every campaign viewer,
    which is what makes a shared party knowledge base work (issue #233), and a
    ``gms`` page by every GM who may act as one (`acts_as_gm`, from `runs_now`),
    as they prepare the game together. A
    ``members`` page is editable by the users the author granted *write* to —
    write implies read, so a write share is also a view share. Campaign ownership
    alone grants nothing here: the GM cannot edit a player's page unless the
    player shared write access with them.
    """
    if page.created_by_id == user_id:
        return True
    if page.visibility == "group":
        return True
    if page.visibility == "members":
        return shares.get(page.id, False)
    if page.visibility == "gms":
        return acts_as_gm
    return False


class PageAccess:
    """One user's read/write access to one campaign's pages, decided in memory.

    Built once per request: campaign access is checked once and the user's
    shares are loaded in one query, so filtering any number of pages adds no
    further queries. Someone without campaign access sees and edits nothing,
    so the author of a page in a campaign they were since removed from doesn't
    keep a back door to it.
    """

    def __init__(self, db, campaign, user: CurrentUser, *, campaign_checked: bool = False) -> None:
        """`campaign_checked` says the caller has just required campaign access
        (and refused with a 403 without it), so it isn't asked for again."""
        self.user_id = user.id
        self.allowed = campaign_checked or can_view(campaign, user, db)
        self.shares = page_shares(db, campaign.id, user.id) if self.allowed else {}
        # What they read as a GM, and whether they may change it: a GM whose own
        # campaign access is off does only the first.
        self.runs_it = self.allowed and is_gm(db, campaign, user.id)
        self.acts_as_gm = self.runs_it and runs_now(db, campaign, user)

    def can_view(self, page: WikiPage) -> bool:
        return self.allowed and page_visible(
            page, self.user_id, self.shares, runs_it=self.runs_it
        )

    def can_edit(self, page: WikiPage) -> bool:
        return self.allowed and page_editable(
            page, self.user_id, self.shares, acts_as_gm=self.acts_as_gm
        )


def _single_page_shares(db, page: WikiPage, user_id: str) -> dict[str, bool]:
    """`page_shares` narrowed to one page, queried only when its visibility needs it."""
    if page.visibility != "members" or page.created_by_id == user_id:
        return {}
    share = _share_for(db, page, user_id)
    return {page.id: bool(share.can_write)} if share is not None else {}


def can_view_page(page: WikiPage, campaign, user: CurrentUser, db) -> bool:
    """Whether `user` may read one page: campaign access, then `page_visible`.

    For a single page. Anything filtering a list of pages builds a
    `PageAccess` instead, which asks the database a fixed number of times.
    """
    if not can_view(campaign, user, db):
        return False
    return page_visible(
        page,
        user.id,
        _single_page_shares(db, page, user.id),
        # Asked only when the page's visibility needs it, here and below.
        runs_it=page.visibility == "gms" and is_gm(db, campaign, user.id),
    )


def can_edit_page(page: WikiPage, campaign, user: CurrentUser, db) -> bool:
    """Whether `user` may edit one page: campaign access, then `page_editable`."""
    if not can_view(campaign, user, db):
        return False
    return page_editable(
        page,
        user.id,
        _single_page_shares(db, page, user.id),
        acts_as_gm=page.visibility == "gms" and runs_now(db, campaign, user),
    )


def acts_as_author(page: WikiPage, user: CurrentUser, *, runs_it: bool) -> bool:
    """Whether `user` decides who sees `page`, as its author does.

    The author does. Once the author's account is gone - a guest removed from
    the campaign, a deleted user - the page's ``created_by_id`` is cleared, and
    the campaign's GMs (`runs_it`) stand in for them, so the page is never left
    with nobody able to delete it or change who sees it. To let them change it,
    pass `runs_now`; `is_gm` is enough for what an author may read.
    """
    if page.created_by_id is None:
        return runs_it
    return page.created_by_id == user.id


def is_stub_page(page: WikiPage, *, has_children: bool) -> bool:
    """Whether `page` is still what an unknown `[[link]]` creates: an empty note
    at the top level, with no icon, date or subpages - nothing anyone added."""
    return (
        page.page_type == "note"
        and not (page.body or "").strip()
        and not page.parent_id
        and not page.icon
        and not page.icon_color
        and not page.session_date
        and not has_children
    )


def can_delete_page(
    page: WikiPage, user: CurrentUser, *, acts_as_gm: bool, visible: bool, has_children: bool
) -> bool:
    """Whether `user`, already known to have campaign access, may delete a page.

    Deliberately narrower than editing: a player must not be able to delete a
    GM's page just because it is public and therefore editable, and a GM must
    not be able to delete a player's page, or another GM's, either. Anyone who merely wants it out
    of their way can hide it instead.

    Two cases go to the campaign's GMs (`acts_as_gm`, from `runs_now`), on a page
    they can see (`visible`): a
    page whose author is gone (see `acts_as_author`), and a stub
    (`is_stub_page`), which holds nothing to lose - so the pages someone's
    `[[links]]` created can be cleared away. An author-less page no GM
    can read stays with the people it was shared with.
    """
    if page.created_by_id == user.id:
        return True
    if not acts_as_gm or not visible:
        return False
    return page.created_by_id is None or is_stub_page(page, has_children=has_children)


def is_page_hidden(db, page_id: str, user_id: str) -> bool:
    return (
        db.query(WikiPageHidden).filter_by(page_id=page_id, user_id=user_id).first()
        is not None
    )


def hidden_page_ids(db, campaign_id: str, user_id: str, campaign=None) -> set:
    """Ids this user has hidden, expanded to include every descendant.

    Hiding a parent hides its subtree. That is resolved here rather than stored
    per descendant, so moving a page out of a hidden subtree un-hides it and a
    page created under a hidden parent is hidden from the start.

    Given a `campaign`, a personal one always resolves to nothing hidden: the
    feature does not exist there and `hide_page` refuses. Rows can still be on
    disk from before that guard, or from when the campaign was a group one, and
    honouring them would drop pages from the list with no UI able to bring them
    back. Applied here rather than at each caller so no read path can forget it.
    """
    if campaign is not None and not campaign.is_gm_campaign:
        return set()
    rows = (
        db.query(WikiPageHidden.page_id)
        .join(WikiPage, WikiPage.id == WikiPageHidden.page_id)
        .filter(WikiPage.campaign_id == campaign_id, WikiPageHidden.user_id == user_id)
        .all()
    )
    roots = {r[0] for r in rows}
    if not roots:
        return roots

    children: dict = {}
    for pid, parent_id in (
        db.query(WikiPage.id, WikiPage.parent_id)
        .filter(WikiPage.campaign_id == campaign_id)
        .all()
    ):
        if parent_id:
            children.setdefault(parent_id, []).append(pid)

    out = set(roots)
    stack = list(roots)
    while stack:
        for child in children.get(stack.pop(), []):
            if child not in out:
                out.add(child)
                stack.append(child)
    return out


def _numbered_slug(base_slug: str, n: int) -> str:
    """``base_slug`` with ``-n`` added, kept as wide as the column at most."""
    suffix = f"-{n}"
    return base_slug[: MAX_TITLE_LENGTH - len(suffix)] + suffix


def _ensure_unique_slug(
    db, campaign_id: str, base_slug: str, exclude_id: Optional[str] = None
) -> str:
    slug = base_slug
    n = 2
    while True:
        q = db.query(WikiPage).filter_by(campaign_id=campaign_id, slug=slug)
        if exclude_id:
            q = q.filter(WikiPage.id != exclude_id)
        if q.first() is None:
            return slug
        slug = _numbered_slug(base_slug, n)
        n += 1


class SlugAllocator:
    """Hand out unique slugs for a batch of new pages in one campaign.

    The same answers as calling `_ensure_unique_slug` once per page, after each
    earlier page was saved - but from one query for the campaign's slugs rather
    than one per suffix tried, which made a batch of same-titled pages cost a
    number of queries quadratic in its size. Each base slug remembers the last
    suffix it handed out: slugs are only ever added during the batch, so no
    smaller suffix can have come free since.
    """

    def __init__(self, db, campaign_id: str) -> None:
        rows = db.query(WikiPage.slug).filter_by(campaign_id=campaign_id)
        self._taken = {slug for (slug,) in rows}
        self._next: dict[str, int] = {}

    def __call__(self, base_slug: str) -> str:
        slug = base_slug
        if slug in self._taken:
            n = self._next.get(base_slug, 2)
            while _numbered_slug(base_slug, n) in self._taken:
                n += 1
            slug = _numbered_slug(base_slug, n)
            self._next[base_slug] = n + 1
        self._taken.add(slug)
        return slug


class LinkResolver:
    """Resolve parsed [[...]] targets to page ids in one campaign, from one query.

    Identity beats text: a link carrying `:id-` resolves by that id alone, so it
    keeps pointing at the same page across renames and title collisions (issue
    #287). A stale id (target deleted) resolves to None rather than silently
    falling back to the title, which would re-point the link at whatever page
    happens to hold that title now. An unpinned link resolves by its title's
    slug.

    Built once, it can serve several pages' rebuilds in one request - an
    import's - as `rebuild_links` adds each page it creates.
    """

    def __init__(self, db, campaign_id: str) -> None:
        self._ids: set[str] = set()
        self._by_slug: dict[str, str] = {}
        for page_id, slug in db.query(WikiPage.id, WikiPage.slug).filter_by(
            campaign_id=campaign_id
        ):
            self._ids.add(page_id)
            self._by_slug.setdefault(slug, page_id)

    def __call__(self, link: LinkTarget) -> Optional[str]:
        if link.page_id:
            return link.page_id if link.page_id in self._ids else None
        return self._by_slug.get(slugify(link.title))

    def add(self, page: WikiPage) -> None:
        """Count a page created since this was built."""
        self._ids.add(page.id)
        self._by_slug.setdefault(page.slug, page.id)


def links_to(body: str, page: WikiPage) -> bool:
    """Whether `body`, as somebody reads it, links to `page`.

    The same resolution as `LinkResolver`, against one known page, so it needs
    no query: a pinned link names the page's id, an unpinned one its slug.
    """
    for link in parse_page_links(body or ""):
        if (link.page_id == page.id) if link.page_id else (slugify(link.title) == page.slug):
            return True
    return False


def _pin_targets(db, page: WikiPage) -> set:
    """The pages a map page's pins link to, which count as its links too.

    Imported here rather than at the top: ``_wiki_maps`` builds on this module.
    """
    from ._wiki_maps import MAP_PAGE_TYPE, pin_link_target_ids

    if page.page_type != MAP_PAGE_TYPE:
        return set()
    return pin_link_target_ids(db, page) - {page.id}


def _rebuild_link_rows(db, campaign_id: str, page: WikiPage) -> None:
    """Recompute a page's outgoing link rows against pages that already exist.

    The no-side-effects half of `rebuild_links`: it never creates a target. Used
    when something *other* than a save invalidated a page's links (e.g. its target
    was deleted), where manufacturing a stub would be exactly the wrong response.
    """
    db.query(WikiPageLink).filter_by(source_page_id=page.id).delete()
    target_ids = _pin_targets(db, page)
    resolve = LinkResolver(db, campaign_id)
    for link in parse_page_links(page.body or ""):
        target_id = resolve(link)
        if target_id is not None and target_id != page.id:
            target_ids.add(target_id)
    for tid in target_ids:
        db.add(
            WikiPageLink(campaign_id=campaign_id, source_page_id=page.id, target_page_id=tid)
        )


# The most pages one save may create for `[[links]]` naming no page yet. Each is
# a row and an id, so a body of thousands of distinct links would otherwise turn
# one save into thousands of pages. Links past the cap stay as they are - shown
# as a page still to be created - and a later save creates the next ones.
MAX_NEW_PAGES_PER_SAVE = 50


def rebuild_links(
    db,
    campaign,
    page: WikiPage,
    current_user: CurrentUser,
    resolve: Optional[LinkResolver] = None,
) -> None:
    """Re-parse a page's body, auto-create stub targets, and rebuild backlink rows.

    Stub pages inherit the source page's visibility so a [[link]] in a group page
    doesn't silently create a GM-only target the players can't reach. A link
    that sits only inside a ||secret|| is read by whoever reads the secret, so
    its page is the GMs' when the secret is for all of them (and the page it is
    on is one they all read), and the saving GM's own otherwise. It is created
    only when somebody who reads the secret saves: a player, or another GM,
    saving the page never read the secret their save carries back in.

    Only an *unpinned* `[[Title]]` auto-creates its target. A link pinned with
    `:id-` names a page that already existed, so an unresolvable one means the
    target was deleted — resurrecting it as an empty stub is what silently
    duplicated pages after a delete or rename (issue #287). Those render as broken
    links instead. At most `MAX_NEW_PAGES_PER_SAVE` stubs are created.

    The link rows include links inside secrets, so their readers' backlinks and
    renames follow them; `get_page` leaves those out of anyone else's backlinks.

    `resolve` is a `LinkResolver` for the campaign shared by several calls in
    one request; one is built when none is given.
    """
    db.query(WikiPageLink).filter_by(source_page_id=page.id).delete()

    body = page.body or ""
    links = parse_page_links(body)
    open_keys: set = set()
    read_keys: set = set()
    shared_keys: set = set()
    if links and "||" not in body:
        open_keys = {link_key(link) for link in links}
    elif links:
        secrets = campaign_secrets(db, campaign)
        open_keys = {link_key(link) for link in parse_page_links(strip_gm_secrets(body))}
        read_keys = {
            link_key(link) for link in parse_page_links(secrets.read(body, current_user.id))
        }
        if page.visibility in ("group", "gms"):
            shared_keys = {
                link_key(link)
                for start, end in secret_spans(body)
                if is_for_all_gms(body[start:end])
                for link in parse_page_links(body[start:end])
            }
    if resolve is None:
        resolve = LinkResolver(db, campaign.id)
    allocate: Optional[SlugAllocator] = None
    stubs: list[WikiPage] = []

    target_ids = _pin_targets(db, page)
    for link in links:
        target_id = resolve(link)
        if target_id is not None:
            if target_id != page.id:
                target_ids.add(target_id)
            continue
        if link.page_id:
            continue  # stale pin — leave it broken rather than re-creating
        key = link_key(link)
        if key in open_keys:
            visibility = page.visibility
        elif key in read_keys:
            visibility = "gms" if key in shared_keys else "gm"
        else:
            continue
        if len(stubs) >= MAX_NEW_PAGES_PER_SAVE:
            continue
        # Nor can the stub's title be longer than a page's may be.
        title = clean_title(link.title) or "Untitled"
        if len(title) > MAX_TITLE_LENGTH:
            continue
        if allocate is None:
            allocate = SlugAllocator(db, campaign.id)
        # A link's title can still hold a `[` or a line break; the stub's
        # title can't, or renaming it would write them into other pages. It
        # resolves all the same, by slug.
        stub = WikiPage(
            campaign_id=campaign.id,
            title=title,
            slug=allocate(slugify(link.title)),
            body="",
            visibility=visibility,
            page_type="note",
            created_by_id=current_user.id,
        )
        db.add(stub)
        stubs.append(stub)
    if stubs:
        db.flush()
        for stub in stubs:
            resolve.add(stub)
            target_ids.add(stub.id)

    for tid in target_ids:
        db.add(
            WikiPageLink(campaign_id=campaign.id, source_page_id=page.id, target_page_id=tid)
        )


def _readers(page: WikiPage, shares: dict[str, set], gms: frozenset[str]) -> Optional[set]:
    """Who may read `page`: a set of user ids, or None for every campaign viewer.

    `page_visible` turned around. `shares` maps a page id to the users it is
    shared with, and `gms` is everyone who runs the campaign.
    """
    if page.visibility == "group":
        return None
    readers = {page.created_by_id} - {None}
    if page.visibility == "members":
        readers |= shares.get(page.id, set())
    elif page.visibility == "gms":
        readers |= gms
    return readers


def rewrite_inbound_titles(db, campaign, page: WikiPage, old_title: str) -> None:
    """After a rename, update the visible title in links pointing at this page.

    Walks the pages that link here and rewrites the title portion of each
    `[[...]]` whose target resolves to this page, leaving any `:id-` pin and
    `:#Heading` suffix (and any `|label`) untouched. Matching is by resolved
    identity, so a pinned link is rewritten precisely while an unpinned one is
    only touched when its old title actually resolved here.

    A page is rewritten only where everyone who reads it can read the renamed
    page too: the new title must not reach someone the page is hidden from. A
    link inside a ||secret|| is read by the secret's readers alone, so it is
    renamed when they can all see the page. Anywhere else an unpinned link keeps its old
    text but gains the page's `:id-` pin, so a later save doesn't re-point it
    at a new page made under the old title.

    Without this a rename leaves `[[Old Title]]` text everywhere — dangling if
    unpinned, merely stale if pinned (issue #287).
    """
    old_slug = slugify(old_title)
    if old_slug == slugify(page.title):
        return  # slug-equivalent rename (casing/punctuation); link text still resolves

    source_ids = [
        row.source_page_id
        for row in db.query(WikiPageLink).filter_by(target_page_id=page.id).all()
    ]
    if not source_ids:
        return
    shares: dict[str, set] = {}
    for share_page_id, user_id in db.query(WikiPageShare.page_id, WikiPageShare.user_id).filter(
        WikiPageShare.page_id.in_([page.id, *source_ids])
    ):
        shares.setdefault(share_page_id, set()).add(user_id)
    campaign_view = campaign_secrets(db, campaign)
    target_readers = _readers(page, shares, campaign_view.gm_ids)

    def retarget(m, keep_title: bool):
        """A link pointing at the renamed page under its new title - or, with
        `keep_title`, under the text it had, pinned to the page by id."""
        target, label = m.group(1), m.group(2)
        if is_embed(target):
            return m.group(0)
        link = parse_target(target)
        # Only rewrite links that actually point at the renamed page.
        if link.page_id:
            if link.page_id != page.id or keep_title:
                return m.group(0)
        elif slugify(link.title) != old_slug:
            return m.group(0)
        if keep_title:
            new_target = build_target(link.title, page.id, link.heading)
        else:
            new_target = build_target(page.title, link.page_id, link.heading)
        return f"[[{new_target}|{label}]]" if label else f"[[{new_target}]]"

    def renamed(m):
        return retarget(m, keep_title=False)

    def pinned(m):
        return retarget(m, keep_title=True)

    for src in db.query(WikiPage).filter(WikiPage.id.in_(source_ids)).all():
        # A fence's `[[...]]` was never a link to this page; leave the code be.
        body = src.body or ""
        updated = sub_links(renamed, body)
        if updated == body:
            continue
        seen_before = strip_gm_secrets(body)
        src_readers = _readers(src, shares, campaign_view.gm_ids)
        if target_readers is None or (
            src_readers is not None and src_readers <= target_readers
        ):
            # The rewrite must change the links and nothing else a player
            # reads: what they see afterwards has to be what they saw before
            # with the same rewrite applied. A body where it would re-pair the
            # GM's ||secret|| markers keeps its old link text instead, as a
            # stale title is the lesser harm (weave_secrets holds edits to
            # the same rule).
            if len(secret_spans(updated)) == len(secret_spans(body)) and strip_gm_secrets(
                updated
            ) == sub_links(renamed, seen_before):
                src.body = updated
            continue
        # Someone reads this page who can't read the renamed one. The links
        # they read keep their text, pinned so a later save doesn't re-point
        # them at a new page under the old title. Those inside a secret take
        # the new title when everyone who reads the secret can read the page.
        # (`target_readers` is a set here: a page everyone reads was handled above.)
        secrets = [
            (start, end, campaign_view.readers(body[start:end]) <= target_readers)
            for start, end in secret_spans(body)
        ]
        starts = [start for start, _, _ in secrets]

        def follows(at: int) -> bool:
            i = bisect_right(starts, at) - 1
            return i >= 0 and at < secrets[i][1] and secrets[i][2]

        def placed(m, at):
            return renamed(m) if follows(at) else pinned(m)

        updated = sub_links_at(placed, body)
        if len(secret_spans(updated)) != len(secrets):
            continue
        if updated != body and strip_gm_secrets(updated) == sub_links(pinned, seen_before):
            src.body = updated


def _resolve_parent(
    db, campaign_id: str, parent_id, page_id: Optional[str] = None, campaign=None, user=None
):
    """Validate a parent-page id for this campaign. Empty string moves to root.

    Returns the resolved id (or None), raising 400 if the parent is unknown, in a
    different campaign, the page itself, or one of its own descendants (which would
    create a cycle).

    When `campaign` and `user` are supplied, also enforces that the user may
    *write* the parent: a page must not be nested under one the user only reads,
    which would otherwise let anyone graft children onto someone else's private
    page (issue #232). An unreadable parent is reported as "invalid" rather than
    "forbidden" so the response doesn't confirm that a hidden page exists.
    """
    if parent_id in (None, ""):
        return None
    parent = (
        db.query(WikiPage).filter_by(id=parent_id, campaign_id=campaign_id).first()
    )
    if not parent:
        raise HTTPException(400, "Invalid parent page")
    if campaign is not None and user is not None:
        if not can_view_page(parent, campaign, user, db):
            raise HTTPException(400, "Invalid parent page")
        if not can_edit_page(parent, campaign, user, db):
            raise HTTPException(403, "Not authorised to add pages under this page")
    if page_id is not None:
        if parent_id == page_id:
            raise HTTPException(400, "A page cannot be its own parent")
        # Walk up from the candidate parent; if we reach this page, it's a cycle.
        seen = set()
        cur = parent
        while cur is not None and cur.parent_id:
            if cur.parent_id == page_id:
                raise HTTPException(400, "Cannot move a page under its own descendant")
            if cur.parent_id in seen:
                break  # defensive: pre-existing cycle, don't loop forever
            seen.add(cur.parent_id)
            cur = db.query(WikiPage).filter_by(id=cur.parent_id).first()
    return parent.id


def _page_summary(p: WikiPage) -> dict:
    return {
        "id": p.id,
        "title": p.title,
        "slug": p.slug,
        "visibility": p.visibility,
        "page_type": p.page_type,
        "session_date": p.session_date,
        "parent_id": p.parent_id,
        "icon": p.icon,
        "icon_color": p.icon_color,
        "sort_order": p.sort_order,
        "updated_at": p.updated_at.isoformat() if p.updated_at else None,
    }
