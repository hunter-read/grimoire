"""Make GM-only the stub pages that only the GM's secrets and GM-only pins point at.

Run by migration 0084, and again by 0088 for databases that ran an earlier
0084 which counted a link from a GM-only page as one in the open. Never
edited: a later revision that needs other rules gets a module of its own.

A page qualifies when it is still a stub - an empty note at the top level with
no icon, date or subpages, shared with nobody - in a group campaign, not
already GM-only, and at least one page or pin points at it, all of them only
from inside a secret, from a page only its author reads, or as a GM-only pin.
It becomes GM-only and the campaign owner's.

That includes a stub a player made: an empty page has nothing of theirs but its
title, and a player's save re-creating a stub the GM linked inside a secret
made it in their name, with the secret's subject as its title - those are the
pages this is for, and nothing tells one made that way from one a player titled
themselves. Anything else stays as it is: a page also linked in the open,
written in or shared, is not for this to hide.

A second run finds nothing to do.
"""

import logging
from typing import Any

from sqlalchemy import inspect, text

from .wiki_secret_links import open_link_keys

logger = logging.getLogger("grimoire.db")

_TABLES = {"campaigns", "wiki_pages", "wiki_page_links", "wiki_page_shares", "wiki_map_pins"}


def _column(bind: Any, sql: str) -> set:
    return {row[0] for row in bind.execute(text(sql))}


def _candidates(bind: Any) -> list:
    """(id, slug, owner) of every stub in a group campaign that others can read."""
    parents = _column(bind, "SELECT DISTINCT parent_id FROM wiki_pages WHERE parent_id IS NOT NULL")
    shared = _column(bind, "SELECT DISTINCT page_id FROM wiki_page_shares")
    rows = bind.execute(
        text(
            "SELECT p.id, p.slug, p.body, c.owner_id FROM wiki_pages p "
            "JOIN campaigns c ON c.id = p.campaign_id "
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
        (page_id, slug, owner)
        for page_id, slug, body, owner in rows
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


def hide_secret_stubs(bind: Any) -> int:
    """Make each qualifying stub GM-only and its campaign owner's; return how many."""
    if not _TABLES <= set(inspect(bind).get_table_names()):
        return 0
    candidates = _candidates(bind)
    if not candidates:
        return 0
    sources, pins = _pointers(bind, {page_id for page_id, _, _ in candidates})

    # Each linking page's open links, read once however many stubs it links:
    # None when every link on it is in the open, an empty set when none is.
    open_keys: dict = {}

    def linked_openly(source: str, page_id: str, slug: str) -> bool:
        if source not in open_keys:
            row = bind.execute(
                text("SELECT body, visibility FROM wiki_pages WHERE id = :id"), {"id": source}
            ).first()
            body = (row[0] if row else None) or ""
            if row is not None and row[1] == "gm":
                # Only its author reads a GM-only page, so a link on it names
                # the stub to nobody else.
                open_keys[source] = set()
            else:
                # A body with no secret has every link in the open.
                open_keys[source] = open_link_keys(body) if "||" in body else None
        keys = open_keys[source]
        return keys is None or ("id", page_id) in keys or ("slug", slug) in keys

    hidden = 0
    for page_id, slug, owner in candidates:
        linking = sources.get(page_id, set())
        pin_levels = pins.get(page_id, [])
        if not linking and not pin_levels:
            continue
        if any(level != "gm" for level in pin_levels):
            continue
        if any(linked_openly(source, page_id, slug) for source in linking):
            continue
        bind.execute(
            text("UPDATE wiki_pages SET visibility = 'gm', created_by_id = :owner WHERE id = :id"),
            {"id": page_id, "owner": owner},
        )
        hidden += 1
    if hidden:
        logger.info(f"{hidden} wiki stub page(s) only the GM's secrets or pins point at made GM-only")
    return hidden
