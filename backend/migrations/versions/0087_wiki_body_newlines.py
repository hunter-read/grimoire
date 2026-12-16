"""Wiki: store page, version, trash and template bodies with \\n line endings

A body written through the API or imported from a Windows or Obsidian file kept
its ``\\r\\n`` line endings, and some of the parsing done on a body read those
differently from ``\\n`` ones - a code fence's closing line among them. Bodies
are now stored with ``\\n`` endings whatever wrote them; this does the same for
the ones already stored, turning each ``\\r\\n``, and each lone ``\\r``, into
``\\n``.

Only rows holding a ``\\r`` are read and rewritten, so a second run finds
nothing to do. Nothing records which bodies had other endings, so a downgrade
leaves them as they are.

Revision ID: 42b966b62e14
Revises: 8d4f2a6c1e93
Create Date: 2026-12-16 00:00:00.000000+00:00

"""
import logging
from typing import Sequence, Union

from alembic import op
from sqlalchemy import bindparam, inspect, text


revision: str = "42b966b62e14"
down_revision: Union[str, None] = "8d4f2a6c1e93"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

logger = logging.getLogger("grimoire.db")

# Bodies read and rewritten at a time.
_BATCH = 500

_TABLES = ("wiki_pages", "wiki_page_revisions", "wiki_trashed_pages", "wiki_templates")


def _normalized(body: str) -> str:
    return body.replace("\r\n", "\n").replace("\r", "\n")


def upgrade() -> None:
    bind = op.get_bind()
    present = set(inspect(bind).get_table_names())
    changed = 0
    for table in _TABLES:
        if table not in present:
            continue
        # The ids first, then the bodies a batch at a time, so a large wiki is
        # never held in memory whole.
        ids = [
            row[0]
            for row in bind.execute(
                text(f"SELECT id FROM {table} WHERE body LIKE :cr"), {"cr": "%\r%"}
            )
        ]
        for start in range(0, len(ids), _BATCH):
            batch = bind.execute(
                text(f"SELECT id, body FROM {table} WHERE id IN :ids").bindparams(
                    bindparam("ids", expanding=True)
                ),
                {"ids": ids[start : start + _BATCH]},
            ).fetchall()
            for row_id, body in batch:
                bind.execute(
                    text(f"UPDATE {table} SET body = :body WHERE id = :id"),
                    {"body": _normalized(body), "id": row_id},
                )
        changed += len(ids)
    if changed:
        logger.info(f"{changed} wiki body/bodies given \\n line endings")


def downgrade() -> None:
    # Which bodies had \r\n endings is not kept.
    pass
