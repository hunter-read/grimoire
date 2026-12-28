"""Migration 0099: text books indexed as one page because of their line endings."""
import pytest
from alembic import command

from backend.tests.test_migration_0087 import _db, _run, _sql

pytestmark = pytest.mark.sqlite_only

_BEFORE = "6d1c8e40b9f7"  # 0098
_REPAGED = "2f9a7c51e8d4"  # 0099


def test_only_text_read_the_old_way_is_read_again():
    path = _db("m0099.db", _BEFORE)
    for book_id, mime_type, is_missing, content in (
        ("windows", "text/markdown", 0, "# ARC\r\n\r\nOmens"),
        ("utf-16", "text/plain", 0, "O\0m\0e\0n\0\r\0\n\0"),
        ("utf-16 unix", "text/plain", 0, "O\0m\0e\0n\0\n\0"),
        ("unix", "text/markdown", 0, "# ARC\n\nOmens"),
        ("gone", "text/plain", 1, "Notes\r\n\r\nMore"),
        ("pdf", "application/pdf", 0, "Page\rtext"),
    ):
        _sql(
            path,
            "INSERT INTO books (id, title, filename, filepath, relative_path, mime_type, "
            "is_missing, indexed) VALUES (:id, :id, :id, :id, :id, :mime, :missing, 1)",
            id=book_id, mime=mime_type, missing=is_missing,
        )
        _sql(
            path,
            "INSERT INTO book_pages (book_id, page_number, content) VALUES (:id, 1, :content)",
            id=book_id, content=content,
        )
    _run(path, command.upgrade, _REPAGED)
    assert dict(map(tuple, _sql(path, "SELECT id, indexed FROM books"))) == {
        "windows": 0, "utf-16": 0, "utf-16 unix": 0, "unix": 1, "gone": 1, "pdf": 1,
    }
    # The old pages stay readable until the scan replaces them.
    assert _sql(path, "SELECT COUNT(*) FROM book_pages") == [(6,)]
    _run(path, command.downgrade, _BEFORE)
