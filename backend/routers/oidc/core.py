"""OpenID Connect (OIDC) endpoint handlers.

Implements the authorization-code + PKCE flow against any standards-compliant
IdP (Keycloak, Authentik, Authelia, Auth0, Okta, etc.).

The IdP is configured at runtime via Settings → Authentication. Each individual
field can be locked by an environment variable; see backend/config/env.py.
"""
import hmac
import re
import secrets
from typing import Optional
from urllib.parse import urlencode

import httpx
from fastapi import Depends, HTTPException, Query, Request, Response
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from ...auth import (
    CurrentUser,
    cookie_secure,
    create_token,
    require_admin,
    set_auth_cookie,
    set_refresh_cookie,
)
from ... import api_keys
from ...security import limiter
from ...sessions import create_session
from ...services.user_activity import note_sign_in
from ...config import get_db, release_connection
from .._client import client_ip, client_user_agent
from ...services.app_settings import (
    get_raw,
    oidc_app_sign_in_enabled,
    oidc_effective,
    oidc_effective_client_secret,
    oidc_is_configured,
    oidc_redirect_uri,
)
from ._helpers import (
    OIDCProviderError,
    PROVIDER_ERRORS,
    _OIDCError,
    _discover_issuer,
    _fetch_userinfo,
    _pkce_pair,
    _provider_json,
    _resolve_user,
    _safe_return_to,
    _state_store,
    _try_endpoint,
    _validate_id_token,
    current_issuer,
    forget_links_from_other_issuers,
    keep_links_for_issuer,
    logger,
)
from ._schemas import DiscoverRequest
from ._state import _STATE_TTL
from .app_confirm import ask_in_browser
from .app_sign_in import app_flow_payload, app_redirect_uri, refuse_app


# Starting a sign-in stores state server-side before anything is checked, so
# it is rate limited per address. Generous: auto-launch and a retry or two are
# a handful of calls.
OIDC_LOGIN_RATE_LIMIT = "30/minute"

# Ties a sign-in to the browser that started it. The state in the callback URL
# alone would let anyone who started a sign-in hand the unused callback link to
# someone else, signing them in to the starter's account. Lax so the IdP's
# top-level redirect back carries it; scoped to the OIDC routes, and as
# short-lived as the state itself.
OIDC_FLOW_COOKIE = "grimoire_oidc_flow"
OIDC_FLOW_COOKIE_PATH = "/api/auth/openid"


def _set_flow_cookie(response: Response, value: str, request: Request) -> None:
    response.set_cookie(
        OIDC_FLOW_COOKIE,
        value,
        max_age=_STATE_TTL,
        httponly=True,
        secure=cookie_secure(request),
        samesite="lax",
        path=OIDC_FLOW_COOKIE_PATH,
    )


def _clear_flow_cookie(response: Response, request: Optional[Request]) -> None:
    response.delete_cookie(
        OIDC_FLOW_COOKIE,
        httponly=True,
        secure=cookie_secure(request),
        samesite="lax",
        path=OIDC_FLOW_COOKIE_PATH,
    )


def _same_browser(request: Request, saved: dict) -> bool:
    """Whether this callback comes from the browser that started the sign-in."""
    expected = saved.get("browser")
    presented = request.cookies.get(OIDC_FLOW_COOKIE)
    if not isinstance(expected, str) or not expected or not presented:
        return False
    return hmac.compare_digest(expected.encode(), presented.encode())


def _issuer_now(db: Session) -> str:
    """The configured provider's issuer, for the link actions; 502 if unknown."""
    eff = oidc_effective(get_raw(db))
    # Looking it up may wait on the provider; don't hold a connection meanwhile.
    release_connection(db)
    issuer = current_issuer(eff)
    if not issuer:
        raise HTTPException(
            502,
            "Could not find the provider's issuer. Set the Token Issuer, or check "
            "that the Issuer URL answers with a discovery document.",
        )
    return issuer


def keep_links(
    current_user: CurrentUser = Depends(require_admin), db: Session = Depends(get_db)
):
    """Treat every account's OIDC link as made through the provider configured now.

    For a provider whose issuer changed while it stayed the same provider (a
    new address, say): its linked accounts sign in on their subjects again.
    """
    api_keys.assert_session(current_user, "Sign-in settings need a signed-in session")
    issuer = _issuer_now(db)
    links = keep_links_for_issuer(db, issuer)
    logger.info(
        "OIDC: %s kept %d sign-in links for issuer %r", current_user.username, links, issuer
    )
    return {"links": links}


