"""Make GM-only the stub pages that only the GM's secrets and GM-only pins point at.

``hide_secret_stubs`` is migration 0084's pass; ``hide_stubs_gm_pages_link`` is
0088's narrower one, for databases that ran an earlier 0084 which counted a
link on a GM-only page as one in the open. Never edited: a later revision that
needs other rules gets a module of its own.

A page qualifies when it is still a stub - an empty note at the top level with
no icon, date or subpages, shared with nobody - in a group campaign, not
already GM-only, and at least one page or pin points at it, all of them only
from inside a secret, from a page only its author reads, or as a GM-only pin,
and at least one of them is a secret: a GM-only pin, or a link inside a secret
on a page others can read. It becomes GM-only and the campaign owner's.

In 0084 that includes a stub a player made: an empty page has nothing of
theirs but its title, and a player's save re-creating a stub the GM linked
inside a secret made it in their name, with the secret's subject as its title -
those are the pages it is for, and nothing tells one made that way from one a
player titled themselves. Anything else stays as it is: a page also linked in
the open, written in or shared, is not for this to hide.

A second run finds nothing to do.
"""

import logging
from typing import Any

from sqlalchemy import bindparam, inspect, text

from .wiki_secret_links import open_link_keys

logger = logging.getLogger("grimoire.db")

_TABLES = {"campaigns", "wiki_pages", "wiki_page_links", "wiki_page_shares", "wiki_map_pins"}


def _column(bind: Any, sql: str) -> set:
    return {row[0] for row in bind.execute(text(sql))}


def _candidates(bind: Any) -> list:
    """(id, slug, campaign, author, owner) of every stub in a group campaign
    that others can read."""
    parents = _column(bind, "SELECT DISTINCT parent_id FROM wiki_pages WHERE parent_id IS NOT NULL")
    shared = _column(bind, "SELECT DISTINCT page_id FROM wiki_page_shares")
    rows = bind.execute(
        text(
            "SELECT p.id, p.slug, p.body, p.campaign_id, p.created_by_id, c.owner_id "
            "FROM wiki_pages p JOIN campaigns c ON c.id = p.campaign_id "
            "WHERE c.is_gm_campaign = :yes "
            "AND p.page_type = 'note' AND p.visibility <> 'gm' "
            "AND p.parent_id IS NULL "
            "AND (p.icon IS NULL OR p.icon = '') "
            "AND (p.icon_color IS NULL OR p.icon_color = '') "
            "AND (p.session_date IS NULL OR p.session_date = '')"
        ),
        {"yes": True},
    )
    return [
        (page_id, slug, campaign, author, owner)
        for page_id, slug, body, campaign, author, owner in rows
        if not (body or "").strip() and page_id not in parents and page_id not in shared
    ]


def _pointers(bind: Any, ids: set) -> tuple[dict, dict]:
    """For each page in ``ids``: the pages linking it, and its pins' visibilities."""
    sources: dict = {}
    for target, source in bind.execute(
        text("SELECT target_page_id, source_page_id FROM wiki_page_links")
    ):
        if target in ids and source != target:
            sources.setdefault(target, set()).add(source)
    pins: dict = {}
    for target, visibility in bind.execute(
        text("SELECT target_page_id, visibility FROM wiki_map_pins WHERE target_page_id IS NOT NULL")
    ):
        if target in ids:
            pins.setdefault(target, []).append(visibility)
    return sources, pins


def _open_keys_in(bind: Any, campaign_ids: set) -> dict:
    """Each campaign's open links on pages others can read, as ``open_link_keys``.

    Read from the bodies rather than ``wiki_page_links``, whose rows were built
    before 0087 rewrote line endings, and so may miss a link a misread code
    fence used to hide.
    """
    keys: dict = {campaign: set() for campaign in campaign_ids}
    if not keys:
        return keys
    rows = bind.execute(
        text(
            "SELECT campaign_id, body FROM wiki_pages "
            "WHERE visibility <> 'gm' AND body <> '' AND campaign_id IN :ids"
        ).bindparams(bindparam("ids", expanding=True)),
        {"ids": sorted(keys)},
    )
    for campaign, body in rows:
        keys[campaign] |= open_link_keys(body)
    return keys


