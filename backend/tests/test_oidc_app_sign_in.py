"""OIDC sign-in for the desktop and mobile apps (backend/routers/oidc/app_sign_in.py).

Runs the whole flow against the mock identity provider from
test_oidc_mock_idp: the browser starts at /login with the app's own address and
a PKCE challenge, the callback sends it to the app with a one-time code, and the
app trades the code and its verifier for a session at /app-token.
"""
import secrets
import time
import uuid
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from backend import config
from backend.config import SessionLocal
from backend.models import AuthSession, User
from backend.services.app_settings import oidc_redirect_uri
from backend.routers.oidc import _state
from backend.routers.oidc.app_sign_in import APP_CODE_TTL, is_app_redirect
from backend.tests.conftest import OIDC_CLEARED, OIDC_CONFIGURED
from backend.tests.test_oidc_mock_idp import CLIENT_ID, CLIENT_SECRET, MockIdP, _s256

APP_URI = "grimoire://oauth"
LOGIN = "/api/auth/openid/login"
CALLBACK = "/api/auth/openid/callback"
EXCHANGE = "/api/auth/openid/app-token"
TURNED_OFF = "Signing apps in through the browser is turned off"
NOT_AN_APP = "redirect_uri is not an address of a Grimoire app"


@pytest.fixture
def idp(client, admin_headers, monkeypatch):
    mock = MockIdP()
    monkeypatch.setattr(httpx, "get", mock.get)
    monkeypatch.setattr(httpx, "post", mock.post)
    monkeypatch.setattr(config, "OIDC_APP_SIGN_IN", True)
    resp = client.patch(
        "/api/settings",
        headers=admin_headers,
        json={
            "oidc_enabled": True,
            "oidc_issuer_url": mock.issuer,
            "oidc_authorization_endpoint": "",
            "oidc_token_endpoint": "",
            "oidc_userinfo_endpoint": "",
            "oidc_jwks_uri": "",
            "oidc_client_id": CLIENT_ID,
            "oidc_client_secret": CLIENT_SECRET,
            "oidc_signing_alg": "RS256",
            "oidc_auto_register": True,
            "oidc_match_by": "none",
            "oidc_groups_claim": "",
        },
    )
    assert resp.status_code == 200, resp.text
    client.cookies.clear()
    yield mock
    client.patch(
        "/api/settings",
        headers=admin_headers,
        json={**OIDC_CLEARED, "oidc_auto_register": False, "oidc_match_by": "none"},
    )


def _new_sub(idp) -> str:
    sub = f"sub-{uuid.uuid4().hex[:8]}"
    idp.id_claims = {"sub": sub, "preferred_username": sub}
    idp.userinfo = {"sub": sub}
    return sub


def _query(location: str) -> dict:
    return {k: v[0] for k, v in parse_qs(urlsplit(location).query).items()}


def _set_cookie(resp, name: str):
    for k, v in resp.headers.multi_items():
        if k.lower() == "set-cookie" and v.startswith(f"{name}="):
            return v.split(";", 1)[0].split("=", 1)[1]
    return None


def _start(client, verifier=None, **params):
    """The app opening /login in the system browser."""
    verifier = verifier or secrets.token_urlsafe(48)
    query = {
        "redirect_uri": APP_URI,
        "code_challenge": _s256(verifier),
        "code_challenge_method": "S256",
        "state": "app-state-123",
        **params,
    }
    return client.get(LOGIN, params={k: v for k, v in query.items() if v is not None},
                      follow_redirects=False)


def _app_redirect(client, idp, **params):
    """Run the browser half; returns (callback response, verifier)."""
    verifier = secrets.token_urlsafe(48)
    start = _start(client, verifier, **params)
    assert start.status_code == 302, start.text
    grant = idp.authorize(start.headers["location"])
    cb = client.get(CALLBACK, params=grant, follow_redirects=False)
    return cb, verifier


def _code(client, idp, **params):
    cb, verifier = _app_redirect(client, idp, **params)
    assert cb.status_code == 302
    assert cb.headers["location"].startswith(f"{APP_URI}?"), cb.headers["location"]
    return _query(cb.headers["location"])["code"], verifier


def _user(sub):
    db = SessionLocal()
    try:
        return db.query(User).filter_by(oidc_subject=sub).first()
    finally:
        db.close()


