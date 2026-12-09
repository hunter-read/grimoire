"""A player's or guest's token, once its account is deleted or its session ended.

Their access tokens are trusted on reads until they expire, but a write checks
the account first, so it is a 401 rather than a row written for an account
that is gone (which the database refuses, and the route answered with a 500).
"""
import pytest

from backend import auth
from backend.tests.test_users_me import _make_user


def _writes(client, headers):
    """Two writes that store a row under the caller's account."""
    return [
        client.post(
            "/api/audio-sets",
            json={"kind": "playlist", "name": "Gone", "entries": []},
            headers=headers,
        ),
        client.post(
            "/api/saved-filters",
            json={"scope": "systems", "name": "Gone", "state": {}},
            headers=headers,
        ),
    ]


def _prefs_ok(client, headers):
    resp = client.patch("/api/users/me/preferences", json={"allow_explicit": False}, headers=headers)
    return resp.status_code == 200


class TestDeletedAccount:
    def test_a_deleted_players_token_is_refused_on_writes(self, client, admin_headers):
        user, headers = _make_user(client, admin_headers)
        assert all(r.status_code == 200 for r in _writes(client, headers))
        assert client.delete(f"/api/users/{user['id']}", headers=admin_headers).status_code in (
            200,
            204,
        )
        for resp in _writes(client, headers):
            assert resp.status_code == 401, resp.text
            assert resp.json()["detail"] == "User no longer exists"

    def test_put_patch_and_delete_are_writes_too(self, client, admin_headers):
        user, headers = _make_user(client, admin_headers)
        saved = client.post(
            "/api/saved-filters",
            json={"scope": "systems", "name": "Kept", "state": {}},
            headers=headers,
        ).json()
        client.delete(f"/api/users/{user['id']}", headers=admin_headers)
        for resp in (
            client.put("/api/themes/selection", json={"mode": "light"}, headers=headers),
            client.patch(
                f"/api/saved-filters/{saved['id']}", json={"name": "New"}, headers=headers
            ),
            client.patch(
                "/api/users/me/preferences", json={"display_name": "Late"}, headers=headers
            ),
            client.delete(f"/api/saved-filters/{saved['id']}", headers=headers),
        ):
            assert resp.status_code == 401, resp.text

    def test_reads_still_answer_until_the_token_expires(self, client, admin_headers):
        """The trade documented in docs/security.md: reads read no account."""
        user, headers = _make_user(client, admin_headers)
        client.delete(f"/api/users/{user['id']}", headers=admin_headers)
        resp = client.get("/api/audio-sets", headers=headers)
        assert resp.status_code == 200
        assert resp.json() == {"sets": []}

    def test_a_deleted_guests_token_is_refused_on_writes(
        self, client, admin_headers, gm_headers
    ):
        client.patch("/api/settings", json={"guest_access_enabled": True}, headers=admin_headers)
        try:
            c = client.post(
                "/api/campaigns", json={"name": "Gone guest", "is_gm_campaign": True},
                headers=gm_headers,
            ).json()
            made = client.post(
                f"/api/campaigns/{c['id']}/guests", json={"nickname": "Wren"}, headers=gm_headers
            ).json()
            login = client.post("/api/auth/guest-login", json={"code": made["guest_code"]})
            client.cookies.clear()
            headers = {"Authorization": f"Bearer {login.json()['token']}"}
            assert _prefs_ok(client, headers)
            client.delete(f"/api/users/{made['user_id']}", headers=admin_headers)
            resp = client.patch(
                "/api/users/me/preferences", json={"display_name": "Wren 2"}, headers=headers
            )
            assert resp.status_code == 401
            assert resp.json()["detail"] == "User no longer exists"
        finally:
            client.patch(
                "/api/settings", json={"guest_access_enabled": False}, headers=admin_headers
            )

    def test_a_self_deleted_account_is_refused_too(self, client, admin_headers):
        _, headers = _make_user(client, admin_headers)
        assert client.delete("/api/users/me", headers=headers).status_code in (200, 204)
        assert all(r.status_code == 401 for r in _writes(client, headers))

    def test_an_ended_session_is_refused_on_writes(self, client, admin_headers):
        user, headers = _make_user(client, admin_headers)
        # An admin's password reset ends every session the account had.
        resp = client.patch(
            f"/api/users/{user['id']}", json={"password": "a-brand-new-pass-1"},
            headers=admin_headers,
        )
        assert resp.status_code == 200, resp.text
        for resp in _writes(client, headers):
            assert resp.status_code == 401
            assert "Session has ended" in resp.json()["detail"]


class TestOnlyWritesAreChecked:
    @pytest.fixture
    def checks(self, monkeypatch):
        calls = []
        real = auth._refresh_role

        def counting(user):
            calls.append(user.role)
            return real(user)

        monkeypatch.setattr(auth, "_refresh_role", counting)
        return calls

    def test_a_players_read_reads_no_account(self, client, player_headers, checks):
        assert client.get("/api/audio-sets", headers=player_headers).status_code == 200
        assert checks == []

    def test_a_players_write_reads_it_once(self, client, player_headers, checks):
        resp = client.post(
            "/api/saved-filters",
            json={"scope": "systems", "name": "Once", "state": {}},
            headers=player_headers,
        )
        assert resp.status_code == 200, resp.text
        assert checks == ["player"]

    def test_a_gms_read_is_checked_once_as_before(self, client, gm_headers, checks):
        assert client.get("/api/audio-sets", headers=gm_headers).status_code == 200
        assert checks == ["gm"]
