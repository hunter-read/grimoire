"""Who may manage a campaign's people, and what happens to a membership's
characters and invitations as people come and go.

Each test makes its own users, so a role change or a removal never touches the
shared ``gm``/``player`` fixture accounts other files rely on.
"""
import uuid

import pytest

from backend.config import SessionLocal
from backend.models import CampaignMember, Character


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


# ---------------------------------------------------------------------------
# An admin who joined a campaign is a player there
# ---------------------------------------------------------------------------


@pytest.fixture
def admin_at_the_table(client, admin_headers, admin_id):
    """A GM's campaign with the admin and a player both joined, and one session
    whose GM note has an internal part."""
    _, gm, _, _ = _make_user(client, admin_headers, "gm")
    cid = _gm_campaign(client, gm)
    player_id, player, _, _ = _make_user(client, admin_headers)
    _join(client, gm, cid, admin_id, admin_headers)
    _join(client, gm, cid, player_id, player)
    sid = client.post(
        f"/api/campaigns/{cid}/sessions", json={"session_date": "2031-03-04"}, headers=gm
    ).json()["id"]
    resp = client.put(
        f"/api/campaigns/{cid}/sessions/{sid}/notes/gm",
        json={"internal_content": "the vizier is the dragon", "external_content": "a feast"},
        headers=gm,
    )
    assert resp.status_code == 200, resp.text
    return {"id": cid, "session_id": sid, "gm": gm, "player_id": player_id}


class TestAnAdminMemberIsAPlayer:
    def test_the_session_hides_the_gms_internal_note(
        self, client, admin_headers, admin_at_the_table
    ):
        t = admin_at_the_table
        url = f"/api/campaigns/{t['id']}/sessions/{t['session_id']}"
        gm_note = client.get(url, headers=admin_headers).json()["gm_note"]
        assert gm_note["external_content"] == "a feast"
        assert gm_note.get("internal_content") is None
        # The GM still sees it.
        assert client.get(url, headers=t["gm"]).json()["gm_note"]["internal_content"]

    def test_search_skips_the_gms_internal_note(self, client, admin_headers, admin_at_the_table):
        t = admin_at_the_table
        url = f"/api/campaigns/{t['id']}/sessions/search"
        hits = client.get(url, params={"q": "vizier"}, headers=admin_headers).json()["results"]
        assert hits == []
        gm_hits = client.get(url, params={"q": "vizier"}, headers=t["gm"]).json()["results"]
        assert [h["note_type"] for h in gm_hits] == ["gm_internal"]

    def test_availability_is_their_own_only(self, client, admin_headers, admin_at_the_table):
        t = admin_at_the_table
        url = f"/api/campaigns/{t['id']}/availability/2031-03-11"
        other = client.put(
            url, json={"status": "unavailable", "user_id": t["player_id"]}, headers=admin_headers
        )
        assert other.status_code == 403
        cancel = client.put(
            url, json={"status": "available", "is_cancelled": True}, headers=admin_headers
        )
        assert cancel.status_code == 403
        own = client.put(url, json={"status": "tentative"}, headers=admin_headers)
        assert own.status_code == 200
        # The GM still sets a player's and cancels.
        gm_sets = client.put(
            url, json={"status": "unavailable", "user_id": t["player_id"]}, headers=t["gm"]
        )
        assert gm_sets.status_code == 200
        gm_cancels = client.put(
            url, json={"status": "available", "is_cancelled": True}, headers=t["gm"]
        )
        assert gm_cancels.status_code == 200


# ---------------------------------------------------------------------------
# A character leaves the campaign with its player
# ---------------------------------------------------------------------------


