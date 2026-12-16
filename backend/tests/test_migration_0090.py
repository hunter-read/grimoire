"""Migration 0090: users record the issuer their OIDC link was made with."""
import os
import tempfile

import pytest
from alembic import command
from sqlalchemy import create_engine, inspect

from backend.models.db import _alembic_config

pytestmark = pytest.mark.sqlite_only

_BEFORE = "01c5f5c6d1c0"  # 0089
_REVISION = "5b8e1d3f7a24"  # 0090


def _run(path, action, revision):
    engine = create_engine(f"sqlite:///{path}")
    with engine.connect() as conn:
        action(_alembic_config(conn), revision)
    engine.dispose()


def _user_columns(path):
    engine = create_engine(f"sqlite:///{path}")
    try:
        return {c["name"] for c in inspect(engine).get_columns("users")}
    finally:
        engine.dispose()


def test_adds_and_drops_the_issuer_column():
    path = os.path.join(tempfile.mkdtemp(), "m0090.db")
    _run(path, command.upgrade, _BEFORE)
    assert "oidc_issuer" not in _user_columns(path)

    _run(path, command.upgrade, _REVISION)
    assert "oidc_issuer" in _user_columns(path)

    # Down drops it, and up again adds it back.
    _run(path, command.downgrade, _BEFORE)
    assert "oidc_issuer" not in _user_columns(path)
    _run(path, command.upgrade, _REVISION)
    assert "oidc_issuer" in _user_columns(path)
