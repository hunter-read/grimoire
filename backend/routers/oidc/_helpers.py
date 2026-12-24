"""ID-token validation, userinfo fetch, and user-resolution helpers."""
import base64
import hashlib
import logging
import secrets
import time
from typing import Optional, cast
from urllib.parse import urlsplit

import httpx
from joserfc import jwt
from joserfc.errors import JoseError
from joserfc.jwk import KeySet, KeySetSerialization
from joserfc.jws import JWSRegistry
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ...models import User
from ...usernames import match_username
from ...services.app_settings import VALID_SIGNING_ALGS
from ._state import _jwks_cache, _state_store  # noqa: F401  (re-exported)
from ._usernames import _free_username


logger = logging.getLogger("grimoire.oidc")


def _pkce_pair() -> tuple[str, str]:
    """Return (code_verifier, code_challenge) for S256 PKCE."""
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def _safe_return_to(value: Optional[str]) -> str:
    """Return ``value`` if it is a same-origin path, else ``"/"``.

    The callback redirects to ``return_to`` straight after setting the session
    cookies, so anything a browser could resolve to another origin would make
    the sign-in an open redirect (and, before the token left the URL, handed
    that origin the token). A bare ``startswith("/")`` is not enough: ``//evil.example`` is
    protocol-relative, browsers treat ``\\`` as ``/`` (so ``/\\evil.example``
    is too), and they strip tabs/newlines anywhere in a URL (so
    ``/\\t/evil.example`` collapses to ``//evil.example``).
    """
    if not value or not value.startswith("/") or len(value) > 2048:
        return "/"
    if value[1:2] in ("/", "\\"):
        return "/"
    # Reject backslashes, control characters and whitespace outright rather
    # than reasoning about how each browser normalises them.
    if any(c == "\\" or c == "#" or ord(c) < 0x21 or ord(c) == 0x7F for c in value):
        return "/"
    parts = urlsplit(value)
    if parts.scheme or parts.netloc:
        return "/"
    return value


# ---------------------------------------------------------------------------
# Provider responses
# ---------------------------------------------------------------------------


class _OIDCError(Exception):
    """A sign-in that can't go ahead.

    ``str(e)`` is for the server log. ``public`` is what the login page may
    show, set only for messages that are safe and useful to anyone - a setting
    to fix, say - and None where the detail belongs in the log alone.
    """

    def __init__(self, message: str, public: Optional[str] = None) -> None:
        super().__init__(message)
        self.public = public


class OIDCProviderError(_OIDCError):
    """The identity provider answered with something that isn't a JSON object.

    An HTML error page from a proxy in front of it, an empty body, or JSON of
    the wrong shape. A subclass of ``_OIDCError`` so a caller that already turns
    that into a sign-in error handles this too; the reason stays in the log.
    """


#: What a request to the provider can raise for a URL it cannot use, beyond
#: ``httpx.HTTPError``: ``InvalidURL`` (``http://[::1``, a bad port) is not one,
#: and a host name with a label over 63 characters fails IDNA encoding with a
#: ``UnicodeError``.
FETCH_ERRORS = (httpx.HTTPError, httpx.InvalidURL, UnicodeError)
#: The same, or an answer that is not a JSON object.
PROVIDER_ERRORS = (httpx.HTTPError, httpx.InvalidURL, UnicodeError, OIDCProviderError)


def _provider_json(resp: httpx.Response, what: str) -> dict:
    """``resp``'s body as a JSON object, or ``OIDCProviderError``.

    Every endpoint an OpenID provider serves - discovery, token, JWKS, userinfo
    - answers with a JSON object, and the callers read it with ``.get``. Without
    this, a body that isn't JSON raised ``JSONDecodeError`` (a ``ValueError``,
    which an ``httpx.HTTPError`` handler doesn't catch) and one that parses to a
    list or a string failed at ``.get``: both a 500 rather than a sign-in error.
    """
    try:
        body = resp.json()
    except ValueError as e:
        # JSONDecodeError, or UnicodeDecodeError for a body that isn't text.
        raise OIDCProviderError(f"{what} response is not JSON: {e}") from e
    if not isinstance(body, dict):
        raise OIDCProviderError(
            f"{what} response is a JSON {type(body).__name__}, not an object"
        )
    return body