@pytest.fixture
def party(client, admin_headers, admin_id):
    """A GM's campaign with a player whose sheet the GM may edit, and the admin
    joined as a fellow player."""
    gm_id, gm, _, _ = _make_user(client, admin_headers, "gm")
    cid = _gm_campaign(client, gm)
    player_id, player, _, _ = _make_user(client, admin_headers)
    _join(client, gm, cid, player_id, player)
    _join(client, gm, cid, admin_id, admin_headers)
    resp = client.post("/api/characters/schemas", json={"document": SCHEMA}, headers=player)
    assert resp.status_code == 200, resp.text
    pc = client.post(
        "/api/characters",
        json={"schema_ref": SCHEMA["id"], "name": "Hero", "campaign_id": cid},
        headers=player,
    )
    assert pc.status_code == 200, pc.text
    char_id = pc.json()["id"]
    resp = client.put(f"/api/characters/{char_id}", json={"gm_can_edit": True}, headers=player)
    assert resp.status_code == 200, resp.text
    # Before anyone leaves, the GM edits and the table reads.
    assert client.put(
        f"/api/characters/{char_id}", json={"name": "Hero II"}, headers=gm
    ).status_code == 200
    assert client.get(f"/api/characters/{char_id}", headers=admin_headers).status_code == 200
    yield {"id": cid, "gm": gm, "player_id": player_id, "player": player, "char_id": char_id}
    db = SessionLocal()
    try:
        db.query(Character).filter_by(id=char_id).delete()
        db.commit()
    finally:
        db.close()
    client.delete(f"/api/characters/schemas/{SCHEMA['id']}", headers=player)


def _assert_detached(client, admin_headers, party):
    url = f"/api/characters/{party['char_id']}"
    assert client.get(url, headers=party["gm"]).status_code == 404
    assert client.put(url, json={"name": "Taken"}, headers=party["gm"]).status_code == 404
    assert client.get(url, headers=admin_headers).status_code == 404
    mine = client.get(url, headers=party["player"])
    assert mine.status_code == 200
    assert mine.json()["campaign_id"] is None
    assert mine.json()["gm_can_edit"] is False
    assert mine.json()["name"] == "Hero II"


