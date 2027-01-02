"""OIDC sign-in for the desktop and mobile apps (backend/routers/oidc/app_sign_in.py).

Runs the whole flow against the mock identity provider from
test_oidc_mock_idp: the browser starts at /login with the app's own address and
a PKCE challenge, the callback sends it to the page that asks "Sign this app in
as you?", a yes sends it to the app with a one-time code, and the app trades the
code and its verifier for a session at /app-token.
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
from backend.routers.oidc.app_confirm import APP_CONFIRM_COOKIE, APP_CONFIRM_TTL
from backend.routers.oidc.app_sign_in import APP_CODE_TTL, is_app_redirect
from backend.tests.conftest import OIDC_CLEARED, OIDC_CONFIGURED
from backend.tests.test_oidc_mock_idp import CLIENT_ID, CLIENT_SECRET, MockIdP, _s256

APP_URI = "grimoire://oauth"
LOGIN = "/api/auth/openid/login"
CALLBACK = "/api/auth/openid/callback"
EXCHANGE = "/api/auth/openid/app-token"
ASK = "/api/auth/openid/app-sign-in"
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


def _callback(client, idp, **params):
    """Sign in at the provider; returns (callback response, verifier)."""
    verifier = secrets.token_urlsafe(48)
    start = _start(client, verifier, **params)
    assert start.status_code == 302, start.text
    grant = idp.authorize(start.headers["location"])
    cb = client.get(CALLBACK, params=grant, follow_redirects=False)
    return cb, verifier


def _asked(cb) -> str:
    """The id of the request the callback's page asks about."""
    assert cb.status_code == 302
    assert cb.headers["location"].startswith("/oauth/app?"), cb.headers["location"]
    return _query(cb.headers["location"])["request"]


def _answer(client, request_id, allow=True):
    return client.post(f"{ASK}/{request_id}", json={"allow": allow})


def _back_to_app(client, idp, **params):
    """Run the whole browser half; returns (the app's address, verifier)."""
    cb, verifier = _callback(client, idp, **params)
    answer = _answer(client, _asked(cb))
    assert answer.status_code == 200, answer.text
    return answer.json()["redirect_to"], verifier


def _code(client, idp, **params):
    address, verifier = _back_to_app(client, idp, **params)
    assert address.startswith(f"{APP_URI}?"), address
    return _query(address)["code"], verifier


def _stored(key):
    return _state._state_store._backend()._d[key]  # type: ignore[attr-defined]


def _user(sub):
    db = SessionLocal()
    try:
        return db.query(User).filter_by(oidc_subject=sub).first()
    finally:
        db.close()


class TestAppSignIn:
    def test_happy_path_end_to_end(self, client, idp):
        sub = _new_sub(idp)
        cb, verifier = _callback(client, idp)
        answer = _answer(client, _asked(cb))

        assert answer.status_code == 200, answer.text
        assert answer.headers["cache-control"] == "no-store"
        address = answer.json()["redirect_to"]
        assert address.startswith(f"{APP_URI}?")
        q = _query(address)
        assert set(q) == {"code", "state"}
        assert q["state"] == "app-state-123"
        # The system browser gets no session: the app can't read its cookies.
        for resp in (cb, answer):
            assert _set_cookie(resp, "grimoire_session") is None
            assert _set_cookie(resp, "grimoire_refresh") is None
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
        address, _ = _back_to_app(client, idp, state=None)
        assert set(_query(address)) == {"code"}

    def test_method_defaults_to_s256(self, client, idp):
        _new_sub(idp)
        code, verifier = _code(client, idp, code_challenge_method=None)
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
        entry = _stored(f"app-code:{code}")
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