# Discovery documents fetched recently, by URL: (fetched at, document). Without
# it, every sign-in on an instance with only the issuer configured fetched the
# document again, once per endpoint looked up. Failures are not cached.
_DISCOVERY_TTL = 3600  # seconds
_discovery_cache: dict[str, tuple[float, dict]] = {}


def _discovery_doc(issuer: str, *, fresh: bool = False) -> dict:
    """Fetch and return the OpenID Connect discovery document, or {} on failure.

    ``fresh`` skips the cached copy (and replaces it), for an admin action that
    must see the document as the provider serves it now.
    """
    if not issuer:
        return {}
    issuer = issuer.strip()
    if issuer.endswith("/.well-known/openid-configuration"):
        url = issuer
    else:
        url = f"{issuer.rstrip('/')}/.well-known/openid-configuration"
    cached = None if fresh else _discovery_cache.get(url)
    if cached and time.monotonic() - cached[0] < _DISCOVERY_TTL:
        return cached[1]
    try:
        resp = httpx.get(url, timeout=5.0, follow_redirects=True)
        if resp.status_code == 200:
            doc = _provider_json(resp, "discovery")
            if doc:
                _discovery_cache[url] = (time.monotonic(), doc)
            return doc
    except PROVIDER_ERRORS as e:
        # Discovery is best-effort (caller falls back to configured endpoints),
        # but log so a misconfigured/unreachable issuer is diagnosable.
        logger.warning("OIDC discovery fetch failed for %s: %s", url, e)
    return {}


def _try_endpoint(issuer: str, key: str) -> str:
    """Best-effort discovery fallback for a missing endpoint."""
    value = _discovery_doc(issuer).get(key, "")
    return value if isinstance(value, str) else ""


def _discover_issuer(issuer_url: str) -> str:
    """Return the canonical issuer from the discovery document, falling back to issuer_url."""
    return _discovery_doc(issuer_url).get("issuer", "") or issuer_url


# ---------------------------------------------------------------------------
# ID token validation
# ---------------------------------------------------------------------------


def _get_jwks(jwks_uri: str, force: bool = False) -> dict:
    """Return the IdP's signing keys, from cache unless ``force`` (key rotation)."""
    if not force:
        cached = _jwks_cache.get(jwks_uri)
        if cached is not None:
            return cached
    try:
        resp = httpx.get(jwks_uri, timeout=10.0, follow_redirects=True)
        resp.raise_for_status()
        # A body that isn't a JSON object raises OIDCProviderError, an
        # _OIDCError, and is not cached.
        keys = _provider_json(resp, "jwks")
    except FETCH_ERRORS as e:
        raise _OIDCError(f"jwks fetch failed: {e}") from e
    _jwks_cache.set(jwks_uri, keys)
    return keys


# What decoding a token can raise. joserfc reports most problems as JoseError,
# but a malformed key set or a key that doesn't fit the token's algorithm can
# surface as ValueError, TypeError or KeyError.
_DECODE_ERRORS = (JoseError, ValueError, TypeError, KeyError)

# Clock skew allowed between us and the provider on exp, nbf and iat.
CLAIMS_LEEWAY = 30  # seconds


class _IdTokenRegistry(JWSRegistry):
    """joserfc's JWS checks, with room for what providers put in an ID token.

    The default 512-byte header refuses a token whose header carries its
    signing certificate chain (``x5c``), which some providers send; a chain of
    a few certificates is several kilobytes. A signature from a 8192-bit RSA
    key is 1,366 characters, past the default 1,024.
    """

    max_header_length = 16 * 1024
    max_signature_length = 2048


def _decode(id_token: str, keys: dict, alg: str) -> jwt.Token:
    """Verify ``id_token``'s signature against ``keys``, accepting only ``alg``.

    Pinned rather than taken from the token's header, so a token in any other
    algorithm - ``none`` included - is refused before its signature is looked at.
    The key is the one the token's ``kid`` names, or the set's only key.
    """
    # The provider's JSON, unchecked: a set without "keys", or a key that can't
    # be read, raises one of _DECODE_ERRORS like a bad signature does.
    key_set = KeySet.import_key_set(cast(KeySetSerialization, keys))
    # A registry passed to decode replaces its ``algorithms``, so the pin is
    # the registry's own.
    registry = _IdTokenRegistry(algorithms=[alg])
    return jwt.decode(id_token, key_set, algorithms=[alg], registry=registry)


