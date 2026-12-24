"""Migration 0097: filename titles stored with runs of spaces."""
import pytest
from alembic import command

from backend.models.browse import natural_key
from backend.tests.test_migration_0087 import _db, _run, _sql

pytestmark = pytest.mark.sqlite_only

_BEFORE = "4e7b2d9c6a15"  # 0096
_TITLES = "b3d85f1a7c42"  # 0097


def _book(path, book_id, title, filename):
    _sql(
        path,
        "INSERT INTO books (id, title, filename, filepath, relative_path) "
        "VALUES (:id, :title, :name, :name, :name)",
        id=book_id, title=title, name=filename,
    )


def _titles(path):
    return dict(tuple(r) for r in _sql(path, "SELECT id, title FROM books"))


def test_only_a_title_the_scan_made_is_tidied():
    path = _db("m0097a.db", _BEFORE)
    _book(path, "scanned", "Codex   Copper Legion", "Codex - Copper Legion.pdf")
    _book(path, "typed", "Codex   As  Typed", "Codex - Tallow Court.pdf")
    _book(path, "plain", "Core Rules", "core.pdf")
    _run(path, command.upgrade, _TITLES)
    tidied = {"scanned": "Codex Copper Legion", "typed": "Codex   As  Typed", "plain": "Core Rules"}
    assert _titles(path) == tidied
    # Sorted by what it is now called, as a book scanned today would be.
    [(key,)] = _sql(path, "SELECT sort_title FROM books WHERE id = 'scanned'")
    assert key == natural_key("Codex Copper Legion")
    _run(path, command.downgrade, _BEFORE)
    _run(path, command.upgrade, _TITLES)
    assert _titles(path) == tidied


def test_a_library_with_nothing_to_tidy_is_left_alone():
    path = _db("m0097b.db", _BEFORE)
    _book(path, "plain", "Core Rules", "Core-Rules.pdf")
    _run(path, command.upgrade, _TITLES)
    assert _titles(path) == {"plain": "Core Rules"}