def forget_links(
    current_user: CurrentUser = Depends(require_admin), db: Session = Depends(get_db)
):
    """Clear the OIDC links made through any provider but the one configured now.

    For a switch to a different provider: those accounts can be matched by
    email or username, or registered, afresh.
    """
    api_keys.assert_session(current_user, "Sign-in settings need a signed-in session")
    issuer = _issuer_now(db)
    links = forget_links_from_other_issuers(db, issuer)
    logger.info(
        "OIDC: %s forgot %d sign-in links not made through issuer %r",
        current_user.username, links, issuer,
    )
    return {"links": links}


def discover(data: DiscoverRequest, _: CurrentUser = Depends(require_admin)):
    issuer = (data.issuer_url or "").strip().rstrip("/")
    if not issuer:
        raise HTTPException(400, "Issuer URL is required")
    if not (issuer.startswith("https://") or issuer.startswith("http://")):
        raise HTTPException(400, "Issuer URL must start with http:// or https://")

    if issuer.endswith("/.well-known/openid-configuration"):
        url = issuer
    else:
        url = f"{issuer}/.well-known/openid-configuration"
    try:
        resp = httpx.get(url, timeout=10.0, follow_redirects=True)
        resp.raise_for_status()
        doc = _provider_json(resp, "discovery")
    except (httpx.InvalidURL, UnicodeError) as e:
        raise HTTPException(400, "That issuer URL is not a valid URL.") from e
    except httpx.HTTPError as e:
        logger.warning("OIDC discovery fetch from %s failed: %s", url, e)
        raise HTTPException(
            502,
            "Could not fetch the discovery document from that issuer URL. "
            "The server log has the details.",
        ) from e
    except OIDCProviderError as e:
        logger.warning("OIDC discovery document from %s is not usable: %s", url, e)
        raise HTTPException(
            502, "That issuer URL did not return a valid discovery document."
        ) from e

    return {
        "issuer": doc.get("issuer", ""),
        "authorization_endpoint": doc.get("authorization_endpoint", ""),
        "token_endpoint": doc.get("token_endpoint", ""),
        "userinfo_endpoint": doc.get("userinfo_endpoint", ""),
        "jwks_uri": doc.get("jwks_uri", ""),
        "end_session_endpoint": doc.get("end_session_endpoint", ""),
        "id_token_signing_alg_values_supported": doc.get(
            "id_token_signing_alg_values_supported", []
        ),
    }


