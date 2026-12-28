"""Migration 0098: books whose scan finished, but still marked as one that died."""
import pytest
from alembic import command

from backend.tests.test_migration_0087 import _db, _run, _sql

pytestmark = pytest.mark.sqlite_only

_BEFORE = "b3d85f1a7c42"  # 0097
_CLEARED = "6d1c8e40b9f7"  # 0098


def test_only_a_finished_scan_is_cleared():
    path = _db("m0098.db", _BEFORE)
    for book_id, has_thumbnail, page_count, scan_failed in (
        ("image", 1, 1, 1),
        ("died-on-cover", 0, 1, 1),
        ("died-on-pages", 1, 0, 1),
        ("fine", 1, 12, 0),
    ):
        _sql(
            path,
            "INSERT INTO books (id, title, filename, filepath, relative_path, has_thumbnail, "
            "page_count, scan_failed) VALUES (:id, :id, :id, :id, :id, :thumb, :pages, :failed)",
            id=book_id, thumb=has_thumbnail, pages=page_count, failed=scan_failed,
        )
    after = {"image": 0, "died-on-cover": 1, "died-on-pages": 1, "fine": 0}
    _run(path, command.upgrade, _CLEARED)
    assert dict(map(tuple, _sql(path, "SELECT id, scan_failed FROM books"))) == after
    _run(path, command.downgrade, _BEFORE)
    _run(path, command.upgrade, _CLEARED)
    assert dict(map(tuple, _sql(path, "SELECT id, scan_failed FROM books"))) == after
