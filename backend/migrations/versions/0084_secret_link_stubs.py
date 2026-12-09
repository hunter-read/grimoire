"""Wiki: make GM-only the stub pages that only the GM's secrets and pins point at

A `[[link]]` the GM wrote inside a ||secret|| used to create its page with the
visibility of the page it sat in, so a public page's secret made a public stub
that named what the secret was about - as did a GM-only pin given a new title
on a public map. A player's save could also re-create such a stub, in their
name, after it was deleted. New stubs like these are now GM-only; this does the
same for the ones already made.

A page qualifies when it is still a stub - an empty note at the top level with
no icon, date or subpages, shared with nobody - in a group campaign, not
already GM-only, and at least one page or pin points at it, all of them only
from inside a secret or as a GM-only pin. It becomes GM-only and the campaign
owner's: they are the only one who ever saw what names it. Anything else stays
as it is: a page also linked in the open, written in or shared, is not for
this to hide.

A second run finds nothing to do.

Revision ID: 3c7a9e1f5b28
Revises: 3c7e9a1d5b62
Create Date: 2026-12-09 00:00:00.000000+00:00

"""
import logging
from typing import Sequence, Union

from alembic import op
from sqlalchemy import inspect, text

from backend.migrations._frozen.wiki_secret_links import open_link_keys


revision: str = "3c7a9e1f5b28"
down_revision: Union[str, None] = "3c7e9a1d5b62"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

logger = logging.getLogger("grimoire.db")

_TABLES = {"campaigns", "wiki_pages", "wiki_page_links", "wiki_page_shares", "wiki_map_pins"}


def _column(bind, sql: str, params=None) -> set:
    return {row[0] for row in bind.execute(text(sql), params or {})}


def _candidates(bind) -> list:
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


def _pointers(bind, ids: set) -> tuple[dict, dict]:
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


def upgrade() -> None:
    bind = op.get_bind()
    if not _TABLES <= set(inspect(bind).get_table_names()):
        return
    candidates = _candidates(bind)
    if not candidates:
        return
    sources, pins = _pointers(bind, {page_id for page_id, _, _ in candidates})

    # Each linking page's open links, read once however many stubs it links.
    open_keys: dict = {}

    def linked_openly(source: str, page_id: str, slug: str) -> bool:
        if source not in open_keys:
            row = bind.execute(
                text("SELECT body FROM wiki_pages WHERE id = :id"), {"id": source}
            ).first()
            body = (row[0] if row else None) or ""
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


def downgrade() -> None:
    # Which stubs were public before, and who made them, is not kept.
    pass