def _check_claims(claims: dict, *, issuer: str, client_id: str) -> None:
    """Raise a JoseError unless the token is from ``issuer``, for ``client_id``
    (alone or among several audiences), and not expired beyond the leeway."""
    jwt.JWTClaimsRegistry(
        leeway=CLAIMS_LEEWAY,
        iss={"essential": True, "value": issuer},
        aud={"essential": True, "value": client_id},
        exp={"essential": True},
    ).validate(claims)


def _validate_id_token(
    id_token: str,
    *,
    issuer: str,
    client_id: str,
    jwks_uri: str,
    expected_nonce: str,
    allowed_alg: str,
) -> dict:
    if allowed_alg not in VALID_SIGNING_ALGS:
        # HS256 used to be offered, but a shared-secret token can't be checked
        # against the provider's published keys, so it could never sign in.
        unsupported = (
            f"signing algorithm {allowed_alg or '(none)'} is not supported - "
            "choose RS256 or another listed algorithm in Settings"
        )
        raise _OIDCError(unsupported, public=unsupported)
    if not jwks_uri:
        raise _OIDCError("jwks uri is not configured", public="jwks uri is not configured")

    keys = _get_jwks(jwks_uri)
    try:
        token = _decode(id_token, keys, allowed_alg)
    except _DECODE_ERRORS:
        # Try once with a forced JWKS refresh — handles key rotation.
        keys = _get_jwks(jwks_uri, force=True)
        try:
            token = _decode(id_token, keys, allowed_alg)
        except _DECODE_ERRORS as e:
            raise _OIDCError(f"id_token signature invalid: {e}") from e

    claims = token.claims
    try:
        _check_claims(claims, issuer=issuer, client_id=client_id)
    except JoseError as e:
        raise _OIDCError(f"id_token claims invalid: {e}") from e

    # Algorithm check (defense-in-depth - _decode already accepts only allowed_alg)
    header = token.header or {}
    alg = header.get("alg")
    if allowed_alg and alg and alg != allowed_alg:
        raise _OIDCError(f"id_token alg {alg} != configured {allowed_alg}")

    if claims.get("nonce") != expected_nonce:
        raise _OIDCError("id_token nonce mismatch")

    # OIDC Core §3.1.3.7: a token for several audiences must name us as the
    # party it was issued to, and an azp that is present must be us.
    aud = claims.get("aud")
    azp = claims.get("azp")
    if (isinstance(aud, list) and len(aud) > 1 and azp is None) or (
        azp is not None and azp != client_id
    ):
        raise _OIDCError("id_token azp does not name this client")

    return dict(claims)


def _fetch_userinfo(userinfo_url: Optional[str], access_token: Optional[str]) -> dict:
    if not userinfo_url or not access_token:
        return {}
    try:
        resp = httpx.get(
            userinfo_url,
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=10.0,
            follow_redirects=True,
        )
        resp.raise_for_status()
        return _provider_json(resp, "userinfo")
    except PROVIDER_ERRORS as e:
        # Best-effort, as before: the ID token has already proved who this is,
        # and userinfo only adds claims some providers leave out of it.
        logger.warning("OIDC userinfo fetch failed: %s", e)
        return {}


# ---------------------------------------------------------------------------
# User resolution
# ---------------------------------------------------------------------------


_ROLE_PRIORITY = {"admin": 3, "gm": 2, "player": 1}
# The group each role comes from unless an admin names another one.
DEFAULT_ROLE_GROUPS = {"admin": "admin", "gm": "gm", "player": "player"}


def role_group_names(eff: dict) -> dict[str, str]:
    """The group name each role is granted by, from the effective OIDC settings."""
    return {
        role: (eff.get(f"oidc_{role}_group") or "").strip() or default
        for role, default in DEFAULT_ROLE_GROUPS.items()
    }