class TestACharacterLeavesWithItsPlayer:
    def test_when_the_gm_removes_the_player(self, client, admin_headers, party):
        resp = client.delete(
            f"/api/campaigns/{party['id']}/members/{party['player_id']}", headers=party["gm"]
        )
        assert resp.status_code == 204
        _assert_detached(client, admin_headers, party)

    def test_when_the_player_leaves(self, client, admin_headers, party):
        resp = client.delete(
            f"/api/campaigns/{party['id']}/members/{party['player_id']}", headers=party["player"]
        )
        assert resp.status_code == 204
        _assert_detached(client, admin_headers, party)

    def test_when_the_player_declines_after_joining(self, client, admin_headers, party):
        resp = client.patch(
            f"/api/campaigns/{party['id']}/members/{party['player_id']}",
            json={"status": "declined"},
            headers=party["player"],
        )
        assert resp.status_code == 200
        assert _member_status(party["id"], party["player_id"]) is None
        _assert_detached(client, admin_headers, party)

    def test_other_campaigns_keep_their_characters(self, client, admin_headers, party):
        # A second character, in a campaign the player owns, is untouched.
        own = client.post("/api/campaigns", json={"name": "Mine"}, headers=party["player"])
        mine = client.post(
            "/api/characters",
            json={"schema_ref": SCHEMA["id"], "name": "Alt", "campaign_id": own.json()["id"]},
            headers=party["player"],
        ).json()
        client.delete(
            f"/api/campaigns/{party['id']}/members/{party['player_id']}", headers=party["gm"]
        )
        kept = client.get(f"/api/characters/{mine['id']}", headers=party["player"]).json()
        assert kept["campaign_id"] == own.json()["id"]

    def test_when_the_gm_removes_a_guest_kept_by_another_campaign(
        self, client, admin_headers, guest_access
    ):
        _, gm, _, _ = _make_user(client, admin_headers, "gm")
        cid = _gm_campaign(client, gm)
        other_cid = _gm_campaign(client, gm)
        guest = client.post(
            f"/api/campaigns/{cid}/guests", json={"nickname": "Dee"}, headers=gm
        ).json()
        db = SessionLocal()
        try:
            # As an admin merge leaves it: the same guest in a second campaign.
            db.add(CampaignMember(campaign_id=other_cid, user_id=guest["user_id"], status="accepted"))
            row = Character(
                user_id=guest["user_id"],
                schema_ref=SCHEMA["id"],
                name="Guest hero",
                campaign_id=cid,
                gm_can_edit=True,
            )
            db.add(row)
            db.commit()
            char_id = row.id
        finally:
            db.close()
        resp = client.delete(f"/api/campaigns/{cid}/guests/{guest['id']}", headers=gm)
        assert resp.status_code == 204
        db = SessionLocal()
        try:
            row = db.query(Character).filter_by(id=char_id).one()
            assert row.campaign_id is None
            assert row.gm_can_edit is False
            db.delete(row)
            db.commit()
        finally:
            db.close()


    def test_a_merged_guests_character_leaves_a_campaign_the_target_only_was_invited_to(
        self, client, admin_headers, guest_access
    ):
        _, gm, _, _ = _make_user(client, admin_headers, "gm")
        cid = _gm_campaign(client, gm)
        guest = client.post(
            f"/api/campaigns/{cid}/guests", json={"nickname": "Fay"}, headers=gm
        ).json()
        target_id, _, _, _ = _make_user(client, admin_headers)
        assert _invite(client, gm, cid, target_id).status_code == 201
        db = SessionLocal()
        try:
            row = Character(
                user_id=guest["user_id"],
                schema_ref=SCHEMA["id"],
                name="Merged hero",
                campaign_id=cid,
                gm_can_edit=True,
            )
            db.add(row)
            db.commit()
            char_id = row.id
        finally:
            db.close()
        resp = client.post(
            f"/api/users/{target_id}/merge",
            json={"source_ids": [guest["user_id"]]},
            headers=admin_headers,
        )
        assert resp.status_code == 200, resp.text
        # The target's own invitation won over the guest's membership.
        assert _member_status(cid, target_id) == "invited"
        db = SessionLocal()
        try:
            row = db.query(Character).filter_by(id=char_id).one()
            assert row.user_id == target_id
            assert row.campaign_id is None
            assert row.gm_can_edit is False
            db.delete(row)
            db.commit()
        finally:
            db.close()

    def test_a_merged_guests_character_stays_where_the_target_plays(
        self, client, admin_headers, guest_access
    ):
        _, gm, _, _ = _make_user(client, admin_headers, "gm")
        cid = _gm_campaign(client, gm)
        guest = client.post(
            f"/api/campaigns/{cid}/guests", json={"nickname": "Gil"}, headers=gm
        ).json()
        target_id, _, _, _ = _make_user(client, admin_headers)
        db = SessionLocal()
        try:
            row = Character(
                user_id=guest["user_id"], schema_ref=SCHEMA["id"], name="Kept", campaign_id=cid
            )
            db.add(row)
            db.commit()
            char_id = row.id
        finally:
            db.close()
        resp = client.post(
            f"/api/users/{target_id}/merge",
            json={"source_ids": [guest["user_id"]]},
            headers=admin_headers,
        )
        assert resp.status_code == 200, resp.text
        db = SessionLocal()
        try:
            row = db.query(Character).filter_by(id=char_id).one()
            assert (row.user_id, row.campaign_id) == (target_id, cid)
            db.delete(row)
            db.commit()
        finally:
            db.close()


# ---------------------------------------------------------------------------
# Invitations are answered by the invitee, once
# ---------------------------------------------------------------------------


