"""Authentication endpoint handlers."""
from typing import Optional

from fastapi import Cookie, Depends, HTTPException, Request, Response
from sqlalchemy import text
from sqlalchemy.orm import Session

from ... import login_devices, passwords
from ...api_keys import LEVEL_READ, has_level, user_keys_allowed
from ...services import share_links as share_policy
from ...services import sidebar_stats
from ...services.guest_access import guest_still_invited
from ...auth import (
    AUTH_COOKIE_NAME,
    GUEST_SCOPE_WARGAME,
    guest_scope_of,
    CurrentUser,
    clear_auth_cookie,
    clear_refresh_cookie,
    create_token,
    get_current_user,
    hash_password,
    set_auth_cookie,
    set_refresh_cookie,
    verify_password,
)
from ...config import begin_write, get_db
from ...log_context import set_log_user
from ...models import AuthSession, LeagueMember, User
from ...usernames import find_by_username, fold_username
from ...security import (
    AUTH_RATE_LIMIT,
    LOGIN_ACCOUNT_SCOPE,
    LOGIN_DEVICE_SCOPE,
    account_attempts_blocked,
    limiter,
    record_account_failure,
)
from ...sessions import (
    REFRESH_COOKIE_NAME,
    get_active_session,
    list_user_sessions,
    revoke_session,
    revoke_session_by_token,
    revoke_user_sessions,
    rotate_session,
)
from ...services.app_settings import (
    get_raw,
    guest_access_effective,
    oidc_app_sign_in_enabled,
    oidc_button_icon_url,
    oidc_effective,
    oidc_is_configured,
    password_auth_effective,
)
from ...services.campaigns.user_data import guest_member_by_code, league_guest_by_code
from .._login import issue_login
from ._schemas import GuestLoginRequest, LoginRequest, SetupRequest


# pg_advisory_xact_lock key ("grimsetp" in ASCII).
_PG_SETUP_LOCK = 0x6772696D73657470


def auth_status(db: Session = Depends(get_db)):
    return {
        "initialized": db.query(User).count() > 0,
        "password_min_length": passwords.PASSWORD_MIN_LENGTH,
        "share_link_password_min_length": passwords.SHARE_LINK_PASSWORD_MIN_LENGTH,
    }


@limiter.limit(AUTH_RATE_LIMIT)
def auth_setup(
    request: Request,
    data: SetupRequest,
    response: Response,
    db: Session = Depends(get_db),
):
    if db.query(User).count() > 0:
        raise HTTPException(400, "Server is already initialized")
    # Hashed first, as it takes a moment.
    hashed = hash_password(data.password)
    # Counted and inserted under one lock.
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _PG_SETUP_LOCK})
    else:
        begin_write(db, immediate=True)
    if db.query(User).count() > 0:
        db.rollback()
        raise HTTPException(400, "Server is already initialized")
    user = User(username=data.username, hashed_password=hashed, role="admin")
    db.add(user)
    db.commit()
    db.refresh(user)
    return issue_login(db, user, response, request)


@limiter.limit(AUTH_RATE_LIMIT)
def auth_login(
    request: Request,
    data: LoginRequest,
    response: Response,
    db: Session = Depends(get_db),
):
    if not password_auth_effective(get_raw(db)):
        raise HTTPException(403, "Password authentication is disabled")
    # Usernames are matched case-insensitively so a user who registered as
    # "Admin" can still log in as "admin"/"ADMIN" - "Émile" as "émile" too
    # (full Unicode folding, see backend/usernames.py). Passwords stay
    # case-sensitive.
    typed = fold_username(data.username) or ""
    user = find_by_username(db, data.username)
    # Failed attempts are also counted per account, whatever address they come
    # from: against the account the name reached, so every spelling that reaches
    # it shares one count, or the folded name when it reached none. A browser
    # this account has signed in from before keeps its own count, so failures
    # elsewhere don't lock the owner out of it.
    device = login_devices.device_for(request, user.id if user else None)
    account = f"id:{user.id}" if user else f"name:{typed}"
    scope, key = (LOGIN_DEVICE_SCOPE, device) if device else (LOGIN_ACCOUNT_SCOPE, account)
    if account_attempts_blocked(scope, key):
        raise HTTPException(429, "Too many failed sign-in attempts - try again later")
    # Verify even when no such user exists (verify_password runs a dummy hash
    # for a None hash), so an unknown username takes as long to refuse as a
    # wrong password.
    password_ok = verify_password(data.password, user.hashed_password if user else None)
    if not user or not password_ok:
        record_account_failure(scope, key)
        raise HTTPException(401, "Invalid username or password")
    login_devices.remember(response, user.id, device, request)
    return issue_login(db, user, response, request)