def _hide(bind: Any, *, narrow: bool) -> int:
    if not _TABLES <= set(inspect(bind).get_table_names()):
        return 0
    candidates = _candidates(bind)
    if narrow:
        # A page someone other than the owner wrote is left to them: that 0084
        # took one is no reason to take more in a fix-up of it.
        candidates = [row for row in candidates if row[3] in (None, row[4])]
    if not candidates:
        return 0
    sources, pins = _pointers(bind, {row[0] for row in candidates})

    # Each linking page's visibility, and its open links, read once however
    # many stubs it links: None when every link on it is in the open, an empty
    # set when none is.
    visibility: dict = {}
    open_keys: dict = {}

    def read(source: str) -> None:
        row = bind.execute(
            text("SELECT body, visibility FROM wiki_pages WHERE id = :id"), {"id": source}
        ).first()
        body = (row[0] if row else None) or ""
        visibility[source] = row[1] if row is not None else None
        if visibility[source] == "gm":
            # Only its author reads a GM-only page, so a link on it names
            # the stub to nobody else.
            open_keys[source] = set()
        else:
            # A body with no secret has every link in the open.
            open_keys[source] = open_link_keys(body) if "||" in body else None

    def linked_openly(source: str, page_id: str, slug: str) -> bool:
        if source not in open_keys:
            read(source)
        keys = open_keys[source]
        return keys is None or ("id", page_id) in keys or ("slug", slug) in keys

    def gm_page_links(source: str) -> bool:
        if source not in visibility:
            read(source)
        return visibility[source] == "gm"

    campaign_keys: dict = {}
    if narrow:
        # Only the stubs the earlier 0084 missed: a GM-only page links them.
        candidates = [
            row for row in candidates if any(gm_page_links(s) for s in sources.get(row[0], ()))
        ]
        campaign_keys = _open_keys_in(bind, {row[2] for row in candidates})

    hidden = 0
    for page_id, slug, campaign, _author, owner in candidates:
        linking = sources.get(page_id, set())
        pin_levels = pins.get(page_id, [])
        if not linking and not pin_levels:
            continue
        if any(level != "gm" for level in pin_levels):
            continue
        if any(linked_openly(source, page_id, slug) for source in linking):
            continue
        # Some secret must name it: a GM-only pin, or a link inside a secret on
        # a page others read. A stub only GM-only pages link - one the GM made
        # for the players to fill, say - is readable by someone's choice.
        if "gm" not in pin_levels and not any(
            not gm_page_links(source) for source in linking
        ):
            continue
        if narrow and (
            ("id", page_id) in campaign_keys[campaign] or ("slug", slug) in campaign_keys[campaign]
        ):
            continue
        bind.execute(
            text("UPDATE wiki_pages SET visibility = 'gm', created_by_id = :owner WHERE id = :id"),
            {"id": page_id, "owner": owner},
        )
        hidden += 1
    if hidden:
        logger.info(f"{hidden} wiki stub page(s) only the GM's secrets or pins point at made GM-only")
    return hidden


def hide_secret_stubs(bind: Any) -> int:
    """0084: make each qualifying stub GM-only and its campaign owner's; return how many."""
    return _hide(bind, narrow=False)


def hide_stubs_gm_pages_link(bind: Any) -> int:
    """0088: as ``hide_secret_stubs``, for only the stubs a GM-only page links.

    Those are what an earlier 0084 left readable. A stub someone other than the
    campaign owner wrote is left alone, and so is one any page others can read
    links in the open, read from the bodies themselves.
    """
    return _hide(bind, narrow=True)
