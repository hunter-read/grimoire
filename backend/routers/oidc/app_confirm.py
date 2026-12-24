"""The "Sign this app in as you?" page's endpoints.

Any program on a device can start an app's sign-in, and a provider that already
knows the browser answers without asking anything. So the callback doesn't hand
the app its code: it leaves the browser at a page of ours, and the code is made
only once someone there says yes.

The page is served to a browser with no session, so a request answers only with
both halves: the id in the page's address and a cookie only that browser has.
"""
import hmac
import secrets
from typing import Any, Optional
from urllib.parse import urlencode

from fastapi import Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from ...auth import cookie_secure
from ...config import get_db
from ...models import User
from ...services.app_settings import get_raw, oidc_app_sign_in_enabled
from ._helpers import _state_store
from ._schemas import AppSignInAnswer
from .app_sign_in import app_address, app_redirect_uri, issue_app_code, signable_user


# How long the page waits for an answer.
APP_CONFIRM_TTL = 300  # seconds
APP_CONFIRM_COOKIE = "grimoire_app_sign_in"
# The page itself, in the web app (frontend/src/views/AppSignInView.tsx).
APP_CONFIRM_PAGE = "/oauth/app"
_CONFIRM_KEY = "app-confirm:"
_GONE = "This sign-in request has expired or was already answered"


def _cookie_path(request_id: str) -> str:
    """Each request's cookie is its own, so a second sign-in started meanwhile
    can't take the place of the first and be answered for it."""
    return f"/api/auth/openid/app-sign-in/{request_id}"


def ask_in_browser(request: Request, user_id: str, saved: dict) -> RedirectResponse:
    """Send the browser to the page that asks whether to sign the app in."""
    request_id = secrets.token_urlsafe(32)
    browser = secrets.token_urlsafe(32)
    _state_store.put(
        f"{_CONFIRM_KEY}{request_id}",
        {
            "user_id": user_id,
            "browser": browser,
            "app_redirect_uri": saved["app_redirect_uri"],
            "app_code_challenge": saved["app_code_challenge"],
            "app_state": saved.get("app_state") or "",
        },
        ttl=APP_CONFIRM_TTL,
    )
    resp = RedirectResponse(
        f"{APP_CONFIRM_PAGE}?{urlencode({'request': request_id})}",
        status_code=302,
        headers={"Cache-Control": "no-store"},
    )
    resp.set_cookie(
        APP_CONFIRM_COOKIE,
        browser,
        max_age=APP_CONFIRM_TTL,
        httponly=True,
        secure=cookie_secure(request),
        # Only our own page ever sends it.
        samesite="strict",
        path=_cookie_path(request_id),
    )
    return resp


def _asked(request: Request, saved: Optional[dict], db: Session) -> tuple[dict[str, Any], User]:
    """The request this browser was asked about, and who it signs in.

    One 404 for every way it can be unanswerable, so the page can't be used to
    find out which.
    """
    presented = request.cookies.get(APP_CONFIRM_COOKIE)
    expected = (saved or {}).get("browser")
    if (
        not saved
        or not presented
        or not isinstance(expected, str)
        or not hmac.compare_digest(expected.encode(), presented.encode())
        or not oidc_app_sign_in_enabled(get_raw(db))
    ):
        raise HTTPException(404, _GONE)
    user = signable_user(db, saved.get("user_id"))
    if user is None:
        raise HTTPException(404, _GONE)
    return saved, user


def app_sign_in_request(
    request: Request, request_id: str, response: Response, db: Session = Depends(get_db)
):
    saved = _state_store.get(f"{_CONFIRM_KEY}{request_id}")
    _, user = _asked(request, saved, db)
    response.headers["Cache-Control"] = "no-store"
    return {"username": user.username, "display_name": user.display_name}


def answer_app_sign_in(
    request: Request,
    request_id: str,
    data: AppSignInAnswer,
    response: Response,
    db: Session = Depends(get_db),
):
    key = f"{_CONFIRM_KEY}{request_id}"
    # Looked at before it is spent, so another browser can't use it up.
    _asked(request, _state_store.get(key), db)
    # Of two answers at once, only one gets it.
    saved, user = _asked(request, _state_store.pop(key), db)
    uri = app_redirect_uri(saved)
    if uri is None:
        raise HTTPException(404, _GONE)
    # The address holds the code: nothing may keep it.
    response.headers["Cache-Control"] = "no-store"
    response.delete_cookie(
        APP_CONFIRM_COOKIE,
        httponly=True,
        secure=cookie_secure(request),
        samesite="strict",
        path=_cookie_path(request_id),
    )
    if not data.allow:
        return {"redirect_to": app_address(uri, saved, error="sign-in was cancelled")}
    return {"redirect_to": app_address(uri, saved, code=issue_app_code(user.id, saved))}