class TestAppSignIn:
    def test_happy_path_end_to_end(self, client, idp):
        sub = _new_sub(idp)
        cb, verifier = _app_redirect(client, idp)

        assert cb.status_code == 302
        q = _query(cb.headers["location"])
        assert cb.headers["location"].startswith(f"{APP_URI}?")
        assert set(q) == {"code", "state"}
        assert q["state"] == "app-state-123"
        # The system browser gets no session: the app can't read its cookies.
        assert _set_cookie(cb, "grimoire_session") is None
        assert _set_cookie(cb, "grimoire_refresh") is None
        # The IdP still came back to the server's own callback.
        assert idp.token_requests[-1]["redirect_uri"].endswith(CALLBACK)

        client.cookies.clear()
        resp = client.post(
            EXCHANGE,
            json={"code": q["code"], "code_verifier": verifier},
            headers={"User-Agent": "Grimoire/0.2.0", "X-Forwarded-For": "198.51.100.7"},
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert set(body) == {"token", "user"}
        assert body["user"]["username"] == sub
        assert _set_cookie(resp, "grimoire_session") == body["token"]
        refresh = _set_cookie(resp, "grimoire_refresh")
        assert refresh

        me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {body['token']}"})
        assert me.status_code == 200 and me.json()["username"] == sub

        db = SessionLocal()
        try:
            session = db.query(AuthSession).filter_by(user_id=_user(sub).id).one()
            assert session.origin == "oidc"
            assert session.user_agent == "Grimoire/0.2.0"
            assert session.ip_address == "198.51.100.7"
        finally:
            db.close()

    def test_refresh_cookie_works_on_refresh(self, client, idp):
        sub = _new_sub(idp)
        code, verifier = _code(client, idp)
        resp = client.post(EXCHANGE, json={"code": code, "code_verifier": verifier})
        refresh = _set_cookie(resp, "grimoire_refresh")
        # The app replays the cookie by hand, with nothing else in the jar.
        client.cookies.clear()
        again = client.post("/api/auth/refresh", headers={"Cookie": f"grimoire_refresh={refresh}"})
        assert again.status_code == 200, again.text
        assert again.json()["user"]["username"] == sub
        assert _set_cookie(again, "grimoire_refresh") not in (None, refresh)

    def test_state_is_optional(self, client, idp):
        _new_sub(idp)
        cb, _ = _app_redirect(client, idp, state=None)
        assert set(_query(cb.headers["location"])) == {"code"}

    def test_method_defaults_to_s256(self, client, idp):
        _new_sub(idp)
        cb, verifier = _app_redirect(client, idp, code_challenge_method=None)
        code = _query(cb.headers["location"])["code"]
        assert client.post(EXCHANGE, json={"code": code, "code_verifier": verifier}).status_code == 200

    def test_verifier_mismatch_is_refused_and_spends_the_code(self, client, idp):
        _new_sub(idp)
        code, verifier = _code(client, idp)
        bad = client.post(EXCHANGE, json={"code": code, "code_verifier": verifier + "x"})
        assert bad.status_code == 400
        assert bad.json()["detail"] == "This sign-in was started by another app"
        assert _set_cookie(bad, "grimoire_refresh") is None
        # Single use: the right verifier is too late now.
        late = client.post(EXCHANGE, json={"code": code, "code_verifier": verifier})
        assert late.status_code == 400
        assert late.json()["detail"] == "This sign-in has expired - please try again"

    def test_code_reuse_is_refused(self, client, idp):
        _new_sub(idp)
        code, verifier = _code(client, idp)
        assert client.post(EXCHANGE, json={"code": code, "code_verifier": verifier}).status_code == 200
        again = client.post(EXCHANGE, json={"code": code, "code_verifier": verifier})
        assert again.status_code == 400
        assert again.json()["detail"] == "This sign-in has expired - please try again"

    def test_expired_code_is_refused(self, client, idp):
        _new_sub(idp)
        code, verifier = _code(client, idp)
        store = _state._state_store._backend()  # type: ignore[attr-defined]
        entry = store._d[f"app-code:{code}"]
        assert entry["_ttl"] == APP_CODE_TTL
        entry["_ts"] = time.time() - APP_CODE_TTL - 1
        resp = client.post(EXCHANGE, json={"code": code, "code_verifier": verifier})
        assert resp.status_code == 400
        assert resp.json()["detail"] == "This sign-in has expired - please try again"

    def test_unknown_or_empty_code_is_refused(self, client, idp):
        for code in ("nope", ""):
            resp = client.post(EXCHANGE, json={"code": code, "code_verifier": "v" * 43})
            assert resp.status_code == 400

    def test_server_state_cannot_be_exchanged_as_a_code(self, client, idp):
        start = _start(client)
        state = _query(start.headers["location"])["state"]
        resp = client.post(EXCHANGE, json={"code": state, "code_verifier": "v" * 43})
        assert resp.status_code == 400

    def test_deleted_user_cannot_exchange(self, client, idp):
        sub = _new_sub(idp)
        code, verifier = _code(client, idp)
        db = SessionLocal()
        try:
            db.query(User).filter_by(oidc_subject=sub).delete()
            db.commit()
        finally:
            db.close()
        resp = client.post(EXCHANGE, json={"code": code, "code_verifier": verifier})
        assert resp.status_code == 400
        assert resp.json()["detail"] == "This account can no longer sign in"

    def test_disabled_at_exchange_time_is_refused(self, client, idp, monkeypatch):
        _new_sub(idp)
        code, verifier = _code(client, idp)
        monkeypatch.setattr(config, "OIDC_APP_SIGN_IN", False)
        resp = client.post(EXCHANGE, json={"code": code, "code_verifier": verifier})
        assert resp.status_code == 400
        assert resp.json()["detail"] == TURNED_OFF


class TestAppLoginValidation:
    def test_starts_the_normal_idp_flow(self, client, idp):
        start = _start(client)
        assert start.status_code == 302
        q = _query(start.headers["location"])
        # The IdP sees the server's own state, challenge and callback.
        assert q["state"] != "app-state-123"
        assert q["redirect_uri"].endswith(CALLBACK)
        assert "grimoire_oidc_flow=" in start.headers.get("set-cookie", "")

    @pytest.mark.parametrize(
        "params, detail",
        [
            ({"redirect_uri": "grimoire://evil"}, NOT_AN_APP),
            ({"redirect_uri": "https://evil.example/cb"}, NOT_AN_APP),
            ({"redirect_uri": ""}, NOT_AN_APP),
            ({"code_challenge": None}, "code_challenge is required with redirect_uri"),
            ({"code_challenge_method": "plain"}, "code_challenge_method must be S256"),
            ({"code_challenge": "short"}, "code_challenge is not a valid S256 challenge"),
            ({"state": "s" * 257}, "state must be at most 256 characters"),
        ],
    )
    def test_bad_params_are_refused(self, client, idp, params, detail):
        resp = _start(client, **params)
        assert resp.status_code == 400
        assert resp.json()["detail"] == detail

    def test_it_can_be_turned_off(self, client, idp, monkeypatch):
        monkeypatch.setattr(config, "OIDC_APP_SIGN_IN", False)
        assert _start(client).status_code == 400
        # The web flow is untouched.
        assert client.get(LOGIN, follow_redirects=False).status_code == 302

    def test_challenge_without_redirect_uri_is_the_web_flow(self, client, idp):
        sub = _new_sub(idp)
        start = client.get(
            LOGIN,
            params={"return_to": "/library", "code_challenge": "x", "state": "y"},
            follow_redirects=False,
        )
        grant = idp.authorize(start.headers["location"])
        cb = client.get(CALLBACK, params=grant, follow_redirects=False)
        assert cb.headers["location"] == "/library"
        assert _set_cookie(cb, "grimoire_refresh")
        assert _user(sub) is not None


class TestAppCallbackErrors:
    def test_idp_error_goes_back_to_the_app(self, client, idp):
        start = _start(client)
        state = _query(start.headers["location"])["state"]
        cb = client.get(
            CALLBACK, params={"state": state, "error": "access_denied"}, follow_redirects=False
        )
        assert cb.status_code == 302
        assert cb.headers["location"].startswith(f"{APP_URI}?")
        q = _query(cb.headers["location"])
        assert q == {
            "error": "sign-in was cancelled or refused at the identity provider",
            "state": "app-state-123",
        }

    def test_token_exchange_failure_goes_back_to_the_app(self, client, idp, monkeypatch):
        _new_sub(idp)

        def refuse(url, data=None, **_):
            return MockIdP._json(url, {"error": "invalid_grant"}, status=400, method="POST")

        monkeypatch.setattr(httpx, "post", refuse)
        cb, _ = _app_redirect(client, idp)
        assert _query(cb.headers["location"])["error"] == "token exchange failed"
        assert cb.headers["location"].startswith(f"{APP_URI}?")

    def test_unknown_state_keeps_the_web_error(self, client, idp):
        _start(client)
        cb = client.get(CALLBACK, params={"state": "bogus", "code": "c"}, follow_redirects=False)
        assert cb.headers["location"].startswith("/login?oidc_error=")

    def test_other_browser_goes_back_to_the_app(self, client, idp):
        start = _start(client)
        grant = idp.authorize(start.headers["location"])
        client.cookies.clear()
        cb = client.get(CALLBACK, params=grant, follow_redirects=False)
        assert cb.headers["location"].startswith(f"{APP_URI}?")
        error = _query(cb.headers["location"])["error"]
        base = oidc_redirect_uri().removesuffix("/api/auth/openid/callback")
        assert error == f"to sign in this way, connect the app to {base}"

    def test_turned_off_mid_flow_signs_nobody_in(self, client, idp, monkeypatch):
        _new_sub(idp)
        start = _start(client)
        grant = idp.authorize(start.headers["location"])
        monkeypatch.setattr(config, "OIDC_APP_SIGN_IN", False)
        cb = client.get(CALLBACK, params=grant, follow_redirects=False)
        assert "turned off" in _query(cb.headers["location"])["error"]
        assert _set_cookie(cb, "grimoire_refresh") is None


class TestAuthConfigFlag:
    def test_flag_follows_oidc_and_the_switch(self, client, admin_headers, monkeypatch):
        monkeypatch.setattr(config, "OIDC_APP_SIGN_IN", True)
        assert client.get("/api/auth/config").json()["oidc_app_sign_in"] is False
        client.patch("/api/settings", headers=admin_headers, json=OIDC_CONFIGURED)
        try:
            assert client.get("/api/auth/config").json()["oidc_app_sign_in"] is True
            monkeypatch.setattr(config, "OIDC_APP_SIGN_IN", False)
            assert client.get("/api/auth/config").json()["oidc_app_sign_in"] is False
        finally:
            client.patch("/api/settings", headers=admin_headers, json=OIDC_CLEARED)


class TestAppAddresses:
    @pytest.mark.parametrize(
        "uri", ["grimoire://oauth", "http://127.0.0.1:1024/oauth", "http://127.0.0.1:65535/oauth"]
    )
    def test_an_apps_own(self, uri):
        assert is_app_redirect(uri)

    @pytest.mark.parametrize(
        "uri",
        [
            "",
            "grimoire://oauth/",
            "grimoire://oauth?x=1",
            "grimoire://evil",
            "https://127.0.0.1:5000/oauth",
            "http://127.0.0.1/oauth",
            "http://127.0.0.1:80/oauth",
            "http://127.0.0.1:65536/oauth",
            "http://127.0.0.1:5000/other",
            "http://127.0.0.1:5000/oauth?next=https://evil.example",
            "http://127.0.0.1:5000/oauth\n",
            "http://127.0.0.1:5000@evil.example/oauth",
            "http://127.0.0.1.evil.example:5000/oauth",
            "http://localhost:5000/oauth",
            "http://192.168.1.5:5000/oauth",
            "javascript:alert(1)",
        ],
    )
    def test_nowhere_else(self, uri):
        assert not is_app_redirect(uri)

    def test_a_desktop_app_signs_in_through_its_own_computer(self, client, idp):
        _new_sub(idp)
        uri = "http://127.0.0.1:49731/oauth"
        cb, verifier = _app_redirect(client, idp, redirect_uri=uri)
        assert cb.headers["location"].startswith(f"{uri}?")
        assert cb.headers["cache-control"] == "no-store"
        code = _query(cb.headers["location"])["code"]
        resp = client.post(EXCHANGE, json={"code": code, "code_verifier": verifier})
        assert resp.status_code == 200, resp.text


class TestStateStoreTTL:
    def test_memory_store_honours_a_shorter_ttl(self):
        store = _state.MemoryStateStore()
        store.put("short", {"a": 1}, ttl=5)
        store.put("long", {"b": 2})
        store._d["short"]["_ts"] -= 6
        store._d["long"]["_ts"] -= 6
        assert store.pop("short") is None
        assert store.pop("long")["b"] == 2

    def test_valkey_store_passes_the_ttl(self):
        from backend.tests.test_oidc_state import FakeValkey

        fake = FakeValkey()
        store = _state.ValkeyStateStore(fake)
        store.put("k", {"a": 1}, ttl=60)
        assert fake.ttls["oidc:state:k"] == 60
