"""Migration 0080: agnostic books take the standard category their folder names.

Only the plural slugs a standard folder name used to give are rewritten, and
only in the system-agnostic collection: an ordinary system's ``maps`` category
is a custom one someone chose, and ``osr-zines`` is a heading of its own.
"""
import os
import tempfile

import pytest
from alembic import command
from sqlalchemy import create_engine, text

from backend.models.db import _alembic_config

pytestmark = pytest.mark.sqlite_only

_BEFORE = "7c4e2a9f1b63"  # 0079
_REVISION = "2b8e6d4a9c17"  # 0080


def _run(path, action, revision):
    engine = create_engine(f"sqlite:///{path}")
    with engine.connect() as conn:
        action(_alembic_config(conn), revision)
    engine.dispose()


def _sql(path, sql, **params):
    engine = create_engine(f"sqlite:///{path}")
    try:
        with engine.begin() as conn:
            result = conn.execute(text(sql), params)
            return result.fetchall() if result.returns_rows else None
    finally:
        engine.dispose()


def _system(path, system_id, agnostic):
    _sql(
        path,
        "INSERT INTO game_systems (id, name, slug, is_system_agnostic) "
        "VALUES (:id, :id, :id, :agnostic)",
        id=system_id, agnostic=agnostic,
    )


def _book(path, book_id, system_id, category):
    _sql(
        path,
        "INSERT INTO books (id, title, filename, filepath, relative_path, game_system_id, "
        "category) VALUES (:id, :id, :id, :id, :id, :system_id, :category)",
        id=book_id, system_id=system_id, category=category,
    )


def test_agnostic_plural_categories_become_standard():
    path = os.path.join(tempfile.mkdtemp(), "m0080.db")
    _run(path, command.upgrade, _BEFORE)
    _system(path, "agnostic", True)
    _system(path, "plain", False)
    _book(path, "a-maps", "agnostic", "maps")
    _book(path, "a-sheets", "agnostic", "character-sheets")
    _book(path, "a-zines", "agnostic", "osr-zines")
    _book(path, "a-core", "agnostic", "core")
    _book(path, "p-maps", "plain", "maps")

    _run(path, command.upgrade, _REVISION)

    assert dict(_sql(path, "SELECT id, category FROM books")) == {
        "a-maps": "map",
        "a-sheets": "character-sheet",
        "a-zines": "osr-zines",
        "a-core": "core",
        "p-maps": "maps",
    }

    # Down is a no-op, and up again finds nothing left to change.
    _run(path, command.downgrade, _BEFORE)
    _run(path, command.upgrade, _REVISION)
    assert _sql(path, "SELECT category FROM books WHERE id = 'a-maps'") == [("map",)]
