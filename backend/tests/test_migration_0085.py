"""Migration 0085: the duplicates list names the scan whose groups are stored.

The list now shows only the scan in ``duplicates.complete_scan_id``. An install
upgrading with groups already stored gets that setting from them - the oldest
rows' scan, in case a cut-off scan left newer ones - so its list is not
emptied; one with no groups gets nothing. A downgrade removes the setting.
"""
import os
import tempfile

import pytest
from alembic import command
from sqlalchemy import create_engine, text

from backend.models.db import _alembic_config

pytestmark = pytest.mark.sqlite_only

_BEFORE = "3c7a9e1f5b28"  # 0084
_REVISION = "9d4f2b7e1a36"  # 0085
_KEY = "duplicates.complete_scan_id"


def _run(path, action, revision):
    engine = create_engine(f"sqlite:///{path}")
    with engine.connect() as conn:
        action(_alembic_config(conn), revision)
    engine.dispose()


def _sql(path, sql, params=None):
    engine = create_engine(f"sqlite:///{path}")
    try:
        with engine.begin() as conn:
            result = conn.execute(text(sql), params or {})
            return result.fetchall() if result.returns_rows else None
    finally:
        engine.dispose()


def _marker(path):
    rows = _sql(path, "SELECT value FROM app_settings WHERE key = :k", {"k": _KEY})
    return rows[0][0] if rows else None


def _group(path, scan_id, created_at):
    _sql(
        path,
        "INSERT INTO duplicate_groups (id, scan_id, resource_type, group_key, created_at) "
        "VALUES (:id, :scan, 'book', 'k', :at)",
        {"id": f"{scan_id}-{created_at}", "scan": scan_id, "at": created_at},
    )


def _db():
    path = os.path.join(tempfile.mkdtemp(), "m0085.db")
    _run(path, command.upgrade, _BEFORE)
    return path


def test_names_the_oldest_stored_scan():
    path = _db()
    _group(path, "complete", "2026-12-01 10:00:00")
    _group(path, "complete", "2026-12-01 10:00:01")
    _group(path, "cut-off", "2026-12-02 10:00:00")

    _run(path, command.upgrade, _REVISION)
    assert _marker(path) == "complete"

    _run(path, command.downgrade, _BEFORE)
    assert _marker(path) is None
    _run(path, command.upgrade, _REVISION)
    assert _marker(path) == "complete"


def test_keeps_a_setting_already_there():
    path = _db()
    _group(path, "complete", "2026-12-01 10:00:00")
    _sql(path, "INSERT INTO app_settings (key, value) VALUES (:k, 'later')", {"k": _KEY})
    _run(path, command.upgrade, _REVISION)
    assert _marker(path) == "later"


def test_no_groups_no_setting():
    path = _db()
    _run(path, command.upgrade, _REVISION)
    assert _marker(path) is None