class TestAskingFirst:
    def test_the_callback_hands_out_no_code(self, client, idp):
        _new_sub(idp)
        cb, _ = _callback(client, idp)
        assert set(_query(cb.headers["location"])) == {"request"}
        assert cb.headers["cache-control"] == "no-store"
        cookie = next(
            v for k, v in cb.headers.multi_items()
            if k.lower() == "set-cookie" and v.startswith(f"{APP_CONFIRM_COOKIE}=")
        ).lower()
        assert "httponly" in cookie and "samesite=strict" in cookie
        assert f"max-age={APP_CONFIRM_TTL}" in cookie

    def test_two_at_once_are_each_answered_for_themselves(self, client, idp):
        _new_sub(idp)
        first, first_verifier = _callback(client, idp, state="first")
        second, _ = _callback(client, idp, state="second")
        answer = _answer(client, _asked(first))
        assert answer.status_code == 200, answer.text
        q = _query(answer.json()["redirect_to"])
        assert q["state"] == "first"
        assert client.post(
            EXCHANGE, json={"code": q["code"], "code_verifier": first_verifier}
        ).status_code == 200
        # The other is still a question of its own.
        no = _answer(client, _asked(second), allow=False)
        assert _query(no.json()["redirect_to"])["state"] == "second"

    def test_the_cookie_goes_with_the_answer(self, client, idp):
        _new_sub(idp)
        request_id = _asked(_callback(client, idp)[0])
        assert client.cookies.get(APP_CONFIRM_COOKIE)
        _answer(client, request_id)
        assert client.cookies.get(APP_CONFIRM_COOKIE) is None

    def test_it_says_who_and_can_be_asked_again(self, client, idp):
        sub = _new_sub(idp)
        request_id = _asked(_callback(client, idp)[0])
        for _ in range(2):  # a reload
            resp = client.get(f"{ASK}/{request_id}")
            assert resp.status_code == 200, resp.text
            assert resp.json() == {"username": sub, "display_name": _user(sub).display_name}
            assert resp.headers["cache-control"] == "no-store"

    def test_no_tells_the_app_and_signs_nobody_in(self, client, idp):
        _new_sub(idp)
        request_id = _asked(_callback(client, idp)[0])
        resp = _answer(client, request_id, allow=False)
        assert resp.status_code == 200
        address = resp.json()["redirect_to"]
        assert address.startswith(f"{APP_URI}?")
        assert _query(address) == {"error": "sign-in was cancelled", "state": "app-state-123"}
        # It can't be turned into a yes afterwards.
        assert _answer(client, request_id).status_code == 404

    def test_it_is_answered_once(self, client, idp):
        _new_sub(idp)
        cb, _ = _callback(client, idp)
        request_id = _asked(cb)
        cookie = _set_cookie(cb, APP_CONFIRM_COOKIE)
        assert _answer(client, request_id).status_code == 200
        client.cookies.clear()
        again = client.post(
            f"{ASK}/{request_id}",
            json={"allow": True},
            headers={"Cookie": f"{APP_CONFIRM_COOKIE}={cookie}"},
        )
        assert again.status_code == 404

    def test_only_the_browser_that_signed_in_can_answer(self, client, idp):
        _new_sub(idp)
        cb, _ = _callback(client, idp)
        request_id = _asked(cb)
        cookie = _set_cookie(cb, APP_CONFIRM_COOKIE)
        client.cookies.clear()
        for headers in ({}, {"Cookie": f"{APP_CONFIRM_COOKIE}=wrong"}):
            assert client.get(f"{ASK}/{request_id}", headers=headers).status_code == 404
            assert client.post(
                f"{ASK}/{request_id}", json={"allow": True}, headers=headers
            ).status_code == 404
        # Nor can another browser use the request up.
        mine = {"Cookie": f"{APP_CONFIRM_COOKIE}={cookie}"}
        assert client.get(f"{ASK}/{request_id}", headers=mine).status_code == 200

    def test_an_unknown_request_is_refused(self, client, idp):
        _new_sub(idp)
        _callback(client, idp)
        assert client.get(f"{ASK}/nope").status_code == 404
        assert _answer(client, "nope").status_code == 404

    def test_it_expires(self, client, idp):
        _new_sub(idp)
        request_id = _asked(_callback(client, idp)[0])
        _stored(f"app-confirm:{request_id}")["_ts"] = time.time() - APP_CONFIRM_TTL - 1
        assert client.get(f"{ASK}/{request_id}").status_code == 404
        assert _answer(client, request_id).status_code == 404

    def test_turned_off_while_asking(self, client, idp, monkeypatch):
        _new_sub(idp)
        request_id = _asked(_callback(client, idp)[0])
        monkeypatch.setattr(config, "OIDC_APP_SIGN_IN", False)
        assert client.get(f"{ASK}/{request_id}").status_code == 404
        assert _answer(client, request_id).status_code == 404

    def test_the_account_is_gone(self, client, idp):
        sub = _new_sub(idp)
        request_id = _asked(_callback(client, idp)[0])
        db = SessionLocal()
        try:
            db.query(User).filter_by(oidc_subject=sub).delete()
            db.commit()
        finally:
            db.close()
        assert client.get(f"{ASK}/{request_id}").status_code == 404
        assert _answer(client, request_id).status_code == 404

    def test_the_account_became_a_guest(self, client, idp):
        sub = _new_sub(idp)
        request_id = _asked(_callback(client, idp)[0])
        db = SessionLocal()
        try:
            db.query(User).filter_by(oidc_subject=sub).one().role = "guest"
            db.commit()
        finally:
            db.close()
        assert _answer(client, request_id).status_code == 404

    def test_a_request_is_not_a_code(self, client, idp):
        _new_sub(idp)
        cb, verifier = _callback(client, idp)
        resp = client.post(EXCHANGE, json={"code": _asked(cb), "code_verifier": verifier})
        assert resp.status_code == 400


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
        cb, _ = _callback(client, idp)
        assert _query(cb.headers["location"])["error"] == "token exchange failed"
        assert cb.headers["location"].startswith(f"{APP_URI}?")

    def test_unknown_state_keeps_the_web_error(self, client, idp):
        _start(client)
        cb = client.get(CALLBACK, params={"state": "bogus", "code": "c"}, follow_redirects=False)
        assert cb.headers["location"].startswith("/login?oidc_error=")

    def test_only_a_sign_ins_own_state_is_taken(self, client, idp):
        """What an app's sign-in leaves waiting is kept beside it, under another key."""
        _new_sub(idp)
        cb, _ = _callback(client, idp)
        request_id = _asked(cb)
        state = f"app-confirm:{request_id}"
        waiting = _stored(state)
        client.cookies.set("grimoire_oidc_flow", waiting["browser"])
        try:
            again = client.get(
                CALLBACK, params={"state": state, "code": "c"}, follow_redirects=False
            )
        finally:
            client.cookies.delete("grimoire_oidc_flow")
        assert again.headers["location"].startswith("/login?oidc_error=")
        # Still there to be answered.
        assert _stored(state) == waiting

    def test_other_browser_is_told_on_the_login_page(self, client, idp):
        """It never asked to be sent to the address the app gave."""
        start = _start(client)
        grant = idp.authorize(start.headers["location"])
        client.cookies.clear()
        cb = client.get(CALLBACK, params=grant, follow_redirects=False)
        assert cb.headers["location"].startswith("/login?")
        error = _query(cb.headers["location"])["oidc_error"]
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
        address, verifier = _back_to_app(client, idp, redirect_uri=uri)
        assert address.startswith(f"{uri}?")
        code = _query(address)["code"]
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

    def test_looking_leaves_it_in_place(self):
        from backend.tests.test_oidc_state import FakeValkey

        for store in (_state.MemoryStateStore(), _state.ValkeyStateStore(FakeValkey())):
            store.put("k", {"a": 1})
            assert store.get("k")["a"] == 1
            assert store.pop("k")["a"] == 1
            assert store.get("k") is None

    def test_two_pops_at_once_on_an_older_valkey(self):
        from backend.tests.test_oidc_state import FakeValkey

        class Raced(FakeValkey):
            def get(self, key):
                raw = super().get(key)
                self.data.pop(key, None)  # the other pop's DELETE lands first
                return raw

        store = _state.ValkeyStateStore(Raced(supports_getdel=False))
        store.put("k", {"a": 1})
        assert store.pop("k") is None

    def test_valkey_store_passes_the_ttl(self):
        from backend.tests.test_oidc_state import FakeValkey

        fake = FakeValkey()
        store = _state.ValkeyStateStore(fake)
        store.put("k", {"a": 1}, ttl=60)
        assert fake.ttls["oidc:state:k"] == 60
