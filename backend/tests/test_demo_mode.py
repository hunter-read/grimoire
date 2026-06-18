"""Tests for ENABLE_DEMO_MODE behavior.

Demo mode (1) blocks all self-service account actions for non-admin accounts
and (2) deletes every campaign owned by a non-admin account on an hourly
schedule. Admin accounts are unaffected.
"""
import os
import uuid

import pytest
from sqlalchemy import text

from backend import config, demo
from backend.config import SessionLocal
from backend.models import (
    Army,
    Bookmark,
    Campaign,
    CampaignMember,
    Character,
    Favorite,
    League,
    LeagueMember,
    Pin,
    UserAccessGrant,
)
from backend.tests.conftest import make_book, make_campaign, make_game_system


@pytest.fixture
def demo_mode(monkeypatch):
    """Turn on demo mode for the duration of a test."""
    monkeypatch.setattr(config, "ENABLE_DEMO_MODE", True)


# ---------------------------------------------------------------------------
# Account actions blocked for non-admins
# ---------------------------------------------------------------------------


class TestAccountActionsBlocked:
    def test_player_cannot_change_preferences(self, client, player_headers, demo_mode):
        resp = client.patch(
            "/api/users/me/preferences",
            json={"display_name": "Hacker"},
            headers=player_headers,
        )
        assert resp.status_code == 403

    def test_player_cannot_change_password(self, client, player_headers, demo_mode):
        resp = client.patch(
            "/api/users/me/password",
            json={"current_password": "playerpass123", "new_password": "newpassword123"},
            headers=player_headers,
        )
        assert resp.status_code == 403

    def test_player_cannot_delete_account(self, client, player_headers, demo_mode):
        resp = client.delete("/api/users/me", headers=player_headers)
        assert resp.status_code == 403

    def test_gm_blocked_too(self, client, gm_headers, demo_mode):
        resp = client.patch(
            "/api/users/me/preferences",
            json={"display_name": "Hacker"},
            headers=gm_headers,
        )
        assert resp.status_code == 403


# ---------------------------------------------------------------------------
# Admins are exempt
# ---------------------------------------------------------------------------


class TestAdminExempt:
    def test_admin_can_change_preferences(self, client, admin_headers, demo_mode):
        resp = client.patch(
            "/api/users/me/preferences",
            json={"display_name": "Admin Name"},
            headers=admin_headers,
        )
        assert resp.status_code == 200
        # The users are shared across the suite - clear the name so later tests
        # that print the admin's name still see the username.
        client.patch("/api/users/me/preferences", json={"display_name": ""}, headers=admin_headers)


# ---------------------------------------------------------------------------
# When demo mode is off, actions are allowed
# ---------------------------------------------------------------------------


class TestDemoModeOff:
    def test_player_can_change_preferences(self, client, player_headers):
        resp = client.patch(
            "/api/users/me/preferences",
            json={"display_name": "Real Name"},
            headers=player_headers,
        )
        assert resp.status_code == 200
        client.patch("/api/users/me/preferences", json={"display_name": ""}, headers=player_headers)


# ---------------------------------------------------------------------------
# UI settings flag
# ---------------------------------------------------------------------------


class TestUiSettingsFlag:
    def test_demo_mode_reported_when_on(self, client, player_headers, demo_mode):
        resp = client.get("/api/settings/ui", headers=player_headers)
        assert resp.status_code == 200
        assert resp.json()["demo_mode"] is True

    def test_demo_mode_false_when_off(self, client, player_headers):
        resp = client.get("/api/settings/ui", headers=player_headers)
        assert resp.status_code == 200
        assert resp.json()["demo_mode"] is False


# ---------------------------------------------------------------------------
# Hourly campaign cleanup
# ---------------------------------------------------------------------------


