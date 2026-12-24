"""OIDC sign-in for the desktop and mobile apps.

An app opens the normal ``/api/auth/openid/login`` in the device's browser with
an address of its own to come back to and a PKCE challenge. The round trip to
the provider is unchanged (it still comes back to this server's callback), but
instead of setting session cookies the callback asks the person whether to sign
the app in (``app_confirm.py``) and, on a yes, sends the browser to the app with
a one-time code. The app trades the code and its PKCE verifier at ``/app-token``
for an ordinary session, so a code another program on the device catches is
useless without the verifier.
"""
import base64
import hashlib
import hmac
import re
import secrets
from typing import Any, Optional
from urllib.parse import urlencode

from fastapi import Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from ...config import get_db
from ...models import User
from ...security import AUTH_RATE_LIMIT, limiter
from ...services.app_settings import get_raw, oidc_app_sign_in_enabled
from .._login import issue_login
from ._helpers import _state_store
from ._schemas import AppTokenRequest


# A code only has to survive the hop from the browser back into the app.
APP_CODE_TTL = 60  # seconds
# Server states are bare token_urlsafe values, so this prefix keeps the two
# kinds of entry in the shared store apart.
_APP_CODE_KEY = "app-code:"
# The app's own state is echoed back verbatim; it only needs to be a nonce.
APP_STATE_MAX = 256
# An S256 challenge is base64url without padding: 43 characters for SHA-256.
_CHALLENGE_RE = re.compile(r"[A-Za-z0-9_-]{43}")
# Where the mobile app comes back to.
APP_SCHEME_URI = "grimoire://oauth"
# Where the desktop app does: it listens on its own computer, at whichever port
# was free (RFC 8252 §7.3). The address, never "localhost", which a hosts file
# or a resolver could point elsewhere.
_LOOPBACK_RE = re.compile(r"http://127\.0\.0\.1:([0-9]{4,5})/oauth")


def is_app_redirect(uri: str) -> bool:
    """Whether ``uri`` is one of the two kinds of address an app comes back to."""
    if uri == APP_SCHEME_URI:
        return True
    loopback = _LOOPBACK_RE.fullmatch(uri)
    return loopback is not None and 1024 <= int(loopback.group(1)) <= 65535


def app_flow_payload(
    raw: dict,
    redirect_uri: Optional[str],
    code_challenge: Optional[str],
    code_challenge_method: Optional[str],
    app_state: Optional[str],
) -> dict[str, Any]:
    """What an app's sign-in adds to the saved flow, or ``{}`` for the web flow.

    Raises a 400 for an address no app comes back to, or a missing or unusable
    PKCE challenge.
    """
    if redirect_uri is None:
        return {}
    if not oidc_app_sign_in_enabled(raw):
        raise HTTPException(400, "Signing apps in through the browser is turned off")
    if not is_app_redirect(redirect_uri):
        raise HTTPException(400, "redirect_uri is not an address of a Grimoire app")
    if not code_challenge:
        raise HTTPException(400, "code_challenge is required with redirect_uri")
    if (code_challenge_method or "S256") != "S256":
        raise HTTPException(400, "code_challenge_method must be S256")
    if not _CHALLENGE_RE.fullmatch(code_challenge):
        raise HTTPException(400, "code_challenge is not a valid S256 challenge")
    if app_state is not None and len(app_state) > APP_STATE_MAX:
        raise HTTPException(400, f"state must be at most {APP_STATE_MAX} characters")
    return {
        "app_redirect_uri": redirect_uri,
        "app_code_challenge": code_challenge,
        "app_state": app_state or "",
    }


def app_redirect_uri(saved: Optional[dict]) -> Optional[str]:
    """The address a saved flow returns to, if an app started it."""
    uri = (saved or {}).get("app_redirect_uri")
    return uri if isinstance(uri, str) and is_app_redirect(uri) else None


def app_address(uri: str, saved: dict, **params: str) -> str:
    """The app's address with ``params`` and the app's state."""
    query = dict(params)
    app_state = saved.get("app_state")
    if isinstance(app_state, str) and app_state:
        query["state"] = app_state
    return f"{uri}?{urlencode(query)}"


def refuse_app(uri: str, saved: dict, error: str) -> RedirectResponse:
    """Send the browser back to the app with the reason nobody was signed in."""
    return RedirectResponse(
        app_address(uri, saved, error=error),
        status_code=302,
        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
    )


def signable_user(db: Session, user_id: Any) -> Optional[User]:
    """The account an app may be signed in to, or None if there isn't one now."""
    user = db.query(User).filter_by(id=user_id).first()
    return None if user is None or user.role == "guest" or user.is_guest else user


def issue_app_code(user_id: str, saved: dict) -> str:
    """Mint the single-use code the app exchanges for a session."""
    code = secrets.token_urlsafe(32)
    _state_store.put(
        f"{_APP_CODE_KEY}{code}",
        {"user_id": user_id, "code_challenge": saved["app_code_challenge"]},
        ttl=APP_CODE_TTL,
    )
    return code


def _s256(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


@limiter.limit(AUTH_RATE_LIMIT)
def oidc_app_token(
    request: Request,
    data: AppTokenRequest,
    response: Response,
    db: Session = Depends(get_db),
):
    # Spent on the first try whatever happens next, so a wrong verifier can't
    # be retried against the same code.
    saved = _state_store.pop(f"{_APP_CODE_KEY}{data.code}") if data.code else None
    if not saved:
        raise HTTPException(400, "This sign-in has expired - please try again")
    challenge = saved.get("code_challenge")
    if not isinstance(challenge, str) or not hmac.compare_digest(
        _s256(data.code_verifier).encode("ascii"), challenge.encode("utf-8")
    ):
        raise HTTPException(400, "This sign-in was started by another app")
    # Re-checked here: the admin may have turned sign-in off, or removed the
    # account, since the callback.
    if not oidc_app_sign_in_enabled(get_raw(db)):
        raise HTTPException(400, "Signing apps in through the browser is turned off")
    user = signable_user(db, saved.get("user_id"))
    if user is None:
        raise HTTPException(400, "This account can no longer sign in")
    return issue_login(db, user, response, request, origin="oidc")