@limiter.limit(AUTH_RATE_LIMIT)
def guest_login(
    request: Request,
    data: GuestLoginRequest,
    response: Response,
    db: Session = Depends(get_db),
):
    if not guest_access_effective(get_raw(db)):
        raise HTTPException(403, "Guest access is disabled")
    if not data.code:
        raise HTTPException(401, "Invalid invite code")

    member = guest_member_by_code(db, data.code)
    if member is None:
        return _league_guest_login(db, data.code, request, response)
    if not member.is_guest or member.status != "accepted":
        raise HTTPException(401, "Invalid invite code")

    user = db.query(User).filter_by(id=member.user_id).first()
    if not user or user.role != "guest" or user.guest_scope == GUEST_SCOPE_WARGAME:
        raise HTTPException(401, "Invalid invite code")

    body = issue_login(db, user, response, request, origin="guest")
    body["campaign_id"] = member.campaign_id
    return body


def _league_guest_login(db: Session, code: str, request: Request, response: Response) -> dict:
    """Sign in with a league guest's code, which is on the account itself."""
    user = league_guest_by_code(db, code)
    if user is None or user.role != "guest" or user.guest_scope != GUEST_SCOPE_WARGAME:
        raise HTTPException(401, "Invalid invite code")
    first = (
        db.query(LeagueMember.league_id)
        .filter_by(user_id=user.id)
        .order_by(LeagueMember.joined_at, LeagueMember.id)
        .first()
    )
    body = issue_login(db, user, response, request, origin="guest")
    body["league_id"] = first[0] if first else None
    return body


def auth_logout(
    request: Request,
    response: Response,
    refresh_token: Optional[str] = Cookie(None, alias=REFRESH_COOKIE_NAME),
    db: Session = Depends(get_db),
):
    """Revoke the current session and clear both auth cookies.

    Deliberately requires no auth so a client with an already-expired access
    token can still log out cleanly — the refresh cookie alone identifies which
    session to end, and an unknown or missing one is not an error.
    """
    if refresh_token:
        revoke_session_by_token(db, refresh_token)
    clear_auth_cookie(response, request)
    clear_refresh_cookie(response, request)
    return {"ok": True}


@limiter.limit(AUTH_RATE_LIMIT)
def auth_refresh(
    request: Request,
    response: Response,
    refresh_token: Optional[str] = Cookie(None, alias=REFRESH_COOKIE_NAME),
    db: Session = Depends(get_db),
):
    """Exchange a refresh token for a new access token, rotating the refresh token.

    Rate-limited like the other credential-checking endpoints: the refresh
    cookie is a bearer credential, so this must not be a free brute-force oracle.

    The user is re-read from the database on every refresh, so a role change or
    a deleted account takes effect at the next refresh rather than lingering
    until the old token's natural expiry.
    """
    if not refresh_token:
        raise HTTPException(401, "No refresh token")

    session = get_active_session(db, refresh_token)
    if session is None:
        # Unknown, expired, revoked, or a detected replay (which has already
        # revoked the session inside get_active_session). Clear the dead cookie
        # so the client stops retrying with it.
        clear_refresh_cookie(response, request)
        clear_auth_cookie(response, request)
        raise HTTPException(401, "Invalid or expired refresh token")

    user = db.query(User).filter_by(id=session.user_id).first()
    if not user:
        revoke_session(db, session)
        clear_refresh_cookie(response, request)
        clear_auth_cookie(response, request)
        raise HTTPException(401, "User no longer exists")
    if user.role == "guest" and not guest_still_invited(db, user):
        # A guest's session lasts only as long as guest access and their invite.
        revoke_session(db, session)
        clear_refresh_cookie(response, request)
        clear_auth_cookie(response, request)
        raise HTTPException(401, "Guest access has ended")

    set_log_user(user.username)
    new_refresh = rotate_session(db, session)
    token = create_token(user.id, user.username, user.role, session_id=session.id)
    set_auth_cookie(response, token, request)
    set_refresh_cookie(response, new_refresh, request)
    return {
        "token": token,
        "user": {
            "id": user.id,
            "username": user.username,
            "display_name": user.display_name,
            "role": user.role,
            "api_keys_allowed": user_keys_allowed(user),
            "share_links_allowed": share_policy.user_can_share(db, user),
            "guest_scope": guest_scope_of(user),
        },
    }