def _group_key(name: str) -> str:
    """How a group name is compared: case-insensitively, and with Keycloak's
    leading slash dropped from a top-level group's full path (``/admin``).

    Only one leading slash, and only when nothing else in the name is a path
    separator - ``/team/admin`` is a subgroup of ``team``, not ``admin``.
    """
    key = name.strip().casefold()
    if key.startswith("/") and "/" not in key[1:]:
        key = key[1:]
    return key


def _role_from_groups(
    claims: dict, groups_claim: str, group_names: Optional[dict[str, str]] = None
) -> Optional[str]:
    """Return the highest-priority role found in the configured groups claim, or None.

    A group grants a role only when its name is exactly the one configured for
    that role (``group_names``, default ``admin``/``gm``/``player``), ignoring
    case and Keycloak's leading ``/`` on a top-level group. Names that merely
    end in a role name (``jellyfin-admin``, ``/media/admin``) belong to other
    applications and grant nothing.
    """
    if not groups_claim:
        return None
    val = claims.get(groups_claim)
    if val is None:
        return None
    if isinstance(val, str):
        # Some IdPs return a comma- or space-separated string.
        groups = [g.strip() for g in val.replace(",", " ").split() if g.strip()]
    elif isinstance(val, list):
        groups = [str(g) for g in val]
    else:
        return None

    names = role_group_names(
        {f"oidc_{role}_group": name for role, name in (group_names or {}).items()}
    )
    wanted = {role: _group_key(name) for role, name in names.items()}
    present = {_group_key(g) for g in groups}

    best: Optional[str] = None
    best_rank = 0
    for role, key in wanted.items():
        if key in present and _ROLE_PRIORITY[role] > best_rank:
            best, best_rank = role, _ROLE_PRIORITY[role]
    return best


def _permissions_from_claim(claims: dict, perm_claim: str) -> Optional[dict]:
    """Pull the permissions object from a configured claim. Returns None if unset."""
    if not perm_claim:
        return None
    val = claims.get(perm_claim)
    if not isinstance(val, dict):
        return None
    return val


def _email_verified(claims: dict) -> bool:
    """Whether the provider vouches for the email claim, for account matching.

    A provider that reports ``email_verified`` as false is saying the address
    was never confirmed, so it can't identify an existing account. Providers
    that omit the claim entirely (Entra ID, for one) are taken at their word,
    as before.
    """
    if "email_verified" not in claims:
        return True
    value = claims.get("email_verified")
    if isinstance(value, str):
        return value.strip().lower() == "true"
    return value is True


def _claim_text(claims: dict, key: str) -> Optional[str]:
    """A text claim, trimmed, or None when it is missing, blank or not text."""
    value = claims.get(key)
    if isinstance(value, str):
        return value.strip() or None
    return None


# Shown on the login page when a sign-in's subject is linked through another
# issuer and nothing else matches.
PROVIDER_CHANGED = (
    "this account was linked through a different sign-in provider - "
    "an administrator needs to keep or forget the old sign-in links before you can sign in"
)


def current_issuer(eff: dict) -> str:
    """The issuer the configured provider's ID tokens carry, or "" if unknown.

    The Token Issuer setting when set, else the discovery document's
    ``issuer`` - never the Issuer URL as typed, which may differ from it. The
    document is fetched afresh: the link actions that ask must not act on an
    issuer the provider has since changed.
    """
    pinned = (eff.get("oidc_token_issuer") or "").strip()
    if pinned:
        return pinned
    found = _discovery_doc(eff.get("oidc_issuer_url") or "", fresh=True).get("issuer")
    return found.strip() if isinstance(found, str) else ""


def stamp_legacy_links(db: Session, issuer: str) -> None:
    """Record ``issuer`` on every OIDC link that has none.

    Only links made before issuers were recorded have none. The first sign-in
    to see them is through the provider configured then.
    """
    legacy = (User.oidc_subject.is_not(None), User.oidc_issuer.is_(None))
    if db.query(User.id).filter(*legacy).first() is not None:
        db.query(User).filter(*legacy).update({User.oidc_issuer: issuer})


def keep_links_for_issuer(db: Session, issuer: str) -> int:
    """Record ``issuer`` on every OIDC link; how many there are.

    For a provider that changed address rather than identity: its accounts
    sign in on their subjects again.
    """
    count = (
        db.query(User)
        .filter(User.oidc_subject.is_not(None))
        .update({User.oidc_issuer: issuer})
    )
    db.commit()
    return count


