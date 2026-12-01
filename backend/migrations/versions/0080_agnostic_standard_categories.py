"""Books: standard category names in the system-agnostic collection

The system-agnostic collection filed a book under its subfolder's name as it
stood, so ``Maps/`` gave ``maps`` where every other system's ``Maps/`` gives
``map``. Moving a file there and setting its category to ``map`` never agreed,
and the relocation that followed a category change flattened books out of their
series folders (issue #1013). A subfolder named after a standard category now
gives that category, so the books already filed under the plural spelling take
the standard one. A rescan would not do it: it re-reads a book's category only
when the book changes system.

Only the exact folder-name slugs of the standard categories are rewritten. Any
other heading (``osr-zines``, ``dungeon-maps``) is a category of its own and is
left alone.

Revision ID: 2b8e6d4a9c17
Revises: 7c4e2a9f1b63
Create Date: 2026-12-01 00:00:00.000000+00:00

"""
import logging
from typing import Sequence, Union

from alembic import op
from sqlalchemy import inspect, text


revision: str = "2b8e6d4a9c17"
down_revision: Union[str, None] = "7c4e2a9f1b63"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

logger = logging.getLogger("grimoire.db")

# The slug each plural standard folder name gave, and the category it names now.
# Frozen: a later change to the category vocabulary needs a revision of its own.
_RENAMES = {
    "supplements": "supplement",
    "adventures": "adventure",
    "character-sheets": "character-sheet",
    "maps": "map",
    "handouts": "handout",
    "homebrews": "homebrew",
    "starter-sets": "starter-set",
    "magazines": "magazine",
}


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(inspect(bind).get_table_names())
    if not {"books", "game_systems"} <= tables:
        return
    changed = 0
    for old, new in _RENAMES.items():
        # The boolean is bound rather than written as 1/TRUE, so the same
        # statement runs on SQLite and PostgreSQL.
        result = bind.execute(
            text(
                "UPDATE books SET category = :new WHERE category = :old AND game_system_id IN "
                "(SELECT id FROM game_systems WHERE is_system_agnostic = :yes)"
            ),
            {"new": new, "old": old, "yes": True},
        )
        changed += result.rowcount or 0
    if changed:
        logger.info(
            f"{changed} system-agnostic book(s) moved to the standard category their "
            "folder names"
        )


def downgrade() -> None:
    # The old spelling came from the folder name; the old scanner would write it
    # again for any book it re-homes, and nothing else depended on it.
    pass
