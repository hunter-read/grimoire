"""Migrations 0094 and 0095: map fog, and game sessions with who came."""
import os
import tempfile

import pytest
from alembic import command
from sqlalchemy import create_engine, inspect

from backend.models import Base
from backend.models.db import _alembic_config

pytestmark = pytest.mark.sqlite_only

_BEFORE = "4b8d2e6f0c17"  # 0093
_FOG = "c5e1a7d3f248"  # 0094
_SESSIONS = "8a3f6c1e9d57"  # 0095
_TABLES = ("wiki_map_fog", "game_sessions", "game_session_people", "game_session_reports")


@pytest.fixture
def path():
    return os.path.join(tempfile.mkdtemp(), "m0095.db")


def _run(path, action, revision):
    engine = create_engine(f"sqlite:///{path}")
    with engine.connect() as conn:
        action(_alembic_config(conn), revision)
    engine.dispose()


def _shape(path):
    """The new tables' columns, whether each may be null, and their indexes."""
    engine = create_engine(f"sqlite:///{path}")
    try:
        insp = inspect(engine)
        return {
            table: (
                {c["name"]: (str(c["type"]), c["nullable"]) for c in insp.get_columns(table)},
                {i["name"] for i in insp.get_indexes(table) if not i["unique"]},
                sorted(tuple(u["column_names"]) for u in insp.get_unique_constraints(table)),
            )
            for table in _TABLES
            if insp.has_table(table)
        }, "fog" in {c["name"] for c in insp.get_columns("wiki_trashed_pages")}
    finally:
        engine.dispose()


def _from_models(path):
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)
    engine.dispose()
    _run(path, command.stamp, _SESSIONS)


def test_an_upgraded_database_is_like_a_new_one(path):
    _run(path, command.upgrade, _SESSIONS)
    new = f"{path}.new"
    _from_models(new)
    assert _shape(path) == _shape(new)
    assert set(_shape(path)[0]) == set(_TABLES)


@pytest.mark.parametrize("make", [_from_models, lambda p: _run(p, command.upgrade, _SESSIONS)])
def test_down_and_up_again(path, make):
    make(path)
    before = _shape(path)
    _run(path, command.downgrade, _FOG)
    assert set(_shape(path)[0]) == {"wiki_map_fog"}
    _run(path, command.downgrade, _BEFORE)
    assert _shape(path) == ({}, False)
    _run(path, command.upgrade, _SESSIONS)
    assert _shape(path) == before


def test_what_is_already_there_is_left_alone(path):
    """A database created from the models is stamped later than its tables."""
    _from_models(path)
    _run(path, command.stamp, _BEFORE)
    before = _shape(path)
    _run(path, command.upgrade, _SESSIONS)
    assert _shape(path) == before