def forget_links_from_other_issuers(db: Session, issuer: str) -> int:
    """Clear every OIDC link made through an issuer other than ``issuer``.

    For a switch to a genuinely different provider, whose subjects may collide
    with the old one's: those accounts can then be matched or registered
    afresh. A link with no issuer recorded yet is left alone. Returns how many
    were cleared.
    """
    count = (
        db.query(User)
        .filter(User.oidc_issuer.is_not(None), User.oidc_issuer != issuer)
        .update({User.oidc_subject: None, User.oidc_issuer: None})
    )
    db.commit()
    return count


# How many times _resolve_user tries to save before giving up.
_SAVE_ATTEMPTS = 2


def _resolve_user(db: Session, claims: dict, eff: dict) -> User:
    """Find or create the local user from the validated OIDC claims, and save it.

    Raises _OIDCError if access is denied (no group match, auto-register off,
    etc.). Two sign-ins at once can both pick the same free username, email or
    subject before either is saved, so the database refuses the second: it is
    tried once more against what the first saved - passing over the name it
    refused - then refused as an _OIDCError rather than an error page.
    """
    # The usernames this sign-in has tried to register.
    tried: list[str] = []
    for attempt in range(_SAVE_ATTEMPTS):
        try:
            user = _match_or_register(db, claims, eff, tried)
            db.commit()
        except IntegrityError as e:
            db.rollback()
            if attempt + 1 == _SAVE_ATTEMPTS:
                logger.warning("OIDC: the user could not be saved: %s", e.orig)
                raise _OIDCError("the account could not be saved - try signing in again") from e
            logger.info("OIDC: saving the user clashed with another change, trying again: %s", e.orig)
            continue
        db.refresh(user)
        return user
    raise AssertionError("every attempt returns or raises")  # pragma: no cover


