"""Who may manage a campaign's people, and what happens to a membership's
characters and invitations as people come and go.

Each test makes its own users, so a role change or a removal never touches the
shared ``gm``/``player`` fixture accounts other files rely on.
"""
import uuid

import pytest

from backend.config import SessionLocal
from backend.models import CampaignMember


SCHEMA = {
    "id": "membership-roles-demo",
    "name": "Membership Roles Demo",
    "fields": {"hp": {"type": "number", "label": "HP", "default": 10}},
}


def _uid():
    return uuid.uuid4().hex[:8]


def _make_user(client, admin_headers, role="player"):
    """Create a user and sign in. Returns (id, headers, username, password)."""
    username = f"members-{_uid()}"
    password = "membership-roles-pass"
    resp = client.post(
        "/api/users",
        json={"username": username, "password": password, "role": role},
        headers=admin_headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"], _login(client, username, password), username, password


def _login(client, username, password):
    login = client.post("/api/auth/login", json={"username": username, "password": password})
    assert login.status_code == 200, login.text
    return {"Authorization": f"Bearer {login.json()['token']}"}


def _set_role(client, admin_headers, user_id, role):
    resp = client.patch(f"/api/users/{user_id}", json={"role": role}, headers=admin_headers)
    assert resp.status_code == 200, resp.text


def _gm_campaign(client, headers):
    resp = client.post(
        "/api/campaigns", json={"name": f"Table {_uid()}", "is_gm_campaign": True}, headers=headers
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def _invite(client, owner, campaign_id, user_id):
    return client.post(
        f"/api/campaigns/{campaign_id}/invite", json={"user_id": user_id}, headers=owner
    )


def _join(client, owner, campaign_id, user_id, headers):
    assert _invite(client, owner, campaign_id, user_id).status_code == 201
    resp = client.patch(
        f"/api/campaigns/{campaign_id}/members/{user_id}",
        json={"status": "accepted"},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text


def _member_status(campaign_id, user_id):
    db = SessionLocal()
    try:
        row = db.query(CampaignMember).filter_by(campaign_id=campaign_id, user_id=user_id).first()
        return row.status if row else None
    finally:
        db.close()


@pytest.fixture
def guest_access(client, admin_headers):
    before = client.get("/api/settings", headers=admin_headers).json()["guest_access_enabled"]
    resp = client.patch("/api/settings", json={"guest_access_enabled": True}, headers=admin_headers)
    assert resp.status_code == 200, resp.text
    yield
    client.patch("/api/settings", json={"guest_access_enabled": before}, headers=admin_headers)


# ---------------------------------------------------------------------------
# Inviting and guests need a group campaign and a GM or admin
# ---------------------------------------------------------------------------


class TestManagingPeopleNeedsAGm:
    def test_a_players_personal_campaign_lists_nobody_to_invite(self, client, admin_headers):
        _, player, _, _ = _make_user(client, admin_headers)
        cid = client.post("/api/campaigns", json={"name": "Solo"}, headers=player).json()["id"]
        resp = client.get(f"/api/campaigns/{cid}/eligible-members", headers=player)
        assert resp.status_code == 400

    def test_a_gms_personal_campaign_lists_nobody_to_invite(self, client, admin_headers):
        _, gm, _, _ = _make_user(client, admin_headers, "gm")
        cid = client.post("/api/campaigns", json={"name": "Prep"}, headers=gm).json()["id"]
        assert client.get(f"/api/campaigns/{cid}/eligible-members", headers=gm).status_code == 400

    def test_a_gm_still_lists_invitable_users(self, client, admin_headers):
        _, gm, _, _ = _make_user(client, admin_headers, "gm")
        cid = _gm_campaign(client, gm)
        resp = client.get(f"/api/campaigns/{cid}/eligible-members", headers=gm)
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)

    def test_a_gm_made_a_player_can_no_longer_invite_or_add_guests(
        self, client, admin_headers, guest_access
    ):
        gm_id, gm, username, password = _make_user(client, admin_headers, "gm")
        cid = _gm_campaign(client, gm)
        guest = client.post(f"/api/campaigns/{cid}/guests", json={"nickname": "Ana"}, headers=gm)
        assert guest.status_code == 201, guest.text
        target_id, _, _, _ = _make_user(client, admin_headers)

        _set_role(client, admin_headers, gm_id, "player")
        demoted = _login(client, username, password)

        resp = client.post(f"/api/campaigns/{cid}/guests", json={"nickname": "Bo"}, headers=demoted)
        assert resp.status_code == 403
        regen = client.post(
            f"/api/campaigns/{cid}/guests/{guest.json()['id']}/regenerate", headers=demoted
        )
        # A new code, which takes back a shared one, stays theirs to issue.
        assert regen.status_code == 200
        assert _invite(client, demoted, cid, target_id).status_code == 403
        listing = client.get(f"/api/campaigns/{cid}/eligible-members", headers=demoted)
        assert listing.status_code == 403
        # Their existing guests can still be seen and removed.
        assert client.get(f"/api/campaigns/{cid}/guests", headers=demoted).status_code == 200
        removed = client.delete(
            f"/api/campaigns/{cid}/guests/{guest.json()['id']}", headers=demoted
        )
        assert removed.status_code == 204

    def test_an_admin_still_runs_their_own_table(self, client, admin_headers, guest_access):
        cid = _gm_campaign(client, admin_headers)
        resp = client.post(
            f"/api/campaigns/{cid}/guests", json={"nickname": "Cy"}, headers=admin_headers
        )
        assert resp.status_code == 201
        target_id, _, _, _ = _make_user(client, admin_headers)
        assert _invite(client, admin_headers, cid, target_id).status_code == 201