class TestInvitations:
    def test_the_gm_cannot_accept_for_the_invitee(self, client, admin_headers):
        _, gm, _, _ = _make_user(client, admin_headers, "gm")
        cid = _gm_campaign(client, gm)
        target_id, _, _, _ = _make_user(client, admin_headers)
        assert _invite(client, gm, cid, target_id).status_code == 201
        url = f"/api/campaigns/{cid}/members/{target_id}"
        for status in ("accepted", "declined"):
            resp = client.patch(url, json={"status": status}, headers=gm)
            assert resp.status_code == 403, status
        assert _member_status(cid, target_id) == "invited"

    def test_the_gm_still_sets_a_members_character_name(self, client, admin_headers):
        _, gm, _, _ = _make_user(client, admin_headers, "gm")
        cid = _gm_campaign(client, gm)
        target_id, target, _, _ = _make_user(client, admin_headers)
        _join(client, gm, cid, target_id, target)
        resp = client.patch(
            f"/api/campaigns/{cid}/members/{target_id}",
            json={"character_name": "Vex"},
            headers=gm,
        )
        assert resp.status_code == 200
        assert resp.json()["character_name"] == "Vex"

    def test_a_declined_invitation_cannot_be_accepted_later(self, client, admin_headers):
        _, gm, _, _ = _make_user(client, admin_headers, "gm")
        cid = _gm_campaign(client, gm)
        target_id, target, _, _ = _make_user(client, admin_headers)
        assert _invite(client, gm, cid, target_id).status_code == 201
        url = f"/api/campaigns/{cid}/members/{target_id}"
        declined = client.patch(url, json={"status": "declined"}, headers=target)
        assert declined.status_code == 200
        assert declined.json()["status"] == "declined"
        assert _member_status(cid, target_id) is None
        assert client.patch(url, json={"status": "accepted"}, headers=target).status_code == 404
        assert client.get(f"/api/campaigns/{cid}", headers=target).status_code == 403
        # The GM can invite them again.
        assert _invite(client, gm, cid, target_id).status_code == 201

    def test_a_guest_cannot_be_invited_into_another_campaign(
        self, client, admin_headers, guest_access
    ):
        _, gm, _, _ = _make_user(client, admin_headers, "gm")
        cid = _gm_campaign(client, gm)
        other_cid = _gm_campaign(client, gm)
        guest = client.post(
            f"/api/campaigns/{cid}/guests", json={"nickname": "Eve"}, headers=gm
        ).json()
        resp = _invite(client, gm, other_cid, guest["user_id"])
        assert resp.status_code == 400
        assert _member_status(other_cid, guest["user_id"]) is None

    def test_an_older_declined_row_cannot_be_accepted_but_can_be_reinvited(
        self, client, admin_headers
    ):
        _, gm, _, _ = _make_user(client, admin_headers, "gm")
        cid = _gm_campaign(client, gm)
        target_id, target, _, _ = _make_user(client, admin_headers)
        # As declining left it before declining removed the row.
        db = SessionLocal()
        try:
            db.add(CampaignMember(campaign_id=cid, user_id=target_id, status="declined"))
            db.commit()
        finally:
            db.close()
        url = f"/api/campaigns/{cid}/members/{target_id}"
        assert client.patch(url, json={"status": "accepted"}, headers=target).status_code == 409
        assert _member_status(cid, target_id) == "declined"

        listed = client.get(f"/api/campaigns/{cid}/eligible-members", headers=gm).json()
        assert next(u for u in listed if u["id"] == target_id)["already_invited"] is False
        assert _invite(client, gm, cid, target_id).status_code == 201
        assert _member_status(cid, target_id) == "invited"
        listed = client.get(f"/api/campaigns/{cid}/eligible-members", headers=gm).json()
        assert next(u for u in listed if u["id"] == target_id)["already_invited"] is True
        assert client.patch(url, json={"status": "accepted"}, headers=target).status_code == 200

    def test_a_member_cannot_accept_twice(self, client, admin_headers):
        _, gm, _, _ = _make_user(client, admin_headers, "gm")
        cid = _gm_campaign(client, gm)
        target_id, target, _, _ = _make_user(client, admin_headers)
        _join(client, gm, cid, target_id, target)
        resp = client.patch(
            f"/api/campaigns/{cid}/members/{target_id}",
            json={"status": "accepted"},
            headers=target,
        )
        assert resp.status_code == 409
        assert _member_status(cid, target_id) == "accepted"
