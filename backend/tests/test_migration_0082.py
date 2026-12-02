"""Migration 0082: agnostic folder tags follow their category, and books the
scanner filed past a restricted plural go back to it."""
import json
import os
import tempfile

import pytest
from alembic import command
from sqlalchemy import create_engine, text

from backend.models.db import _alembic_config

pytestmark = pytest.mark.sqlite_only

_BEFORE = "5d1a8c3e7b40"  # 0081
_REVISION = "8f3b1e6c2d95"  # 0082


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


def _db(name, restricted=None):
    path = os.path.join(tempfile.mkdtemp(), name)
    _run(path, command.upgrade, _BEFORE)
    if restricted is not None:
        _sql(
            path,
            "INSERT INTO app_settings (key, value) VALUES ('restricted_categories', :v)",
            v=json.dumps(restricted),
        )
    for system_id, agnostic in (("agnostic", True), ("plain", False)):
        _sql(
            path,
            "INSERT INTO game_systems (id, name, slug, is_system_agnostic) "
            "VALUES (:id, :id, :id, :agnostic)",
            id=system_id, agnostic=agnostic,
        )
    return path


def _folder(path, row_id, folder_path, tags):
    _sql(
        path,
        "INSERT INTO book_folders (id, path, tags) VALUES (:id, :folder, :tags)",
        id=row_id, folder=folder_path, tags=json.dumps(tags) if tags is not None else None,
    )


def _folders(path):
    return {p: json.loads(t) for p, t in _sql(path, "SELECT path, tags FROM book_folders")}


def _book(path, book_id, system_id, rel, category):
    _sql(
        path,
        "INSERT INTO books (id, title, filename, filepath, relative_path, game_system_id, "
        "category) VALUES (:id, :id, :id, :id, :rel, :system_id, :category)",
        id=book_id, rel=rel, system_id=system_id, category=category,
    )


def test_folder_tags_move_with_their_category():
    """A folder tag row keyed by the old category would match no book after 0080."""
    path = _db("m0082f.db", {"handouts": "gm"})
    _folder(path, "f1", "agnostic/maps/Series", ["dungeon-series"])
    _folder(path, "f2", "agnostic/maps/Series/Deeper", None)
    # The new path already has a row: the two are merged into it.
    _folder(path, "f3", "agnostic/magazines/Zine", ["zine", "shared"])
    _folder(path, "f4", "agnostic/magazine/Zine", ["shared", "kept"])
    # Left alone: a restricted category keeps its name, an ordinary system's
    # ``maps`` is a custom category, and a heading is not a standard one.
    _folder(path, "f5", "agnostic/handouts/Set", ["handout-set"])
    _folder(path, "f6", "plain/maps/Series", ["plain-series"])
    _folder(path, "f7", "agnostic/osr-zines/Knock", ["knock"])

    _run(path, command.upgrade, _REVISION)

    expected = {
        "agnostic/map/Series": ["dungeon-series"],
        "agnostic/map/Series/Deeper": [],
        "agnostic/magazine/Zine": ["shared", "kept", "zine"],
        "agnostic/handouts/Set": ["handout-set"],
        "plain/maps/Series": ["plain-series"],
        "agnostic/osr-zines/Knock": ["knock"],
    }
    assert _folders(path) == expected
    assert _sql(path, "SELECT id FROM book_folders WHERE path = 'agnostic/magazine/Zine'") == [
        ("f4",)
    ]

    # Down is a no-op, and up again changes nothing.
    _run(path, command.downgrade, _BEFORE)
    _run(path, command.upgrade, _REVISION)
    assert _folders(path) == expected


def test_books_filed_past_a_restricted_plural_go_back_to_it():
    path = _db("m0082r.db", {"maps": "gm", "cores": "admin"})
    _book(path, "new-map", "agnostic", "books/System Agnostic/Maps/Series/new.pdf", "map")
    _book(path, "old-map", "agnostic", "books/System Agnostic/Maps/old.pdf", "maps")
    _book(path, "new-core", "agnostic", "books/System Agnostic/Cores/c.pdf", "core")
    # Not in a folder spelling the plural, or not in the agnostic collection.
    _book(path, "map-folder", "agnostic", "books/System Agnostic/Map/m.pdf", "map")
    _book(path, "plain-map", "plain", "books/Plain/Maps/p.pdf", "map")
    # Not restricted: stays on the standard category.
    _book(path, "handout", "agnostic", "books/System Agnostic/Handouts/h.pdf", "handout")

    _run(path, command.upgrade, _REVISION)

    assert dict(_sql(path, "SELECT id, category FROM books")) == {
        "new-map": "maps",
        "old-map": "maps",
        "new-core": "cores",
        "map-folder": "map",
        "plain-map": "map",
        "handout": "handout",
    }


def test_nothing_to_do_without_an_agnostic_system():
    path = os.path.join(tempfile.mkdtemp(), "m0082e.db")
    _run(path, command.upgrade, _BEFORE)
    _folder(path, "f1", "x/maps/Series", ["t"])
    _run(path, command.upgrade, _REVISION)
    assert _folders(path) == {"x/maps/Series": ["t"]}
