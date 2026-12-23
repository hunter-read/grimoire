"""Migration 0093: several GMs a campaign, labels, and a GM screen each."""
import os
import tempfile

import pytest
from alembic import command
from sqlalchemy import create_engine, inspect, text

from backend.models import Base
from backend.models.db import _alembic_config

pytestmark = pytest.mark.sqlite_only

_BEFORE = "9d4f2b7e1a83"  # 0092
_REVISION = "4b8d2e6f0c17"  # 0093


@pytest.fixture
def path():
    return os.path.join(tempfile.mkdtemp(), "m0093.db")


def _run(path, action, revision):
    engine = create_engine(f"sqlite:///{path}")
    with engine.connect() as conn:
        action(_alembic_config(conn), revision)
    engine.dispose()


def _sql(path, *statements):
    """Run them in one transaction; the last one's rows, if it has any."""
    engine = create_engine(f"sqlite:///{path}")
    try:
        with engine.begin() as conn:
            for statement in statements:
                result = conn.execute(text(statement))
            return [tuple(row) for row in result] if result.returns_rows else []
    finally:
        engine.dispose()


def _insert(path, table, **values):
    """Insert a row, filling every other column that needs a value."""
    engine = create_engine(f"sqlite:///{path}")
    try:
        for column in inspect(engine).get_columns(table):
            if column["name"] in values or column["nullable"] or column["default"]:
                continue
            kind = str(column["type"]).upper()
            values[column["name"]] = (
                0 if "INT" in kind or "BOOL" in kind else "{}" if "JSON" in kind else "x"
            )
        names = ", ".join(values)
        with engine.begin() as conn:
            conn.execute(
                text(f"INSERT INTO {table} ({names}) VALUES ({', '.join(':' + v for v in values)})"),
                values,
            )
    finally:
        engine.dispose()


def _columns(path, table):
    engine = create_engine(f"sqlite:///{path}")
    try:
        return {c["name"]: c["nullable"] for c in inspect(engine).get_columns(table)}
    finally:
        engine.dispose()


def test_what_there_is_becomes_the_owners(path):
    _run(path, command.upgrade, _BEFORE)
    for user in ("gm", "pat"):
        _insert(path, "users", id=user, username=user)
    _insert(path, "campaigns", id="c", owner_id="gm", name="C")
    _insert(path, "campaign_members", id="m", campaign_id="c", user_id="pat")
    _insert(path, "gm_screen_panels", id="p", campaign_id="c")
    _insert(path, "gm_screen_panels", id="stray", campaign_id="gone")

    _run(path, command.upgrade, _REVISION)
    assert _sql(path, "SELECT id, user_id FROM gm_screen_panels") == [("p", "gm")]
    assert _sql(path, "SELECT role FROM campaign_members") == [("player",)]
    assert _sql(path, "SELECT labels, secrets_author_id FROM campaigns") == [(None, None)]
    assert _columns(path, "gm_screen_panels")["user_id"] is False

    # Down keeps the owner's board alone, and up again gives it back to them.
    _insert(path, "gm_screen_panels", id="q", campaign_id="c", user_id="pat")
    _run(path, command.downgrade, _BEFORE)
    assert _sql(path, "SELECT id FROM gm_screen_panels") == [("p",)]
    assert "role" not in _columns(path, "campaign_members")
    assert not {"labels", "secrets_author_id"} & set(_columns(path, "campaigns"))
    _run(path, command.upgrade, _REVISION)
    assert _sql(path, "SELECT user_id FROM gm_screen_panels") == [("gm",)]


def test_a_new_database_can_be_downgraded(path):
    """One made from the models names the board's foreign key itself."""
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)
    engine.dispose()
    _run(path, command.stamp, _REVISION)
    _run(path, command.downgrade, _BEFORE)
    assert "user_id" not in _columns(path, "gm_screen_panels")
    _run(path, command.upgrade, _REVISION)
    assert _columns(path, "gm_screen_panels")["user_id"] is False
