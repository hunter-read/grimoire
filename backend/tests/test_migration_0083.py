"""Migration 0083: guest accounts lose ordinary memberships, and characters leave
campaigns their player is not at the table for."""
import os
import tempfile

import pytest
from alembic import command
from sqlalchemy import create_engine, text

from backend.models.db import _alembic_config

pytestmark = pytest.mark.sqlite_only

_BEFORE = "8f3b1e6c2d95"  # 0082
_REVISION = "3c7e9a1d5b62"  # 0083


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


def _user(path, user_id, guest=False):
    _sql(
        path,
        "INSERT INTO users (id, username, role, is_guest) VALUES (:id, :id, :role, :guest)",
        id=user_id, role="guest" if guest else "player", guest=guest,
    )


def _campaign(path, campaign_id, owner_id):
    _sql(
        path,
        "INSERT INTO campaigns (id, name, owner_id, is_gm_campaign) VALUES (:id, :id, :owner, 1)",
        id=campaign_id, owner=owner_id,
    )


def _member(path, campaign_id, user_id, status="accepted", guest=False):
    _sql(
        path,
        "INSERT INTO campaign_members (id, campaign_id, user_id, status, is_guest) "
        "VALUES (:id, :campaign, :user, :status, :guest)",
        id=f"{campaign_id}-{user_id}", campaign=campaign_id, user=user_id, status=status,
        guest=guest,
    )


def _character(path, char_id, user_id, campaign_id, gm_can_edit=True):
    _sql(
        path,
        "INSERT INTO characters (id, user_id, schema_ref, name, campaign_id, gm_can_edit) "
        "VALUES (:id, :user, 'demo', :id, :campaign, :edit)",
        id=char_id, user=user_id, campaign=campaign_id, edit=gm_can_edit,
    )


def _characters(path):
    return {
        row[0]: (row[1], bool(row[2]))
        for row in _sql(path, "SELECT id, campaign_id, gm_can_edit FROM characters")
    }


def _members(path):
    return {
        (row[0], row[1]): row[2]
        for row in _sql(path, "SELECT campaign_id, user_id, status FROM campaign_members")
    }


@pytest.fixture
def db_path():
    path = os.path.join(tempfile.mkdtemp(), "m0083.db")
    _run(path, command.upgrade, _BEFORE)
    for user_id in ("gm", "player", "left", "invitee"):
        _user(path, user_id)
    for user_id in ("guest", "merged"):
        _user(path, user_id, guest=True)
    _campaign(path, "x", "gm")
    _campaign(path, "y", "gm")
    _member(path, "x", "player")
    _member(path, "x", "invitee", status="invited")
    _member(path, "x", "guest", guest=True)
    # The guest was invited into another campaign as an ordinary member.
    _member(path, "y", "guest")
    # A guest merged across both campaigns keeps guest memberships in each.
    _member(path, "x", "merged", guest=True)
    _member(path, "y", "merged", guest=True)
    return path


def test_memberships_and_characters_are_tidied(db_path):
    path = db_path
    _character(path, "gm-own", "gm", "x")
    _character(path, "at-table", "player", "x")
    _character(path, "left-behind", "left", "x")
    _character(path, "only-invited", "invitee", "x")
    _character(path, "guest-home", "guest", "x")
    _character(path, "guest-away", "guest", "y")
    _character(path, "merged-y", "merged", "y")
    _character(path, "no-campaign", "left", None, gm_can_edit=False)

    _run(path, command.upgrade, _REVISION)

    members = _members(path)
    assert ("y", "guest") not in members
    assert members[("x", "guest")] == "accepted"
    assert members[("y", "merged")] == "accepted"
    assert members[("x", "invitee")] == "invited"
    expected = {
        "gm-own": ("x", True),
        "at-table": ("x", True),
        "left-behind": (None, False),
        "only-invited": (None, False),
        "guest-home": ("x", True),
        "guest-away": (None, False),
        "merged-y": ("y", True),
        "no-campaign": (None, False),
    }
    assert _characters(path) == expected

    # Down is a no-op, and up again changes nothing.
    _run(path, command.downgrade, _BEFORE)
    _run(path, command.upgrade, _REVISION)
    assert _characters(path) == expected
    assert _members(path) == members


def test_nothing_to_do_on_an_empty_database():
    path = os.path.join(tempfile.mkdtemp(), "m0083e.db")
    _run(path, command.upgrade, _BEFORE)
    _run(path, command.upgrade, _REVISION)
    assert _sql(path, "SELECT COUNT(*) FROM characters") == [(0,)]
