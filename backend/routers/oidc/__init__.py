"""OIDC package — registers admin discovery and public login/callback routes."""
import httpx  # re-exported so tests can patch ``backend.routers.oidc.httpx.get``

from fastapi import APIRouter, Response

from ._helpers import (
    _OIDCError,
    _permissions_from_claim,
    _resolve_user,
    _role_from_groups,
)
from .._login import LoginResponse
from ._schemas import (
    AppSignInAnswerOut,
    AppSignInRequestOut,
    DiscoverResponse,
    LinksResponse,
)
from .app_confirm import answer_app_sign_in, app_sign_in_request
from .app_sign_in import oidc_app_token
from .button_icon import serve_oidc_button_icon
from .core import discover, forget_links, keep_links, oidc_callback, oidc_login

router = APIRouter(prefix="/auth/openid", tags=["auth"])
router.add_api_route(
    "/discover",
    discover,
    methods=["POST"],
    summary="Fetch OIDC discovery document",
    response_model=DiscoverResponse,
    description=(
        "Admin-only. Fetches `.well-known/openid-configuration` from the issuer "
        "URL and returns the relevant endpoint URLs so the admin UI can "
        "autofill the form. The server makes the request so the browser does "
        "not hit a CORS wall."
    ),
)
router.add_api_route(
    "/keep-links",
    keep_links,
    methods=["POST"],
    summary="Keep sign-in links for the current provider",
    response_model=LinksResponse,
    description=(
        "Admin-only, from a signed-in session. Records the configured provider's "
        "issuer (the Token Issuer, else the discovery document's) on every account "
        "linked to an OIDC provider, so they sign in on their subjects again. For a "
        "provider whose issuer changed (a new address) while it stayed the same "
        "provider. Returns how many accounts are linked; 502 when the issuer can't "
        "be found."
    ),
)
router.add_api_route(
    "/forget-links",
    forget_links,
    methods=["POST"],
    summary="Forget sign-in links from other providers",
    response_model=LinksResponse,
    description=(
        "Admin-only, from a signed-in session. Clears the OIDC link of every "
        "account linked through an issuer other than the configured provider's, so "
        "they can be matched or registered afresh. For a switch to a different "
        "provider. Returns how many links were cleared; 502 when the issuer can't "
        "be found."
    ),
)

public_router = APIRouter(prefix="/api/auth/openid", tags=["auth"])
public_router.add_api_route(
    "/login",
    oidc_login,
    methods=["GET"],
    summary="Start an OIDC login",
    description=(
        "Redirects the user-agent to the IdP authorization endpoint. A Grimoire app "
        "adds `redirect_uri` (`grimoire://oauth`, or `http://127.0.0.1:<port>/oauth` "
        "for one listening on its own computer), `code_challenge`, "
        "`code_challenge_method=S256` and its own `state`; the callback then asks "
        "whether to sign the app in, and on a yes the browser goes there with a "
        "one-time `code` for `/app-token` instead of cookies being set."
    ),
)
public_router.add_api_route(
    "/callback",
    oidc_callback,
    methods=["GET"],
    summary="OIDC callback",
    description=(
        "Receives the authorization code from the IdP, exchanges it for "
        "tokens, validates the ID token, resolves or creates the local user, "
        "and redirects to the frontend with the session cookies set - or, for an "
        "app's sign-in, to the page that asks whether to sign the app in, or to the "
        "app with an `error`."
    ),
)
public_router.add_api_route(
    "/app-sign-in/{request_id}",
    app_sign_in_request,
    methods=["GET"],
    summary="Who an app is about to be signed in as",
    response_model=AppSignInRequestOut,
    description=(
        "Public, for the page at `/oauth/app` the callback sends an app's sign-in "
        "to. Answers only in the browser that signed in, by a cookie the callback "
        "set, and for 5 minutes; 404 otherwise, once answered, or while signing "
        "apps in is turned off."
    ),
)
public_router.add_api_route(
    "/app-sign-in/{request_id}",
    answer_app_sign_in,
    methods=["POST"],
    summary="Allow or refuse an app's sign-in",
    response_model=AppSignInAnswerOut,
    description=(
        "Public, under the same conditions as the GET. Spends the request and "
        "returns the app's address to send the browser to: with a one-time `code` "
        "when `allow` is true, with an `error` when it is false."
    ),
)
public_router.add_api_route(
    "/app-token",
    oidc_app_token,
    methods=["POST"],
    summary="Finish an app's OIDC sign-in",
    response_model=LoginResponse,
    description=(
        "Public. Trades the one-time `code` an app was sent back with, and the PKCE "
        "`code_verifier` behind the challenge it gave `/login`, for a session. The "
        "code works once, within 60 seconds. Answers and sets cookies like "
        "`/api/auth/login`; 400 for an unknown, expired or used code, a verifier "
        "that does not match, or while signing apps in is turned off."
    ),
)
public_router.add_api_route(
    "/button-icon",
    serve_oidc_button_icon,
    methods=["GET"],
    summary="OIDC login-button icon",
    response_class=Response,
    description=(
        "Public (the login page is pre-auth). Serves the admin-configured icon for "
        "the OIDC sign-in button as a server-normalized PNG. 404 when no icon is "
        "set. Use the URL from "
        "`/api/auth/config` → `oidc_button_icon_url`; its `v` parameter makes the "
        "response cacheable forever."
    ),
)


__all__ = [
    "router",
    "public_router",
    # Re-exported so tests can patch ``backend.routers.oidc.httpx.get``
    "httpx",
    # Re-exported for tests
    "_OIDCError",
    "_permissions_from_claim",
    "_resolve_user",
    "_role_from_groups",
]