class TestCampaignCleanup:
    def test_deletes_non_admin_campaigns_keeps_admin(self, admin_id, player_id, gm_id):
        player_campaign = make_campaign(player_id)
        gm_campaign = make_campaign(gm_id)
        admin_campaign = make_campaign(admin_id)

        removed = demo.cleanup_demo_data()
        assert removed >= 2

        db = SessionLocal()
        try:
            assert db.query(Campaign).filter_by(id=player_campaign.id).first() is None
            assert db.query(Campaign).filter_by(id=gm_campaign.id).first() is None
            assert db.query(Campaign).filter_by(id=admin_campaign.id).first() is not None
        finally:
            db.close()

    def test_resets_player_bookmarks_keeps_admin(self, admin_id, player_id):
        system = make_game_system()
        book = make_book(system.id)
        db = SessionLocal()
        try:
            db.add(Bookmark(user_id=player_id, book_id=book.id, page_number=1))
            db.add(Bookmark(user_id=admin_id, book_id=book.id, page_number=2))
            db.commit()
        finally:
            db.close()

        demo.cleanup_demo_data()

        db = SessionLocal()
        try:
            assert db.query(Bookmark).filter_by(user_id=player_id).count() == 0
            assert db.query(Bookmark).filter_by(user_id=admin_id).count() >= 1
        finally:
            db.close()

    def test_resets_player_session_notes(self, admin_id, gm_id, player_id):
        # A player note in a GM-owned campaign survives campaign deletion (the
        # campaign isn't deleted) but must still be reset.
        gm_campaign = make_campaign(gm_id)
        db = SessionLocal()
        try:
            session_id = "demo-session-" + uuid.uuid4().hex[:8]
            db.execute(
                text(
                    "INSERT INTO session_notes (id, campaign_id, title, session_date) "
                    "VALUES (:id, :cid, :title, :date)"
                ),
                {
                    "id": session_id,
                    "cid": gm_campaign.id,
                    "title": "Session 1",
                    "date": "2026-01-01",
                },
            )
            note_id = "demo-note-" + uuid.uuid4().hex[:8]
            db.execute(
                text(
                    "INSERT INTO player_session_notes (id, session_id, user_id, content) "
                    "VALUES (:id, :sid, :uid, :content)"
                ),
                {"id": note_id, "sid": session_id, "uid": player_id, "content": "secret"},
            )
            db.commit()
        finally:
            db.close()

        demo.cleanup_demo_data()

        db = SessionLocal()
        try:
            remaining = db.execute(
                text("SELECT COUNT(*) FROM player_session_notes WHERE user_id = :uid"),
                {"uid": player_id},
            ).scalar()
            assert remaining == 0
        finally:
            db.close()

    def test_removes_uploads_and_keeps_admin_child_campaign(self, admin_id, player_id):
        from backend.services.campaigns.upload_files import BANNER_DIR

        parent = make_campaign(player_id)
        child = make_campaign(admin_id)
        os.makedirs(BANNER_DIR, exist_ok=True)
        banner = os.path.join(BANNER_DIR, f"{parent.id}_sm.webp")
        with open(banner, "wb") as f:
            f.write(b"x")
        db = SessionLocal()
        try:
            db.query(Campaign).filter_by(id=child.id).update({"parent_campaign_id": parent.id})
            db.commit()
        finally:
            db.close()

        demo.cleanup_demo_data()

        db = SessionLocal()
        try:
            assert db.query(Campaign).filter_by(id=parent.id).first() is None
            assert db.query(Campaign).filter_by(id=child.id).one().parent_campaign_id is None
        finally:
            db.close()
        assert not os.path.exists(banner)

    def test_clears_what_a_visitor_made(self, admin_id, player_id, gm_id):
        db = SessionLocal()
        try:
            for uid in (player_id, admin_id):
                db.add(Character(user_id=uid, schema_ref="demo", name="Hero"))
                db.add(Army(user_id=uid, name="Army"))
                db.add(Pin(user_id=uid, collection="library", target=f"t-{uuid.uuid4().hex[:8]}"))
                db.add(Favorite(user_id=uid, item_type="book", item_id=uuid.uuid4().hex))
            gm_league = League(name="Visitor league", organizer_id=gm_id)
            db.add(gm_league)
            db.flush()
            db.add(LeagueMember(league_id=gm_league.id, user_id=admin_id))
            db.commit()
            league_id = gm_league.id
        finally:
            db.close()

        demo.cleanup_demo_data()

        db = SessionLocal()
        try:
            for model in (Character, Army, Pin, Favorite):
                assert db.query(model).filter_by(user_id=player_id).count() == 0, model
                assert db.query(model).filter_by(user_id=admin_id).count() >= 1, model
                db.query(model).filter_by(user_id=admin_id).delete()
            assert db.query(League).filter_by(id=league_id).first() is None
            assert db.query(LeagueMember).filter_by(league_id=league_id).count() == 0
            db.commit()
        finally:
            db.close()

    def test_keeps_what_an_admin_gave_the_account(self, admin_id, player_id):
        """The demo accounts keep their place in the showcase campaign and league."""
        system = make_game_system()
        campaign = make_campaign(admin_id)
        db = SessionLocal()
        try:
            league = League(name="Showcase", organizer_id=admin_id)
            army = Army(user_id=player_id, name="Army")
            db.add_all([league, army])
            db.flush()
            db.add(LeagueMember(league_id=league.id, user_id=player_id, army_id=army.id))
            db.add(CampaignMember(campaign_id=campaign.id, user_id=player_id, status="accepted"))
            db.add(UserAccessGrant(user_id=player_id, scope_type="system", scope_id=system.id))
            db.commit()
            league_id = league.id
        finally:
            db.close()

        demo.cleanup_demo_data()

        db = SessionLocal()
        try:
            member = db.query(LeagueMember).filter_by(league_id=league_id, user_id=player_id).one()
            assert member.army_id is None
            assert db.query(CampaignMember).filter_by(
                campaign_id=campaign.id, user_id=player_id
            ).count() == 1
            grants = db.query(UserAccessGrant).filter_by(user_id=player_id, scope_id=system.id)
            assert grants.count() == 1
            grants.delete()
            db.delete(member)
            db.flush()
            db.query(League).filter_by(id=league_id).delete()
            db.commit()
        finally:
            db.close()
