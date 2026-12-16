"""Migration 0089: page versions keep whom a members page was shared with.

Adds a nullable ``wiki_page_revisions.shared_with``; existing versions get
none. A downgrade drops it, and running either twice is harmless.
"""
import os
import tempfile

import pytest
from alembic import command
from sqlalchemy import create_engine, inspect

from backend.models.db import _alembic_config

pytestmark = pytest.mark.sqlite_only

_BEFORE = "b0ea25d3840d"  # 0088
_REVISION = "01c5f5c6d1c0"  # 0089


def _run(path, action, revision):
    engine = create_engine(f"sqlite:///{path}")
    with engine.connect() as conn:
        action(_alembic_config(conn), revision)
    engine.dispose()


def _columns(path):
    engine = create_engine(f"sqlite:///{path}")
    try:
        return {c["name"] for c in inspect(engine).get_columns("wiki_page_revisions")}
    finally:
        engine.dispose()


def test_the_column_comes_and_goes():
    path = os.path.join(tempfile.mkdtemp(), "m0089.db")
    _run(path, command.upgrade, _BEFORE)
    assert "shared_with" not in _columns(path)
    _run(path, command.upgrade, _REVISION)
    assert "shared_with" in _columns(path)
    _run(path, command.downgrade, _BEFORE)
    assert "shared_with" not in _columns(path)
    _run(path, command.upgrade, _REVISION)
    assert "shared_with" in _columns(path)
