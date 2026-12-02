"""Migration 0081: maps, tokens and audio remember the book shelf they came from.

Adds ``source_system_id`` (indexed) and ``source_category`` to the three gallery
tables (issue #1008). Every existing row lives in its collection's own folder,
so both start NULL; a downgrade drops them again.
"""
import os
import tempfile

import pytest
from alembic import command
from sqlalchemy import create_engine, inspect, text

from backend.models.db import _alembic_config

pytestmark = pytest.mark.sqlite_only

_BEFORE = "2b8e6d4a9c17"  # 0080
_REVISION = "5d1a8c3e7b40"  # 0081
_TABLES = ("generic_maps", "tokens", "audio")


def _run(path, action, revision):
    engine = create_engine(f"sqlite:///{path}")
    with engine.connect() as conn:
        action(_alembic_config(conn), revision)
    engine.dispose()


def _shape(path):
    engine = create_engine(f"sqlite:///{path}")
    try:
        inspector = inspect(engine)
        return {
            table: (
                {c["name"] for c in inspector.get_columns(table)},
                {i["name"] for i in inspector.get_indexes(table)},
            )
            for table in _TABLES
        }
    finally:
        engine.dispose()


def test_adds_and_drops_the_source_columns():
    path = os.path.join(tempfile.mkdtemp(), "m0081.db")
    _run(path, command.upgrade, _BEFORE)
    for columns, _indexes in _shape(path).values():
        assert "source_system_id" not in columns

    _run(path, command.upgrade, _REVISION)
    for table, (columns, indexes) in _shape(path).items():
        assert {"source_system_id", "source_category"} <= columns
        assert f"ix_{table}_source_system_id" in indexes

    # A retried run is a no-op.
    _run(path, command.upgrade, _REVISION)

    _run(path, command.downgrade, _BEFORE)
    for columns, indexes in _shape(path).values():
        assert "source_system_id" not in columns
        assert "source_category" not in columns


def _folder_paths(path, table):
    engine = create_engine(f"sqlite:///{path}")
    try:
        with engine.connect() as conn:
            return sorted(r[0] for r in conn.execute(text(f"SELECT path FROM {table}")))
    finally:
        engine.dispose()


def test_rekeys_own_folders_named_like_a_shelf():
    path = os.path.join(tempfile.mkdtemp(), "m0081-folders.db")
    _run(path, command.upgrade, _BEFORE)
    engine = create_engine(f"sqlite:///{path}")
    with engine.begin() as conn:
        for i, p in enumerate(["Armory/Keep", "Books", "maps/Inner", "Swamps", "armoryish"]):
            conn.execute(
                text("INSERT INTO map_folders (id, path, tags) VALUES (:id, :p, '[]')"),
                {"id": f"m{i}", "p": p},
            )
        conn.execute(
            text("INSERT INTO token_folders (id, path, tags) VALUES ('t0', 'Tokens/NPCs', '[]')")
        )
    engine.dispose()

    _run(path, command.upgrade, _REVISION)
    assert _folder_paths(path, "map_folders") == [
        "Swamps",
        "armoryish",
        "maps/Armory/Keep",
        "maps/Books",
        "maps/maps/Inner",
    ]
    assert _folder_paths(path, "token_folders") == ["tokens/Tokens/NPCs"]

    _run(path, command.downgrade, _BEFORE)
    assert _folder_paths(path, "map_folders") == [
        "Armory/Keep",
        "Books",
        "Swamps",
        "armoryish",
        "maps/Inner",
    ]
    assert _folder_paths(path, "token_folders") == ["Tokens/NPCs"]