def _session_payload(session: AuthSession, current_session_id: Optional[str]) -> dict:
    return {
        "id": session.id,
        "origin": session.origin or "password",
        "user_agent": session.user_agent,
        "ip_address": session.ip_address,
        "created_at": session.created_at.isoformat() if session.created_at else None,
        "last_used_at": session.last_used_at.isoformat() if session.last_used_at else None,
        "expires_at": session.expires_at.isoformat() if session.expires_at else None,
        # Lets the UI label one row "this device" and warn before ending it.
        "current": bool(current_session_id) and session.id == current_session_id,
    }


def list_sessions(
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """The caller's own live sessions, newest first."""
    return [_session_payload(s, user.session_id) for s in list_user_sessions(db, user.id)]


def revoke_one_session(
    session_id: str,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Revoke one of the caller's own sessions.

    Scoped to the caller's own rows: a session id is a bare UUID, so looking it
    up without the user filter would let anyone end anyone else's session.
    """
    session = (
        db.query(AuthSession).filter_by(id=session_id, user_id=str(user.id)).first()
    )
    if session is None:
        raise HTTPException(404, "Session not found")
    revoke_session(db, session)
    return {"ok": True, "revoked": 1}


def revoke_other_sessions(
    request: Request,
    response: Response,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Log out everywhere else, keeping the caller's current session alive.

    When the access token carries no ``sid`` (a token minted before sessions
    existed), there is no current session to preserve, so every session is
    revoked and the caller is logged out along with everyone else.
    """
    revoked = revoke_user_sessions(db, user.id, except_session_id=user.session_id)
    db.commit()
    if not user.session_id:
        clear_auth_cookie(response, request)
        clear_refresh_cookie(response, request)
    return {"ok": True, "revoked": revoked, "kept_current": bool(user.session_id)}


def auth_config(db: Session = Depends(get_db)):
    raw = get_raw(db)
    msg_enabled = raw.get("custom_login_message_enabled", "false") == "true"
    eff = oidc_effective(raw)
    oidc_ready = oidc_is_configured(raw)
    return {
        "password_auth_enabled": password_auth_effective(raw),
        "guest_access_enabled": guest_access_effective(raw),
        "custom_login_message_enabled": msg_enabled,
        "custom_login_message": raw.get("custom_login_message", "") if msg_enabled else "",
        # OIDC — only expose enough for the login screen to render the button.
        # The button is shown only when the IdP is fully configured.
        "oidc_enabled": eff["oidc_enabled"] and oidc_ready,
        "oidc_button_text": eff["oidc_button_text"] if oidc_ready else "",
        "oidc_button_bg_color": eff["oidc_button_bg_color"] if oidc_ready else "",
        "oidc_button_text_color": eff["oidc_button_text_color"] if oidc_ready else "",
        "oidc_button_border_color": eff["oidc_button_border_color"] if oidc_ready else "",
        "oidc_button_radius": (
            int(eff["oidc_button_radius"]) if oidc_ready and eff["oidc_button_radius"] else None
        ),
        "oidc_button_icon_url": oidc_button_icon_url(raw) if oidc_ready else "",
        "oidc_auto_launch": eff["oidc_auto_launch"] and oidc_ready,
        "oidc_app_sign_in": oidc_app_sign_in_enabled(raw),
    }


def auth_me(
    request: Request,
    response: Response,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    # Re-establish the session cookie for clients that authenticated with a
    # Bearer header but have no cookie yet — chiefly users who were logged in
    # before the cookie was introduced (issue #156). Reuse their existing token
    # rather than minting a new one so the expiry isn't silently extended.
    # Not for an API key: a Bearer header beside one was never checked.
    if not user.is_api_key and AUTH_COOKIE_NAME not in request.cookies:
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            set_auth_cookie(response, auth_header[len("Bearer ") :], request)

    u = db.query(User).filter_by(id=user.id).first()
    if not u:
        raise HTTPException(401, "User no longer exists")
    allow_explicit = u.allow_explicit if u.allow_explicit is not None else True
    campaign_access = u.campaign_access is None or bool(u.campaign_access)
    # Any key may ask whose it is, but an address is account data.
    email_shown = not user.is_api_key or has_level(user.key_permissions, "users", LEVEL_READ)
    return {
        "id": u.id,
        "username": u.username,
        "display_name": u.display_name,
        "email": u.email if email_shown else None,
        "role": u.role,
        "allow_explicit": allow_explicit,
        "explicit_locked": bool(u.explicit_locked),
        "campaign_access": campaign_access,
        "api_keys_allowed": user_keys_allowed(u),
        "share_links_allowed": share_policy.user_can_share(db, u),
        "oidc_linked": bool(u.oidc_subject),
        "guest_scope": guest_scope_of(u),
        "sidebar_stats": sidebar_stats.user_layout(u.sidebar_stats),
    }