def _match_or_register(db: Session, claims: dict, eff: dict, tried: list[str]) -> User:
    """The local user for these claims, found or created and updated, unsaved.

    A new account's username is added to ``tried``, and none already in it is
    used again.
    """
    sub = str(claims.get("sub") or "").strip()
    if not sub:
        raise _OIDCError("id_token missing sub claim")
    issuer = _claim_text(claims, "iss")
    if not issuer:
        raise _OIDCError("id_token missing iss claim")

    # A claim that is not text (a list, a number, an object) is ignored.
    email = (_claim_text(claims, "email") or "").lower() or None
    # Only the provider's login name is used to find an existing account; the
    # looser display fields below are just for naming a newly registered one.
    preferred = claims.get("preferred_username")
    login_name = (
        str(preferred).strip() or None
        if isinstance(preferred, (str, int)) and not isinstance(preferred, bool)
        else None
    )
    name_candidates = [
        login_name,
        _claim_text(claims, "nickname"),
        _claim_text(claims, "name"),
        email.split("@")[0] if email else None,
    ]

    # 1. Identity match: the subject together with the provider that vouched
    # for it, as a subject is only unique within its issuer.
    stamp_legacy_links(db, issuer)
    user = db.query(User).filter_by(oidc_subject=sub).first()
    # Linked through another issuer: a different provider, or the same one at a
    # new address. Either way that account isn't signed in on the subject
    # alone; the matching below may still link it, or another, afresh.
    elsewhere = user if user is not None and user.oidc_issuer != issuer else None
    if elsewhere is not None:
        user = None

    # 2. Existing-user matching (admin-configured). This links an account to
    # the provider for the first time, so it only considers accounts that are
    # not linked to it yet and are full accounts rather than campaign guests.
    # An account linked through another issuer is looked up too, but only to be
    # refused below unless the link is this person's own.
    if user is None and eff["oidc_match_by"] in ("email", "username"):
        unlinked = db.query(User).filter(
            or_(User.oidc_subject.is_(None), User.oidc_issuer != issuer),
            User.is_guest.is_not(True),
        )
        if eff["oidc_match_by"] == "email" and email and _email_verified(claims):
            user = unlinked.filter(User.email == email).first()
        elif eff["oidc_match_by"] == "username" and login_name:
            # Most providers let people pick their own login name, so a name
            # alone never links an admin account: whoever registered "admin"
            # at the provider would sign in as Grimoire's admin.
            user = match_username(
                unlinked.filter(or_(User.role.is_(None), User.role != "admin")), login_name
            )

    # The account linked through another issuer that stands in the way, if any:
    # the matched one, when its link is to a subject of its own rather than this
    # one, or the subject's own account when nothing matched. Neither is moved to
    # this sign-in, nor is the person registered anew, which would hand them an
    # empty account in place of theirs: an admin keeps or forgets the old links
    # instead.
    blocked = elsewhere if user is None else None
    if (
        user is not None
        and user is not elsewhere
        and user.oidc_subject is not None
        and user.oidc_issuer != issuer
    ):
        blocked = user
    if blocked is not None:
        logger.info(
            "OIDC: user %s is linked through issuer %r, not %r",
            blocked.id, blocked.oidc_issuer, issuer,
        )
        raise _OIDCError(PROVIDER_CHANGED)

    # 3. Group-based role (returns None if no groups claim configured)
    role_from_groups = _role_from_groups(
        claims, eff["oidc_groups_claim"], role_group_names(eff)
    )
    if eff["oidc_groups_claim"] and role_from_groups is None:
        # Groups claim is configured but the user is in none of the role groups.
        raise _OIDCError("no matching group in OIDC claims")

    # 4. Permissions claim (returns None when unset)
    perms = _permissions_from_claim(claims, eff["oidc_permissions_claim"])
    if eff["oidc_permissions_claim"] and perms is None:
        # Per spec: missing claim → access denied
        raise _OIDCError("permissions claim missing from OIDC response")

    created = user is None
    if user is None:
        if not eff["oidc_auto_register"]:
            raise _OIDCError("no matching user and auto-register is disabled")
        username = _free_username(db, name_candidates, sub, refused=tried)
        tried.append(username)
        # Email collision avoidance: drop the email rather than fail registration
        if email and db.query(User).filter_by(email=email).first():
            email = None
        user = User(
            username=username,
            email=email,
            oidc_subject=sub,
            oidc_issuer=issuer,
            hashed_password=None,
            role=role_from_groups or "player",
        )
        db.add(user)
    else:
        # Link the account if this is its first sign-in through this provider
        if not user.oidc_subject or user.oidc_issuer != issuer:
            if elsewhere is not None and elsewhere is not user:
                # The subject is still on the account it was linked to through
                # the other issuer, which can't sign in with it any more.
                logger.info(
                    "OIDC: clearing the link of user %s (%s), its subject now goes to user %s",
                    elsewhere.id, elsewhere.username, user.id,
                )
                elsewhere.oidc_subject = None
                elsewhere.oidc_issuer = None
                db.flush()
            logger.info(
                "OIDC: linking user %s (%s) through issuer %r", user.id, user.username, issuer
            )
            user.oidc_subject = sub
            user.oidc_issuer = issuer
        if email and user.email != email and _email_verified(claims):
            # Only update email if it doesn't conflict
            existing = db.query(User).filter_by(email=email).first()
            if existing is None or existing.id == user.id:
                user.email = email

    # Re-sync role from groups on every login when the claim is configured
    if eff["oidc_groups_claim"] and role_from_groups:
        # Demoting the last admin would lock the system; we still apply the
        # change but only if it doesn't violate that invariant.
        if user.role == "admin" and role_from_groups != "admin":
            admin_count = db.query(User).filter_by(role="admin").count()
            if admin_count > 1:
                user.role = role_from_groups
        else:
            user.role = role_from_groups

    # Permissions claim → per-field user state
    if perms is not None:
        if "viewNSFW" in perms or created:
            # The provider decides, so the user can't override a "no". A new
            # account whose claim leaves viewNSFW out gets a "no" too, so
            # explicit content stays opt-in; an existing one keeps its value.
            user.allow_explicit = bool(perms.get("viewNSFW", False))
            user.explicit_locked = not user.allow_explicit
        if "campaignAccess" in perms:
            user.campaign_access = bool(perms["campaignAccess"])
        if "apiKeys" in perms:
            user.api_keys_enabled = bool(perms["apiKeys"])

    return user
