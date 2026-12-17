"""Migration 0091: a book link can name its own category on the linked shelf."""
import os
import tempfile

import pytest
from alembic import command
from sqlalchemy import create_engine, inspect

from backend.models.db import _alembic_config

pytestmark = pytest.mark.sqlite_only

_BEFORE = "5b8e1d3f7a24"  # 0090
_REVISION = "7c3a9e1f5b62"  # 0091


def _run(path, action, revision):
    engine = create_engine(f"sqlite:///{path}")
    with engine.connect() as conn:
        action(_alembic_config(conn), revision)
    engine.dispose()


def _link_columns(path):
    engine = create_engine(f"sqlite:///{path}")
    try:
        return {c["name"] for c in inspect(engine).get_columns("book_system_links")}
    finally:
        engine.dispose()


def test_adds_and_drops_the_link_category():
    path = os.path.join(tempfile.mkdtemp(), "m0091.db")
    _run(path, command.upgrade, _BEFORE)
    assert "category" not in _link_columns(path)

    _run(path, command.upgrade, _REVISION)
    assert "category" in _link_columns(path)

    # Down drops it, and up again adds it back.
    _run(path, command.downgrade, _BEFORE)
    assert "category" not in _link_columns(path)
    _run(path, command.upgrade, _REVISION)
    assert "category" in _link_columns(path)