@limiter.limit(OIDC_LOGIN_RATE_LIMIT)
def oidc_login(
    request: Request,
    return_to: Optional[str] = Query(None),
    # An app's sign-in (see app_sign_in.py). Absent for the web flow.
    redirect_uri: Optional[str] = Query(None),
    code_challenge: Optional[str] = Query(None),
    code_challenge_method: Optional[str] = Query(None),
    app_state: Optional[str] = Query(None, alias="state"),
    db: Session = Depends(get_db),
):
    raw = get_raw(db)

    if not oidc_is_configured(raw):
        raise HTTPException(503, "OIDC is not configured")
    app_flow = app_flow_payload(
        raw, redirect_uri, code_challenge, code_challenge_method, app_state
    )

    eff = oidc_effective(raw)
    auth_url = eff["oidc_authorization_endpoint"] or _try_endpoint(
        eff["oidc_issuer_url"], "authorization_endpoint"
    )
    if not auth_url:
        # Unset, and discovery didn't supply one: the provider unreachable, or
        # answering with something that isn't a discovery document. This is a
        # page the browser navigates to, so send it back to the login page with
        # the reason, as the callback does, rather than a bare error response.
        # The login page doesn't auto-launch again while it shows an error.
        logger.warning("OIDC sign-in not started: no authorization endpoint configured or discovered")
        return _redirect_with_error("authorization endpoint not configured", app_flow)

    state = secrets.token_urlsafe(24)
    nonce = secrets.token_urlsafe(24)
    browser = secrets.token_urlsafe(32)
    verifier, challenge = _pkce_pair()
    _state_store.put(
        state,
        {
            "nonce": nonce,
            "code_verifier": verifier,
            "return_to": _safe_return_to(return_to),
            "browser": browser,
            **app_flow,
        },
    )

    scopes = ["openid", "email", "profile"]
    if eff["oidc_groups_claim"]:
        # Request both the generic "groups" scope and the configured claim name
        # as a scope — IdPs like Authentik map claims to scopes by name.
        scopes.append("groups")
        if eff["oidc_groups_claim"] not in scopes:
            scopes.append(eff["oidc_groups_claim"])
    if eff["oidc_permissions_claim"] and eff["oidc_permissions_claim"] not in scopes:
        scopes.append(eff["oidc_permissions_claim"])

    params = {
        "response_type": "code",
        "client_id": eff["oidc_client_id"],
        "redirect_uri": oidc_redirect_uri(),
        "scope": " ".join(scopes),
        "state": state,
        "nonce": nonce,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    resp = RedirectResponse(f"{auth_url}?{urlencode(params)}", status_code=302)
    _set_flow_cookie(resp, browser, request)
    return resp


# What the login page shows for each standard OAuth 2.0 / OIDC error code the
# IdP can send back (RFC 6749 §4.1.2.1, OIDC Core §3.1.2.6). The IdP's own
# error_description is logged, never shown: anyone can hand a user a callback
# link, so nothing from the query string reaches the page as text.
_IDP_ERRORS = {
    "access_denied": "sign-in was cancelled or refused at the identity provider",
    "login_required": "the identity provider needs you to sign in again",
    "interaction_required": "the identity provider needs you to sign in again",
    "consent_required": "the identity provider needs your consent first",
    "account_selection_required": "choose an account at the identity provider",
    "temporarily_unavailable": "the identity provider is temporarily unavailable",
    "server_error": "the identity provider reported an error",
}
_IDP_ERROR_FALLBACK = "the identity provider refused the sign-in"


def _redirect_with_error(msg: str, saved: Optional[dict] = None) -> RedirectResponse:
    # An app's sign-in reports failure to the app, not the web login page.
    app_uri = app_redirect_uri(saved)
    if app_uri and saved:
        return refuse_app(app_uri, saved, msg)
    return RedirectResponse(f"/login?{urlencode({'oidc_error': msg})}", status_code=302)


def merge_userinfo(claims: dict, userinfo: Optional[dict], eff: dict) -> dict:
    """The ID token's claims with what the userinfo response adds.

    Userinfo is discarded when its ``sub`` is not the ID token's (OIDC Core
    §5.3.2): it would describe someone else. Otherwise the ID token wins for
    everything except group, role and permission claims, which some IdPs only
    put in userinfo. ``email`` and ``email_verified`` always come together from
    one response - the ID token when it carries an email, else userinfo - so an
    address is never paired with another response's verified flag. Email
    matching and syncing rely on that pairing.
    """
    merged: dict = dict(claims)
    if not userinfo:
        return merged
    if userinfo.get("sub") != claims.get("sub"):
        logger.warning("OIDC userinfo ignored: its sub does not match the ID token's")
        return merged
    prefer = {"groups", "roles", eff["oidc_groups_claim"], eff["oidc_permissions_claim"]}
    for k, v in userinfo.items():
        if k in ("email", "email_verified"):
            continue
        if k in prefer:
            merged[k] = v
        else:
            merged.setdefault(k, v)
    if not claims.get("email"):
        merged.pop("email_verified", None)
        for k in ("email", "email_verified"):
            if k in userinfo:
                merged[k] = userinfo[k]
    return merged


def oidc_callback(
    request: Request,
    code: Optional[str] = Query(None),
    state: Optional[str] = Query(None),
    error: Optional[str] = Query(None),
    error_description: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    resp = _finish_sign_in(request, code, state, error, error_description, db)
    # The flow cookie is spent whichever way the sign-in went.
    _clear_flow_cookie(resp, request)
    return resp


# A sign-in's own state, as ``oidc_login`` makes it. The store holds other things
# too, under keys with a prefix and a colon (``app_confirm``, ``app_sign_in``).
_LOGIN_STATE = re.compile(r"[A-Za-z0-9_-]+")


def _finish_sign_in(
    request: Request,
    code: Optional[str],
    state: Optional[str],
    error: Optional[str],
    error_description: Optional[str],
    db: Session,
) -> RedirectResponse:
    # The state is checked (and spent) before anything else, the IdP's error
    # included, so a callback link this server did not start a sign-in for is
    # refused the same way whatever else it carries.
    saved = _state_store.pop(state) if state and _LOGIN_STATE.fullmatch(state) else None
    if not saved:
        return _redirect_with_error(
            "invalid or expired login state" if state else "missing code or state"
        )
    if not _same_browser(request, saved):
        # A callback link opened in a browser other than the one that went to
        # the provider. Its state is spent, so the link is now dead. Said on the
        # login page, not at the address an app gave: this browser never asked
        # to be sent there.
        logger.warning("OIDC callback refused: it did not come from the browser that started it")
        if app_redirect_uri(saved):
            # The usual cause is an app connected at another address of this
            # server, whose cookie this one never gets.
            base = oidc_redirect_uri().removesuffix("/api/auth/openid/callback")
            return _redirect_with_error(f"to sign in this way, connect the app to {base}")
        return _redirect_with_error("sign-in was started in another browser - please try again")
    if error:
        # IdP refused before we even got a code (user denied, mis-config, etc.)
        logger.info("OIDC provider returned %s: %s", error, error_description or "")
        return _redirect_with_error(_IDP_ERRORS.get(error, _IDP_ERROR_FALLBACK), saved)
    if not code:
        return _redirect_with_error("missing code or state", saved)

    raw = get_raw(db)
    eff = oidc_effective(raw)
    secret = oidc_effective_client_secret(raw)

    if not oidc_is_configured(raw):
        return _redirect_with_error("OIDC is not configured", saved)
    # The calls to the provider below can take seconds each; don't hold a
    # pooled connection through them (issue #701).
    release_connection(db)

    token_url = eff["oidc_token_endpoint"] or _try_endpoint(
        eff["oidc_issuer_url"], "token_endpoint"
    )
    if not token_url:
        return _redirect_with_error("token endpoint not configured", saved)

    # Token exchange
    try:
        token_resp = httpx.post(
            token_url,
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": oidc_redirect_uri(),
                "client_id": eff["oidc_client_id"],
                "client_secret": secret,
                "code_verifier": saved["code_verifier"],
            },
            timeout=15.0,
        )
        token_resp.raise_for_status()
        tokens = _provider_json(token_resp, "token")
    except PROVIDER_ERRORS as e:
        logger.warning("OIDC token exchange failed: %s", e)
        return _redirect_with_error("token exchange failed", saved)

    id_token = tokens.get("id_token")
    access_token = tokens.get("access_token")
    # A JWT is a string; anything else in its place can't be one.
    if not id_token or not isinstance(id_token, str):
        return _redirect_with_error("no id_token returned", saved)
    if not isinstance(access_token, str):
        access_token = None

    # Validate ID token — use the explicit token_issuer when set, otherwise
    # fetch the canonical issuer from the discovery doc so the iss claim
    # matches exactly regardless of what the admin typed as the issuer URL.
    token_issuer = eff["oidc_token_issuer"] or _discover_issuer(eff["oidc_issuer_url"])
    try:
        claims = _validate_id_token(
            id_token,
            issuer=token_issuer,
            client_id=eff["oidc_client_id"],
            jwks_uri=eff["oidc_jwks_uri"]
            or _try_endpoint(eff["oidc_issuer_url"], "jwks_uri"),
            expected_nonce=saved["nonce"],
            allowed_alg=eff["oidc_signing_alg"],
        )
    except _OIDCError as e:
        # The reason stays in the log: it can name the identity provider's
        # hosts or carry network errors, and this redirect is shown to anyone.
        logger.warning("OIDC id_token validation failed: %s", e)
        return _redirect_with_error(e.public or "the sign-in could not be verified", saved)

    # Resolve / fetch userinfo (some IdPs put groups only in /userinfo)
    userinfo = _fetch_userinfo(
        eff["oidc_userinfo_endpoint"]
        or _try_endpoint(eff["oidc_issuer_url"], "userinfo_endpoint"),
        access_token,
    )
    merged = merge_userinfo(claims, userinfo, eff)

    # Resolve user
    try:
        user = _resolve_user(db, merged, eff)
    except _OIDCError as e:
        logger.info("OIDC login rejected: %s", e)
        return _redirect_with_error(str(e), saved)

    # An app gets a one-time code for /app-token rather than cookies in the
    # browser, which it can't read - and only once the person says so.
    if app_redirect_uri(saved):
        if not oidc_app_sign_in_enabled(raw):
            return _redirect_with_error("signing apps in through the browser is turned off", saved)
        return ask_in_browser(request, user.id, saved)

    # OIDC logins get a real session like every other login path, so they are
    # equally revocable (issue #157).
    session, refresh_token = create_session(
        db,
        user.id,
        origin="oidc",
        user_agent=client_user_agent(request),
        # Read like a password sign-in's, so Active Sessions shows where it
        # came from (X-Forwarded-For only from a trusted proxy).
        ip_address=client_ip(request),
    )
    note_sign_in(user.username, "oidc")
    token = create_token(user.id, user.username, user.role, session_id=session.id)
    # No token rides on the redirect: a token in the URL lands in browser
    # history, and the login page used to accept one from any link. The SPA
    # resumes the session from the HttpOnly refresh cookie set here, exactly as
    # it does for a returning user; the session cookie lets <img>/download GETs
    # authenticate meanwhile. return_to is re-validated in case anything odd
    # ended up in the state store.
    return_to = _safe_return_to(saved.get("return_to"))
    resp = RedirectResponse(return_to, status_code=302)
    set_auth_cookie(resp, token, request)
    set_refresh_cookie(resp, refresh_token, request)
    return resp
