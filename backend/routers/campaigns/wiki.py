"""Wiki page endpoint handlers — the campaign-building notebook.

Pages hold markdown bodies and link to each other with `[[Page Title]]` syntax,
optionally pinned to a page id and/or a heading —
`[[Page Title:id-<page_id>:#Heading]]`. See `wikilinks.py` for the target grammar.
Grimoire content is embedded inline as `[[book:<id>]]`, `[[book:<id>:<page>]]`,
`[[map:<id>]]`, `[[token:<id>]]`, or `[[audio:<id>]]` — those are rendered by the frontend and are
not tracked as page-to-page links. On every save we re-parse the body, auto-create
stub pages for unknown *unpinned* `[[Page Title]]` targets, and rebuild backlink rows.

The permission checks, link-graph rebuilding, and slug helpers these handlers
lean on live in ``_wiki_helpers.py``; they are re-exported here so importers of
``.wiki`` are unaffected by that split.
"""

import datetime

from fastapi import Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ...auth import CurrentUser, get_current_user
from ...config import get_db
from ...events import note_sharing_changes
from ...models import User, WikiPage, WikiPageHidden, WikiPageLink, WikiPageShare
from ._helpers import (
    assert_not_archived,
    assert_not_locked,
    can_view,
    escape_player_pipes,
    extract_snippet,
    get_campaign_or_404,
    merge_gm_secrets,
    require_known_users,
    strip_gm_secrets,
)
from ._schemas import WikiPageCreate, WikiPageUpdate, WikiReorder
from ._writable import ACCESS_DISABLED, ARCHIVED, writable_while
from ._wiki_maps import (
    MAP_PAGE_TYPE,
    apply_map_choice,
    pinned_source_ids,
    pins_for,
    resolve_page_map,
)
from ._wiki_helpers import (
    PageAccess,
    _ensure_unique_slug,
    _page_summary,
    _rebuild_link_rows,
    _resolve_parent,
    _single_page_shares,
    acts_as_author,
    can_delete_page,
    can_edit_page,
    can_view_page,
    check_page_title,
    hidden_page_ids,
    is_page_hidden,
    links_openly_to,
    page_visible,
    parse_page_link_titles,
    rebuild_links,
    rewrite_inbound_titles,
)
from .wiki_trash import trash_page
from ...text.wikilinks import extract_headings, slugify
from ...services.campaigns.wiki_history import (
    page_audience,
    purge_expired_trash,
    record_revision,
)
from ...services.sql_like import contains, ilike

# The page types a client may create or switch a page to.
_PAGE_TYPES = ("note", "session", MAP_PAGE_TYPE)

__all__ = [
    "slugify",
    "parse_page_link_titles",
    "rebuild_links",
    "list_pages",
    "reorder_pages",
    "get_page",
    "create_page",
    "update_page",
    "apply_page_update",
    "delete_page",
    "hide_page",
    "unhide_page",
    "search_pages",
    "page_titles",
]



def _has_children(db, page: WikiPage) -> bool:
    return db.query(WikiPage.id).filter_by(parent_id=page.id).first() is not None


