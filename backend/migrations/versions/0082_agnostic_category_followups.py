"""Books: finish moving the system-agnostic collection onto standard categories

0080 moved the collection's books from the plural spellings (``maps``) to the
standard categories (``map``). Two things did not follow.

Folder tags. A ``book_folders`` row is keyed ``{system_id}/{category}/{sub}``
and matched against the books' category, so one left on ``maps`` tags nothing
once its books are ``map``. Each agnostic system's rows move to the category
their books moved to; a row the new path already has takes the old row's tags
as well.

A restricted plural. 0080 leaves a plural category an admin restricted where it
is, and the scanner now keeps filing that folder's books under it. Books it
filed between the two, under the standard category, go back to the plural
their folder spells, so the restriction covers them as it covers the rest.

Both steps find nothing to do on a second run.

Revision ID: 8f3b1e6c2d95
Revises: 5d1a8c3e7b40
Create Date: 2026-12-02 00:00:00.000000+00:00

"""
import json
import logging
import re
from typing import Sequence, Union

from alembic import op
from sqlalchemy import JSON, bindparam, inspect, text


revision: str = "8f3b1e6c2d95"
down_revision: Union[str, None] = "5d1a8c3e7b40"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

logger = logging.getLogger("grimoire.db")

# Frozen from 0080.
_RENAMES = {
    "cores": "core",
    "supplements": "supplement",
    "adventures": "adventure",
    "character-sheets": "character-sheet",
    "maps": "map",
    "handouts": "handout",
    "homebrews": "homebrew",
    "starter-sets": "starter-set",
    "magazines": "magazine",
}
_RESTRICTIONS_KEY = "restricted_categories"
_RESTRICTING_LEVELS = ("gm", "admin")


def _restricted(bind, tables: set) -> set:
    """The category slugs an admin has restricted app-wide."""
    if "app_settings" not in tables:
        return set()
    row = bind.execute(
        text("SELECT value FROM app_settings WHERE key = :key"), {"key": _RESTRICTIONS_KEY}
    ).first()
    try:
        raw = json.loads(row[0]) if row and row[0] else {}
    except (ValueError, TypeError):
        return set()
    if not isinstance(raw, dict):
        return set()
    return {k for k, level in raw.items() if level in _RESTRICTING_LEVELS}


def _slug(name: str) -> str:
    """A folder name as a category slug, for the plain names in ``_RENAMES``."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def _tags(value) -> list:
    """A ``book_folders.tags`` value as a list, however the driver returned it."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return []
    return list(value) if isinstance(value, list) else []


def _move_folder_tags(bind, agnostic: set, renames: dict) -> int:
    """Re-key agnostic systems' folder tag rows from each old category to its new one."""
    rows = {
        path: (row_id, tags)
        for row_id, path, tags in bind.execute(text("SELECT id, path, tags FROM book_folders"))
    }
    write = text("UPDATE book_folders SET path = :path, tags = :tags WHERE id = :id").bindparams(
        bindparam("tags", type_=JSON)
    )
    moved = 0
    for path, (row_id, tags) in sorted(rows.items()):
        system_id, _, rest = path.partition("/")
        old, _, sub = rest.partition("/")
        if system_id not in agnostic or old not in renames or not sub:
            continue
        target = f"{system_id}/{renames[old]}/{sub}"
        kept = rows.get(target)
        if kept is None:
            bind.execute(write, {"id": row_id, "path": target, "tags": _tags(tags)})
            rows[target] = (row_id, tags)
        else:
            merged = _tags(kept[1])
            merged += [t for t in _tags(tags) if t not in merged]
            bind.execute(write, {"id": kept[0], "path": target, "tags": merged})
            bind.execute(text("DELETE FROM book_folders WHERE id = :id"), {"id": row_id})
            rows[target] = (kept[0], merged)
        moved += 1
    return moved


def _restore_restricted(bind, agnostic: set, restricted: set) -> int:
    """Put books filed under a standard category back on the restricted plural
    their folder spells."""
    fixed = 0
    for old, new in _RENAMES.items():
        if old not in restricted:
            continue
        rows = bind.execute(
            text("SELECT id, game_system_id, relative_path FROM books WHERE category = :new"),
            {"new": new},
        ).fetchall()
        for book_id, system_id, relative_path in rows:
            if system_id not in agnostic:
                continue
            folders = (relative_path or "").replace("\\", "/").split("/")[1:-1]
            if any(_slug(folder) == old for folder in folders):
                bind.execute(
                    text("UPDATE books SET category = :old WHERE id = :id"),
                    {"old": old, "id": book_id},
                )
                fixed += 1
    return fixed


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(inspect(bind).get_table_names())
    if not {"books", "game_systems"} <= tables:
        return
    agnostic = {
        row[0]
        for row in bind.execute(
            text("SELECT id FROM game_systems WHERE is_system_agnostic = :yes"), {"yes": True}
        )
    }
    if not agnostic:
        return
    restricted = _restricted(bind, tables)
    renames = {old: new for old, new in _RENAMES.items() if old not in restricted}
    if "book_folders" in tables and _move_folder_tags(bind, agnostic, renames):
        logger.info("Moved system-agnostic folder tags to their subfolders' standard category")
    fixed = _restore_restricted(bind, agnostic, restricted)
    if fixed:
        logger.info(f"{fixed} system-agnostic book(s) put back in their restricted category")


def downgrade() -> None:
    # Folder tags on the old category would match no book; there is nothing to
    # go back to.
    pass
