"""Wiki: link pages whose links after a code fence were never recorded

Before 0087 gave wiki bodies ``\\n`` line endings, a code fence closed by a line
ending in ``\\r\\n`` was read as running to the end of the page, so the
``[[links]]`` after it got no ``wiki_page_links`` row and the pages they name no
backlink. 0087 rewrote the bodies without the rows. This adds the ones missing,
for every page that has both a fence and a link.

Rows are only added, and only between pages that exist: a link naming no page
yet stays one to be created, as it does until the page is next saved. A second
run finds nothing to add, and a downgrade leaves the rows, which the older
version would have made too.

Revision ID: 4e7b2d9c6a15
Revises: 8a3f6c1e9d57
Create Date: 2026-12-24 00:00:00.000000+00:00

"""
import logging
import uuid
from typing import Any, Sequence, Union

from alembic import op
from sqlalchemy import bindparam, inspect, text

from backend.migrations._frozen.wiki_secret_links import (
    is_embed,
    iter_links,
    parse_target,
    slugify,
)


revision: str = "4e7b2d9c6a15"
down_revision: Union[str, None] = "8a3f6c1e9d57"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

logger = logging.getLogger("grimoire.db")

# Bodies read at a time.
_BATCH = 500


def _targets(body: str, ids: set, by_slug: dict) -> set:
    """The ids of the campaign's pages ``body`` links to."""
    found = set()
    for match in iter_links(body):
        target = match.group(1).strip()
        if not target or is_embed(target):
            continue
        link = parse_target(target)
        if link.page_id:
            if link.page_id in ids:
                found.add(link.page_id)
        elif link.title:
            page_id = by_slug.get(slugify(link.title))
            if page_id:
                found.add(page_id)
    return found


def _missing(bind: Any, page_ids: list, pages: dict) -> list:
    """The link rows the pages ``page_ids`` lack."""
    existing: dict = {}
    for source, target in bind.execute(
        text(
            "SELECT source_page_id, target_page_id FROM wiki_page_links "
            "WHERE source_page_id IN :ids"
        ).bindparams(bindparam("ids", expanding=True)),
        {"ids": page_ids},
    ):
        existing.setdefault(source, set()).add(target)
    rows = []
    for page_id, campaign, body in bind.execute(
        text("SELECT id, campaign_id, body FROM wiki_pages WHERE id IN :ids").bindparams(
            bindparam("ids", expanding=True)
        ),
        {"ids": page_ids},
    ):
        ids, by_slug = pages[campaign]
        wanted = _targets(body or "", ids, by_slug) - {page_id} - existing.get(page_id, set())
        rows += [
            {"id": str(uuid.uuid4()), "campaign": campaign, "source": page_id, "target": target}
            for target in sorted(wanted)
        ]
    return rows


def upgrade() -> None:
    bind = op.get_bind()
    if not {"wiki_pages", "wiki_page_links"} <= set(inspect(bind).get_table_names()):
        return
    fenced = [
        row[0]
        for row in bind.execute(
            text(
                "SELECT id FROM wiki_pages WHERE body LIKE :link "
                "AND (body LIKE :ticks OR body LIKE :tildes)"
            ),
            {"link": "%[[%", "ticks": "%```%", "tildes": "%~~~%"},
        )
    ]
    if not fenced:
        return
    # Each campaign's pages, by id and by slug, as a link finds them.
    pages: dict = {}
    for page_id, campaign, slug in bind.execute(
        text("SELECT id, campaign_id, slug FROM wiki_pages")
    ):
        ids, by_slug = pages.setdefault(campaign, (set(), {}))
        ids.add(page_id)
        by_slug.setdefault(slug, page_id)

    added = 0
    for start in range(0, len(fenced), _BATCH):
        rows = _missing(bind, fenced[start : start + _BATCH], pages)
        if rows:
            bind.execute(
                text(
                    "INSERT INTO wiki_page_links (id, campaign_id, source_page_id, target_page_id) "
                    "VALUES (:id, :campaign, :source, :target)"
                ),
                rows,
            )
        added += len(rows)
    if added:
        logger.info(f"{added} wiki link(s) after a code fence recorded")


def downgrade() -> None:
    # The rows are right for the older version too.
    pass