def list_pages(
    campaign_id: str,
    mine: bool = Query(False, description="Only pages this user authored"),
    include_hidden: bool = Query(False, description="Include pages this user hid"),
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    c = get_campaign_or_404(db, campaign_id)
    if not can_view(c, current_user, db):
        raise HTTPException(403, "Not a member of this campaign")
    access = PageAccess(db, c, current_user, campaign_checked=True)
    pages = db.query(WikiPage).filter_by(campaign_id=campaign_id).all()
    visible = [p for p in pages if access.can_view(p)]
    if mine:
        visible = [p for p in visible if p.created_by_id == current_user.id]
    hidden = hidden_page_ids(db, campaign_id, current_user.id, campaign=c)
    parents = {p.parent_id for p in pages if p.parent_id}
    if not include_hidden:
        visible = [p for p in visible if p.id not in hidden]
    # Manual order first; fall back to title for pages never reordered.
    visible.sort(key=lambda p: (p.sort_order or 0, (p.title or "").lower()))
    return [
        {
            **_page_summary(p),
            "can_edit": access.can_edit(p),
            "can_delete": can_delete_page(
                p, c, current_user, visible=True, has_children=p.id in parents
            ),
            "is_hidden": p.id in hidden,
            "is_mine": p.created_by_id == current_user.id,
            # Reclassifying is an edit, so it needs write access as well.
            "can_classify": acts_as_author(p, c, current_user) and access.can_edit(p),
        }
        for p in visible
    ]


def reorder_pages(
    campaign_id: str,
    data: WikiReorder,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Apply a new manual order, expressed relative to what this user can see.

    ``sort_order`` is global but a user only ever sees a subset of the campaign's
    pages, so their submitted list cannot be written as absolute positions —
    doing that would renumber pages they can't see and shuffle the wiki for
    everyone else. Instead we treat the submission as an ordering *of the slots
    the movable pages already occupy*: collect those pages' current sort_order
    values, then redeal them in the requested order. Every other page — invisible
    to this user, or visible but not writable by them — keeps the exact
    sort_order it had, so its position relative to the untouched pages is
    preserved.

    A user needs write access to move a page (issue #232): a page they may read
    but not edit is skipped and holds its slot.
    """
    c = get_campaign_or_404(db, campaign_id)
    if not can_view(c, current_user, db):
        raise HTTPException(403, "Not a member of this campaign")
    assert_not_archived(c)

    by_id = {
        p.id: p for p in db.query(WikiPage).filter_by(campaign_id=campaign_id).all()
    }
    # The pages this user actually may move, in the order they asked for.
    # Duplicates and unknown/forbidden ids are dropped rather than rejected, so a
    # stale client list still applies as far as it legitimately can.
    access = PageAccess(db, c, current_user, campaign_checked=True)
    seen: set = set()
    movable = []
    for pid in data.ordered_ids:
        p = by_id.get(pid)
        if p is not None and p.id not in seen and access.can_view(p) and access.can_edit(p):
            seen.add(p.id)
            movable.append(p)

    # The slots those pages hold today, redealt in the requested order: the same
    # set of positions comes back out, just assigned to different pages, so every
    # page outside `movable` keeps its position relative to them.
    #
    # The stored values are not necessarily distinct — pages start life at
    # sort_order 0 and only diverge once something reorders them — and identical
    # slots cannot express an ordering. So we deal *ranks* over the occupied
    # range rather than the raw values: take the lowest slot as the base and
    # number upward from it. Where the slots were already distinct this
    # reproduces them exactly; where they collided it separates them without
    # reaching past the range those pages already covered.
    slots = sorted(p.sort_order or 0 for p in movable)
    previous = None
    for slot, p in zip(slots, movable):
        # Walk the sorted slots in step with the requested order, forcing each
        # one strictly above the last. Distinct slots pass through untouched
        # (gaps included, so pages this user can't see that sat between them stay
        # between them); a run of equal ones fans out into consecutive values.
        p.sort_order = slot if previous is None or slot > previous else previous + 1
        previous = p.sort_order

    db.commit()
    return {"ok": True}


def get_page(
    campaign_id: str, page_id: str, current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    c = get_campaign_or_404(db, campaign_id)
    page = db.query(WikiPage).filter_by(id=page_id, campaign_id=campaign_id).first()
    if not page:
        raise HTTPException(404, "Page not found")
    if not can_view_page(page, c, current_user, db):
        raise HTTPException(403, "Not authorised to view this page")

    # Authorship decides who may *classify* a page (see update_page). It
    # deliberately does not decide who sees ||secrets||, which are the GM's
    # alone — see is_gm below.
    is_author = page.created_by_id == current_user.id
    classifies = acts_as_author(page, c, current_user)
    can_edit = can_edit_page(page, c, current_user, db)
    # ||...|| spans are GM-only: a device for hiding text from players inside an
    # otherwise shared page, so it is keyed on campaign ownership and nothing
    # else. A player authoring a page does not get to keep secrets in it — not
    # from the GM, and not from the other players.
    is_gm = c.owner_id == current_user.id
    all_users = {u.id: u for u in db.query(User).all()}
    author = all_users.get(page.created_by_id or "")

    # Backlinks: other pages that link here, filtered to what the viewer can see.
    # A map page with a pin here says so ("pinned on Sword Coast"); the pin
    # itself may still be one this viewer can't see, but the link is the map
    # page's, and they can see that. A link written only inside the GM's
    # ||secrets|| is the GM's to see: anyone else reads the page without it.
    backlink_rows = db.query(WikiPageLink).filter_by(target_page_id=page.id).all()
    pinned_on = pinned_source_ids(db, page.id)
    source_ids = [row.source_page_id for row in backlink_rows]
    sources = (
        db.query(WikiPage).filter(WikiPage.id.in_(source_ids)).all() if source_ids else []
    )
    by_id = {src.id: src for src in sources}
    access = PageAccess(db, c, current_user, campaign_checked=True)
    backlinks = []
    for source_id in source_ids:
        src = by_id.get(source_id)
        if not src or not access.can_view(src):
            continue
        if (
            not is_gm
            and src.id not in pinned_on
            and "||" in (src.body or "")
            and not links_openly_to(src.body or "", page)
        ):
            continue
        backlinks.append({**_page_summary(src), "via_pin": src.id in pinned_on})

    # Share lists are the author's to see and set; to anyone else they'd leak who
    # else holds access to a page they merely read.
    shares = (
        db.query(WikiPageShare).filter_by(page_id=page.id).all()
        if page.visibility == "members" and classifies
        else []
    )

    return {
        "id": page.id,
        "campaign_id": campaign_id,
        "title": page.title,
        "slug": page.slug,
        # ||...|| spans are GM-only. The GM gets the raw body; everyone else
        # gets it fully stripped — no secret text and no marker, so a player
        # never learns a secret exists or where. A later save re-weaves the
        # stored secrets back by position (merge_gm_secrets). (Personal
        # campaigns only ever have the owner as a viewer, so nothing is
        # stripped.)
        "body": page.body if is_gm else strip_gm_secrets(page.body or ""),
        "visibility": page.visibility,
        "page_type": page.page_type,
        "session_date": page.session_date,
        "parent_id": page.parent_id,
        "icon": page.icon,
        "icon_color": page.icon_color,
        "created_by_id": page.created_by_id,
        "created_by_name": (author.display_name or author.username) if author else None,
        "can_edit": can_edit,
        "can_delete": can_delete_page(
            page, c, current_user, visible=True, has_children=_has_children(db, page)
        ),
        "is_mine": is_author,
        # Who may change the page's visibility and sharing (see update_page).
        "can_classify": classifies and can_edit,
        # Matches the list endpoint: a personal campaign never reports a page as
        # hidden, whatever rows are on disk.
        "is_hidden": c.is_gm_campaign and is_page_hidden(db, page.id, current_user.id),
        "shared_user_ids": [s.user_id for s in shares],
        "shared_write_user_ids": [s.user_id for s in shares if s.can_write],
        "backlinks": backlinks,
        "map": resolve_page_map(db, page, c, current_user),
        "pins": pins_for(db, c, page, current_user),
        "updated_at": page.updated_at.isoformat() if page.updated_at else None,
    }


def _apply_shares(db, page: WikiPage, user_ids, write_user_ids=None) -> None:
    """Replace a page's share rows.

    `user_ids` is the read set and `write_user_ids` the subset that also gets
    write. Granting write implies read, so a user named only in the write list is
    still given a row — the caller doesn't have to list them twice.

    The author is never given a share row: their access comes from authorship and
    a row would just be a second source of truth to keep consistent.
    """
    db.query(WikiPageShare).filter_by(page_id=page.id).delete()
    if page.visibility != "members":
        return
    writers = set(write_user_ids or [])
    for uid in require_known_users(db, set(user_ids or []) | writers):
        if uid == page.created_by_id:
            continue
        db.add(WikiPageShare(page_id=page.id, user_id=uid, can_write=uid in writers))


def create_page(
    campaign_id: str,
    data: WikiPageCreate,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    c = get_campaign_or_404(db, campaign_id)
    if not can_view(c, current_user, db):
        raise HTTPException(403, "Not a member of this campaign")
    assert_not_locked(c, db)

    # Every visibility is open to every member now: a player can keep a self-only
    # note or share one with named people exactly as the GM can (issue #232).
    # What the levels *mean* is per-author, so no owner check is needed here.
    visibility = data.visibility or "gm"
    if visibility not in ("gm", "group", "members"):
        raise HTTPException(400, "Invalid visibility")
    # A personal campaign has exactly one viewer, so the levels are meaningless
    # there and the UI hides them entirely. Everything is stored as "gm"
    # (author-only) rather than trusting whatever a client sent, so the column
    # can't hold a value the owner has no control to see or undo. Converting the
    # campaign to a group one later leaves these pages private to the GM, which
    # is the safe direction.
    # An autosaved page is for its author until they save it themselves.
    if not c.is_gm_campaign or data.autosave:
        visibility = "gm"

    title = check_page_title(data.title)
    slug = _ensure_unique_slug(db, campaign_id, slugify(title))
    if data.session_date:
        try:
            datetime.date.fromisoformat(data.session_date)
        except ValueError:
            raise HTTPException(400, "session_date must be YYYY-MM-DD")

    parent_id = _resolve_parent(
        db, campaign_id, data.parent_id, campaign=c, user=current_user
    )

    # ||pipes|| a player typed become literal text, exactly as on update: the
    # secret mechanism is the GM's, and a player must never store one — least of
    # all on a page whose next read would then hide it from them. There is no
    # merge step here because a brand-new page has no stored secrets yet.
    body = data.body or ""
    if c.owner_id != current_user.id:
        body = escape_player_pipes(body)

    page = WikiPage(
        campaign_id=campaign_id,
        title=title,
        slug=slug,
        body=body,
        visibility=visibility,
        page_type=data.page_type if data.page_type in _PAGE_TYPES else "note",
        session_date=data.session_date,
        created_by_id=current_user.id,
        parent_id=parent_id,
        icon=(data.icon or None),
        icon_color=(data.icon_color or None),
    )
    apply_map_choice(db, c, page, current_user, data.map_id, data.map_file_id)
    db.add(page)
    db.flush()
    # The author sets their own share list, whoever they are.
    _apply_shares(db, page, data.shared_user_ids, data.shared_write_user_ids)
    if data.autosave:
        _rebuild_link_rows(db, campaign_id, page)
    else:
        rebuild_links(db, c, page, current_user)
    # The page's first revision, so its first edit can be undone.
    record_revision(db, page, current_user.id)
    db.commit()
    db.refresh(page)
    return _page_summary(page)


def _claim_authorless(page: WikiPage, user: CurrentUser) -> None:
    """Make the campaign owner the author of an author-less page they reclassify.

    Visibility is author-relative: an author-less `gm` page, or a `members`
    page not shared with the owner, would be one nobody can read - the owner
    included - the moment it was saved. As its author they keep it.
    """
    if page.created_by_id is None:
        page.created_by_id = user.id


def update_page(
    campaign_id: str,
    page_id: str,
    data: WikiPageUpdate,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return apply_page_update(campaign_id, page_id, data, current_user, db)


def apply_page_update(
    campaign_id: str,
    page_id: str,
    data: WikiPageUpdate,
    current_user: CurrentUser,
    db: Session,
    *,
    coalesce: bool = True,
):
    """Save a page as `update_page` does. A change to its title or text is
    recorded in its history, folded into the editor's last revision with
    `coalesce` (see `record_revision`); restoring a version passes False."""
    c = get_campaign_or_404(db, campaign_id)
    page = db.query(WikiPage).filter_by(id=page_id, campaign_id=campaign_id).first()
    if not page:
        raise HTTPException(404, "Page not found")
    if not can_edit_page(page, c, current_user, db):
        raise HTTPException(403, "Not authorised to edit this page")
    assert_not_archived(c)

    # Who may *classify* the page is narrower than who may edit its text: only
    # the author moves it between visibility levels or changes who it is shared
    # with. Otherwise anyone with write access to a public page could reclassify
    # it as their own self-only note and take it away from everyone else. The
    # campaign owner stands in for an author whose account is gone.
    is_author = acts_as_author(page, c, current_user)
    # Separate from authorship: ||secrets|| are the GM's regardless of who wrote
    # the page they sit in.
    is_gm = c.owner_id == current_user.id

    # Text others can read is published by saving it, never while it is being
    # typed: half a sentence, or a secret not yet wrapped in ||pipes||. The
    # editor only autosaves author-only pages; this catches one opened up since.
    if (
        data.autosave
        and c.is_gm_campaign
        and (page.visibility != "gm" or (data.visibility or "gm") != "gm")
    ):
        raise HTTPException(409, "A page other people can see is not autosaved")
    if data.base_body is not None:
        # Compared as this caller reads and writes the page: a player's copy has
        # no secrets in it, and their own pipes were escaped when stored.
        if is_gm:
            unchanged = (page.body or "") == data.base_body
        else:
            unchanged = strip_gm_secrets(page.body or "") == escape_player_pipes(data.base_body)
        if not unchanged:
            raise HTTPException(412, "This page was changed somewhere else")

    before = {
        "title": page.title,
        "body": page.body or "",
        "visibility": page.visibility,
        "shared_with": page_audience(db, page),
        "saved_at": page.updated_at,
    }
    renamed_from = None
    if data.title is not None:
        new_title = data.title.strip() or "Untitled"
        if new_title != page.title:
            # Checked only on a change, so a page an older version let through
            # with one of these characters can still be saved under its name.
            new_title = check_page_title(new_title)
            renamed_from = page.title
            page.title = new_title
            page.slug = _ensure_unique_slug(db, campaign_id, slugify(new_title), exclude_id=page.id)
    if data.body is not None:
        if is_gm:
            page.body = data.body
        else:
            # Two things happen to a player's submission, in this order.
            #
            # First, any ||pipes|| *they* typed are escaped to literal text. The
            # editor only offers the secret button to the GM, but a player can
            # still type the characters, and honouring them would store a real
            # secret that the next read strips from its own author's view —
            # they'd write a sentence, save, and watch it disappear.
            #
            # Then the GM's stored secrets are re-woven in. A player never
            # received those (they're stripped on read), so their body has none
            # and storing it verbatim would delete the GM's hidden notes. This
            # matters far more now that a public page is editable by the whole
            # group (issue #233): any player may be the one saving over a
            # GM-authored page. Escaping first is what keeps the two apart — by
            # the time secrets are re-inserted, the only ||...|| spans in the
            # body are the GM's own.
            page.body = merge_gm_secrets(page.body or "", escape_player_pipes(data.body))
    # Personal campaigns have no visibility levels at all (see create_page), so a
    # change is ignored rather than rejected: the client has no control to have
    # sent it from, and a 400 would only turn a harmless no-op into an error.
    if (
        data.visibility is not None
        and data.visibility != page.visibility
        and c.is_gm_campaign
    ):
        if data.visibility not in ("gm", "group", "members"):
            raise HTTPException(400, "Invalid visibility")
        if not is_author:
            raise HTTPException(403, "Only the page's author can change its visibility")
        _claim_authorless(page, current_user)
        note_sharing_changes(db, page)
        page.visibility = data.visibility
    if data.session_date is not None:
        page.session_date = data.session_date or None
    if data.page_type is not None and data.page_type in _PAGE_TYPES:
        page.page_type = data.page_type
    apply_map_choice(db, c, page, current_user, data.map_id, data.map_file_id)
    # Only an actual *re-nest* is validated. _resolve_parent requires write
    # access to the destination, so re-checking a parent the page already sits
    # under would refuse an edit to a child whose parent the user cannot write —
    # a group page under a GM-only parent, say — even though nothing moved
    # (issue #386, same shape as the sharing gate below).
    if data.parent_id is not None and (data.parent_id or None) != page.parent_id:
        page.parent_id = _resolve_parent(
            db,
            campaign_id,
            data.parent_id,
            page_id=page.id,
            campaign=c,
            user=current_user,
        )
    if data.icon is not None:
        page.icon = data.icon or None
    if data.icon_color is not None:
        page.icon_color = data.icon_color or None

    if (data.shared_user_ids is not None or data.shared_write_user_ids is not None):
        # Either list alone is a full replacement of the pair, so fall back to
        # what's stored for whichever one the client didn't send.
        existing = db.query(WikiPageShare).filter_by(page_id=page.id).all()
        reads = (
            data.shared_user_ids
            if data.shared_user_ids is not None
            else [s.user_id for s in existing]
        )
        writes = (
            data.shared_write_user_ids
            if data.shared_write_user_ids is not None
            else [s.user_id for s in existing if s.can_write]
        )
        # Gate on an actual *change*, not on the fields merely being present:
        # the editor resends both lists on every save, so a non-author with
        # legitimate write access (a group page, or a members page they were
        # granted write on) would otherwise be refused their own edit — the
        # exact collaboration issue #233 opened up (issue #386). The visibility
        # check above compares against the stored value for the same reason.
        #
        # Normalise both sides the way _apply_shares stores them before
        # comparing: write implies read, and the author never gets a row of
        # their own. Without that, a client faithfully echoing back what it was
        # given reads as a diff and trips the 403 it was meant to avoid.
        def _normalised(read_ids, write_ids):
            writers = set(write_ids or [])
            readers = (set(read_ids or []) | writers) - {page.created_by_id}
            return readers, writers - {page.created_by_id}

        if _normalised(reads, writes) != _normalised(
            [s.user_id for s in existing], [s.user_id for s in existing if s.can_write]
        ):
            if not is_author:
                raise HTTPException(403, "Only the page's author can change its sharing")
            _claim_authorless(page, current_user)
            note_sharing_changes(db, page)
            _apply_shares(db, page, reads, writes)
    # If no longer members-visibility, drop any stale shares.
    if page.visibility != "members":
        db.query(WikiPageShare).filter_by(page_id=page.id).delete()

    if renamed_from is not None:
        # Follow the rename into the bodies that link here, so inbound
        # [[Old Title]] text doesn't go stale or dangling (issue #287). Done
        # after this save's visibility and sharing, so the new title only
        # reaches pages whose readers can see the page as it is now.
        rewrite_inbound_titles(db, c, page, renamed_from)

    if data.autosave:
        _rebuild_link_rows(db, campaign_id, page)
    else:
        rebuild_links(db, c, page, current_user)
    if page.title != before["title"] or (page.body or "") != before["body"]:
        record_revision(db, page, current_user.id, before=before, coalesce=coalesce)
    db.commit()
    db.refresh(page)
    return _page_summary(page)


def delete_page(
    campaign_id: str, page_id: str, current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    c = get_campaign_or_404(db, campaign_id)
    # Someone removed from the campaign deletes nothing in it, the pages they
    # wrote included - as they can no longer read or edit them either.
    if not can_view(c, current_user, db):
        raise HTTPException(403, "Not a member of this campaign")
    page = db.query(WikiPage).filter_by(id=page_id, campaign_id=campaign_id).first()
    if not page:
        return
    # Deletion is the author's — not every member's just because the page is
    # publicly editable (issue #232), and the campaign owner's only for a page
    # whose author is gone or an empty one (see can_delete_page). Anyone else
    # who wants it gone from their view hides it instead.
    visible = page_visible(page, current_user.id, _single_page_shares(db, page, current_user.id))
    if not can_delete_page(
        page, c, current_user, visible=visible, has_children=_has_children(db, page)
    ):
        raise HTTPException(403, "Not authorised to delete this page")
    assert_not_archived(c)
    # Drop per-user hidden rows for this page; nothing else references it once
    # the link rows below are gone.
    db.query(WikiPageHidden).filter_by(page_id=page_id).delete()
    # Re-parent any children to this page's parent so subtrees aren't orphaned
    # (deleting a "category" page lifts its pages a level instead of nuking them).
    db.query(WikiPage).filter_by(campaign_id=campaign_id, parent_id=page_id).update(
        {WikiPage.parent_id: page.parent_id}, synchronize_session=False
    )
    # Pages that linked here need their link rows recomputed once this page is
    # gone — an unpinned [[Title]] may now resolve elsewhere (or become a stub on
    # their next save), and a pinned one goes broken. Collect them before the rows
    # are dropped.
    inbound_source_ids = [
        row.source_page_id
        for row in db.query(WikiPageLink).filter_by(target_page_id=page_id).all()
        if row.source_page_id != page_id
    ]
    # The page goes to the trash, whole, before anything about it changes.
    # Pins pointing here are unlinked, made GM-only or removed on the way, so
    # that none hidden with this page shows up once it is gone; the trash notes
    # which, to put them back on a restore. Their map pages' link rows to this
    # page go with the rest just below.
    purge_expired_trash(db, campaign_id)
    trash_page(db, c, page, current_user)
    # Drop link rows referencing this page from either side.
    db.query(WikiPageLink).filter(
        (WikiPageLink.source_page_id == page_id)
        | (WikiPageLink.target_page_id == page_id)
    ).delete(synchronize_session=False)
    db.delete(page)
    db.flush()
    # Re-resolve the referencing pages against the post-delete state. This only
    # rebuilds link rows; it deliberately does not auto-create stubs for the page
    # just deleted, since resolve/rebuild treats a now-missing target as broken
    # unless the link was unpinned (in which case recreating the page by that
    # title relinks it naturally).
    for src in (
        db.query(WikiPage).filter(WikiPage.id.in_(inbound_source_ids)).all()
        if inbound_source_ids
        else []
    ):
        _rebuild_link_rows(db, campaign_id, src)
    db.commit()


# Hiding is per-user decluttering and writes nothing to the campaign itself.
@writable_while(ARCHIVED, ACCESS_DISABLED)
def hide_page(
    campaign_id: str,
    page_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Hide a page from this user's own view.

    Per-user decluttering, so it is available on any page the user can see —
    including one they cannot edit or delete, which is the whole point: a player
    facing fifty GM pages can put the ones they don't need away without touching
    anybody else's wiki. Hiding a parent hides its subtree (resolved on read, see
    `hidden_page_ids`), so only the row for the page the user clicked is stored.

    Deliberately open on a locked campaign: hiding writes nothing to the
    campaign's content, and an archived campaign is still one you might want to
    tidy.

    Refused in a personal campaign, where the feature has no premise: the only
    notes to hide are your own, and deleting already covers those. The UI offers
    no control there, so this is closing the API behind it rather than a rule a
    user could trip over.
    """
    c = get_campaign_or_404(db, campaign_id)
    page = db.query(WikiPage).filter_by(id=page_id, campaign_id=campaign_id).first()
    if not page:
        raise HTTPException(404, "Page not found")
    if not can_view_page(page, c, current_user, db):
        raise HTTPException(403, "Not authorised to view this page")
    if not c.is_gm_campaign:
        raise HTTPException(409, "Personal campaigns do not support hidden pages")
    if not is_page_hidden(db, page_id, current_user.id):
        db.add(WikiPageHidden(page_id=page_id, user_id=current_user.id))
        db.commit()
    return {"ok": True, "hidden": True}


@writable_while(ARCHIVED, ACCESS_DISABLED)
def unhide_page(
    campaign_id: str,
    page_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Restore a page this user had hidden.

    Only clears the user's own row. A page hidden because an ancestor is hidden
    has no row of its own, so un-hiding it individually is a no-op — the ancestor
    is what has to come back.

    Unlike `hide_page`, this is *not* refused in a personal campaign. Rows can
    predate the campaign becoming personal or the guard existing at all, and
    refusing here would strand them: the page would stay hidden with nothing in
    the UI or API able to bring it back. Clearing state is always safe.
    """
    c = get_campaign_or_404(db, campaign_id)
    if not can_view(c, current_user, db):
        raise HTTPException(403, "Not a member of this campaign")
    db.query(WikiPageHidden).filter_by(page_id=page_id, user_id=current_user.id).delete()
    db.commit()
    return {"ok": True, "hidden": False}


def search_pages(
    campaign_id: str,
    q: str = Query(..., min_length=1, max_length=200),
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    c = get_campaign_or_404(db, campaign_id)
    if not can_view(c, current_user, db):
        raise HTTPException(403, "Not a member of this campaign")
    term = contains(q)
    pages = (
        db.query(WikiPage)
        .filter(
            WikiPage.campaign_id == campaign_id,
            (ilike(WikiPage.title, term)) | (ilike(WikiPage.body, term)),
        )
        .all()
    )
    is_gm = c.owner_id == current_user.id
    hidden = hidden_page_ids(db, campaign_id, current_user.id, campaign=c)
    access = PageAccess(db, c, current_user, campaign_checked=True)
    results = []
    for p in pages:
        if not access.can_view(p):
            continue
        if p.id in hidden:
            continue
        # Hide ||...|| spans from players: search and snippet over the stripped
        # body so a secret can't leak via a body-only match.
        body = p.body or "" if is_gm else strip_gm_secrets(p.body or "")
        if (
            not is_gm
            and q.lower() not in (p.title or "").lower()
            and q.lower() not in body.lower()
        ):
            continue
        d = _page_summary(p)
        d["snippet"] = extract_snippet(body, q) if body else ""
        results.append(d)
    results.sort(key=lambda r: (r["title"] or "").lower())
    return {"results": results, "query": q}


def page_titles(
    campaign_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Page list backing the `[[link]]` autocomplete.

    Each entry carries the page id and its headings so the editor can offer both
    `[[Title]]` and `[[Title:#Heading]]` completions, plus `ambiguous` — true when
    another visible page shares this slug. The editor appends `:id-<id>` only for
    ambiguous titles, keeping ordinary links readable while still being able to
    address a colliding page at all (issue #287).

    GM-only spans are stripped from players' bodies before headings are read, so
    a heading hidden inside `||...||` can't leak through the autocomplete.
    """
    c = get_campaign_or_404(db, campaign_id)
    if not can_view(c, current_user, db):
        raise HTTPException(403, "Not a member of this campaign")
    is_gm = c.owner_id == current_user.id
    access = PageAccess(db, c, current_user, campaign_checked=True)
    pages = db.query(WikiPage).filter_by(campaign_id=campaign_id).all()
    visible = [p for p in pages if access.can_view(p)]

    # A title is ambiguous when another visible page *normalizes* to the same slug
    # — the stored slugs differ ("ancient-ruins" vs "ancient-ruins-2"), so compare
    # on the title's own slug rather than the stored one.
    base_counts: dict[str, int] = {}
    for p in visible:
        key = slugify(p.title)
        base_counts[key] = base_counts.get(key, 0) + 1

    # Immediate parent's title, so the autocomplete can tell same-named pages
    # apart ("Ancient Ruins (Northlands)"). Resolved against the *visible* pages
    # only: a parent this user can't see must not leak through the suggestion
    # list, and reads as top-level instead.
    visible_titles = {p.id: p.title for p in visible}

    return [
        {
            "id": p.id,
            "title": p.title,
            "slug": p.slug,
            "ambiguous": base_counts.get(slugify(p.title), 0) > 1,
            "parent_title": visible_titles.get(p.parent_id) if p.parent_id else None,
            "headings": extract_headings(
                (p.body or "") if is_gm else strip_gm_secrets(p.body or "")
            ),
        }
        for p in visible
    ]
