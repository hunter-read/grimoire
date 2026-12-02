"""maps, tokens, audio: remember the book shelf a gallery item comes from

Adds ``source_system_id`` and ``source_category`` to ``generic_maps``,
``tokens`` and ``audio`` (issue #1008). With the new setting on, a folder of
maps, tokens or audio inside a game system's folder under ``books/`` or the
armory is read into that gallery too, and the shelf's access restrictions have
to follow the file there: the system and category are what those restrictions
are keyed on.

Existing rows all live in their collection's own folder, so both columns start
NULL, which is what such a row keeps.

A gallery now names a shelf folder by its whole path (``books/D&D 5e/Maps``),
so an own folder whose name starts the same way - ``maps/Armory/Keep``, tagged
until now as ``Armory/Keep`` - is named with its collection in front instead,
as is one named after the collection itself (``maps/Maps/``). Their folder-tag
rows are re-keyed to match, so the tags stay on them.

Revision ID: 5d1a8c3e7b40
Revises: 2b8e6d4a9c17
Create Date: 2026-12-01 00:00:00.000000+00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision: str = "5d1a8c3e7b40"
down_revision: Union[str, None] = "2b8e6d4a9c17"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLES = ("generic_maps", "tokens", "audio")

# Folder-tag tables, with the collection their paths are relative to.
_FOLDER_TABLES = {
    "map_folders": "maps",
    "token_folders": "tokens",
    "audio_folders": "audio",
    "model_3d_folders": "models",
}
_SHELVES = {"books", "armory", "armoury"}


def _rekey_folders(tables: set[str], *, escape: bool) -> None:
    """Prefix (or, going down, un-prefix) the own folders named like a shelf."""
    bind = op.get_bind()
    for table, collection in _FOLDER_TABLES.items():
        if table not in tables:
            continue
        rows = bind.execute(sa.text(f"SELECT id, path FROM {table}")).fetchall()
        taken = {path for _id, path in rows}
        for row_id, path in rows:
            parts = (path or "").split("/")
            if escape:
                head = parts[0].lower()
                if not path or (head not in _SHELVES and head != collection):
                    continue
                new = f"{collection}/{path}"
            else:
                if len(parts) < 2 or parts[0] != collection:
                    continue
                if parts[1].lower() not in _SHELVES | {collection}:
                    continue
                new = "/".join(parts[1:])
            if new in taken:
                continue
            bind.execute(
                sa.text(f"UPDATE {table} SET path = :new WHERE id = :id"),
                {"new": new, "id": row_id},
            )
            taken.discard(path)
            taken.add(new)


def upgrade() -> None:
    # Plain in-place ALTERs, guarded so a retried or partial run is a no-op.
    inspector = inspect(op.get_bind())
    tables = set(inspector.get_table_names())
    for table in _TABLES:
        if table not in tables:
            continue
        columns = {c["name"] for c in inspector.get_columns(table)}
        if "source_system_id" not in columns:
            op.add_column(table, sa.Column("source_system_id", sa.String(36), nullable=True))
        if "source_category" not in columns:
            op.add_column(table, sa.Column("source_category", sa.String(100), nullable=True))
        indexes = {i["name"] for i in inspector.get_indexes(table)}
        name = f"ix_{table}_source_system_id"
        if name not in indexes:
            op.create_index(name, table, ["source_system_id"])
    _rekey_folders(tables, escape=True)


def downgrade() -> None:
    inspector = inspect(op.get_bind())
    tables = set(inspector.get_table_names())
    _rekey_folders(tables, escape=False)
    for table in _TABLES:
        if table not in tables:
            continue
        indexes = {i["name"] for i in inspector.get_indexes(table)}
        name = f"ix_{table}_source_system_id"
        if name in indexes:
            op.drop_index(name, table_name=table)
        columns = {c["name"] for c in inspector.get_columns(table)}
        for column in ("source_category", "source_system_id"):
            if column in columns:
                op.drop_column(table, column)
