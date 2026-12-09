"""Adding people to a league needs its organiser to be a GM or an admin now.

Each test makes its own organiser, so a role change never touches the shared
``gm`` fixture account other files rely on.
"""
import uuid

import pytest

from backend.tests.conftest import make_game_system


def _make_user(client, admin_headers, role):
    username = f"league-org-{uuid.uuid4().hex[:8]}"
    password = "league-organiser-pass"
    resp = client.post(
        "/api/users",
        json={"username": username, "password": password, "role": role},
        headers=admin_headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"], username, password


def _login(client, username, password):
    resp = client.post("/api/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['token']}"}


@pytest.fixture
def guest_access(client, admin_headers):
    before = client.get("/api/settings", headers=admin_headers).json()["guest_access_enabled"]
    resp = client.patch("/api/settings", json={"guest_access_enabled": True}, headers=admin_headers)
    assert resp.status_code == 200, resp.text
    yield
    client.patch("/api/settings", json={"guest_access_enabled": before}, headers=admin_headers)


@pytest.fixture
def demoted_league(client, admin_headers, guest_access):
    """A league whose organiser has since been made a player, with one guest."""
    organiser_id, username, password = _make_user(client, admin_headers, "gm")
    organiser = _login(client, username, password)
    system = make_game_system(game_type="wargame")
    resp = client.post(
        "/api/leagues",
        json={"name": "Spring League", "game_system_id": system.id},
        headers=organiser,
    )
    assert resp.status_code == 201, resp.text
    league_id = resp.json()["id"]
    guest = client.post(
        f"/api/leagues/{league_id}/guests", json={"nickname": "Ash"}, headers=organiser
    )
    assert guest.status_code == 201, guest.text
    resp = client.patch(
        f"/api/users/{organiser_id}", json={"role": "player"}, headers=admin_headers
    )
    assert resp.status_code == 200, resp.text
    yield {
        "id": league_id,
        "headers": _login(client, username, password),
        "guest_id": guest.json()["user_id"],
    }
    client.delete(f"/api/leagues/{league_id}", headers=admin_headers)


def test_a_demoted_organiser_adds_no_one(client, admin_headers, demoted_league):
    lid, headers = demoted_league["id"], demoted_league["headers"]
    player_id, _, _ = _make_user(client, admin_headers, "player")
    assert client.get(f"/api/leagues/{lid}/eligible-members", headers=headers).status_code == 403
    added = client.post(f"/api/leagues/{lid}/members", json={"user_id": player_id}, headers=headers)
    assert added.status_code == 403
    guest = client.post(f"/api/leagues/{lid}/guests", json={"nickname": "Bo"}, headers=headers)
    assert guest.status_code == 403


def test_a_demoted_organiser_still_looks_after_their_guests(client, demoted_league):
    lid, headers, guest_id = (
        demoted_league["id"],
        demoted_league["headers"],
        demoted_league["guest_id"],
    )
    assert client.get(f"/api/leagues/{lid}/guests", headers=headers).status_code == 200
    regen = client.post(f"/api/leagues/{lid}/guests/{guest_id}/regenerate", headers=headers)
    assert regen.status_code == 200
    assert client.delete(f"/api/leagues/{lid}/guests/{guest_id}", headers=headers).status_code < 300


def test_an_admin_still_adds_people_to_any_league(client, admin_headers, demoted_league):
    lid = demoted_league["id"]
    player_id, _, _ = _make_user(client, admin_headers, "player")
    eligible = client.get(f"/api/leagues/{lid}/eligible-members", headers=admin_headers)
    assert eligible.status_code == 200
    added = client.post(
        f"/api/leagues/{lid}/members", json={"user_id": player_id}, headers=admin_headers
    )
    assert added.status_code == 201
    guest = client.post(
        f"/api/leagues/{lid}/guests", json={"nickname": "Cy"}, headers=admin_headers
    )
    assert guest.status_code == 201
