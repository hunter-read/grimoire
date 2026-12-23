"""Personal API keys: permissions, hashing, and request checks (issue #489).

A key is sent as ``X-API-Key: <key>``. Every key belongs to a user and the
request runs **as that user** - their role, their campaigns, their favourites -
narrowed by the key's permissions. A key can never do more than its owner: the
role guards and handlers still run exactly as for the owner's own session, and
this module only decides which parts of the API the key may touch at all, from
the matched route:

* The route's OpenAPI **tag** picks the permission, through :data:`PERMISSIONS`.
  That table is the one place tags are grouped (``tokens`` + ``token-frames``);
  a test fails if a router tag is neither mapped nor in :data:`EXCLUDED_TAGS`.
* The **method** picks the level: ``GET``/``HEAD`` need Read, anything else Read
  and Write. A ``POST`` that only takes a body and changes nothing is marked
  :data:`READ_ONLY` on the route and counts as Read.
* Single routes inside a mapped tag that change credentials (password, account
  deletion, OPDS and calendar tokens, guest invite codes, sign-in settings) are
  marked :data:`EXCLUDED` on the route. Where such a field shares a route with
  ordinary ones (a user's password, the OIDC settings), the handler refuses it
  for a key with :func:`assert_session`.
* ``GET /auth/me`` is marked :data:`ANY_KEY`: every key may ask whose it is,
  whatever its permissions. An app signed in with a key starts from that answer.
* :data:`ALL_PERMISSIONS` (``"*"``) in a key's permissions sets a floor for
  every permission at once, including ones added in later versions.

Which levels a user is *offered* comes from the routes too: each route's role
guard (``require_admin`` / ``require_gm_or_admin`` / ``require_not_guest``) says
who may call it, so a player is never offered Read and Write on game systems
they cannot edit (:func:`available_levels`).

Anything this module cannot place - an unmapped tag, a route with no tag, a
route spanning two permissions - is refused, so a new router fails closed.

Keys are ``grim_`` + 32 random bytes. Only the SHA-256 hash is stored: a
high-entropy random token needs no slow KDF, and the hash is what lookup keys on.
Keys migrated from the old single stats key have no prefix; lookup hashes the
whole presented value, so they authenticate the same way.
"""
from __future__ import annotations

import datetime
import hashlib
import hmac
import secrets
from dataclasses import dataclass, field
from typing import Any, Iterable, NamedTuple, NoReturn, Optional

from fastapi import HTTPException, Request

# Levels, lowest first. "none" is never stored: an absent permission is no access.
LEVEL_NONE = "none"
LEVEL_READ = "read"
LEVEL_WRITE = "write"
LEVELS = (LEVEL_NONE, LEVEL_READ, LEVEL_WRITE)
_RANK = {LEVEL_NONE: 0, LEVEL_READ: 1, LEVEL_WRITE: 2}

class Permission(NamedTuple):
    """One API key permission: the router tags it covers, what it's for, and
    the section of the key editor it's listed under."""

    tags: tuple[str, ...]
    description: str
    group: str


# Sections of the key editor, in display order. A new permission joins one of
# these (the UI shows an unknown group under its id, so nothing is ever lost).
GROUPS = ("library", "media", "campaigns", "admin")

# Permission → its tags, an English description for API clients (the UI
# translates its own copy) and its group. Order is the order the UI lists them.
PERMISSIONS: dict[str, Permission] = {
    # Library
    "stats": Permission(
        ("stats",), "Library counts and totals (e.g. for dashboard widgets like Homepage)", "library"
    ),
    "library": Permission(
        ("library",),
        "Scan status, start or cancel a rescan, clean up missing items, "
        "version and changelog info",
        "library",
    ),
    "books": Permission(("books",), "Books and their metadata, covers, pages and files", "library"),
    "systems": Permission(
        ("systems", "compendium"),
        "Game systems, their covers, book folders and compendiums",
        "library",
    ),
    "search": Permission(("search",), "Full-text search across the library", "library"),
    "tags": Permission(
        ("tags",), "Create, rename, merge and delete tags, and list tagged items", "library"
    ),
    "lookups": Permission(
        ("lookups",),
        "Genres, system families, parent systems, licenses and dice/materials",
        "library",
    ),
    "downloads": Permission(("downloads",), "Download files and zip archives", "library"),
    # Media
    "maps": Permission(("maps",), "Maps and map folders", "media"),
    "tokens": Permission(
        ("tokens", "token-frames"), "Tokens, token folders and token frames", "media"
    ),
    "audio": Permission(("audio",), "Audio tracks, their covers and folders", "media"),
    "models": Permission(("models",), "3D models and model folders", "media"),
    "share-links": Permission(
        ("share-links",),
        "Create, list and revoke your public share links",
        "media",
    ),
    # Campaigns and the owner's own data
    "campaigns": Permission(
        ("campaigns",),
        "Campaigns, members, sessions, wiki pages and linked resources",
        "campaigns",
    ),
    "characters": Permission(
        ("characters", "content", "rulesets"),
        "Character sheets and the characters built on them, the content catalogue, "
        "and the rulesets a table plays with",
        "campaigns",
    ),
    "armies": Permission(
        ("armies", "leagues"),
        "Army lists, the source books they cite, and the leagues you play in",
        "campaigns",
    ),
    "connectors": Permission(
        ("connectors",),
        "Your connections to other services (virtual tabletops and the like): list them, "
        "test them, see what you sent. Sending an item needs that item's own permission",
        "campaigns",
    ),
    "personal": Permission(
        ("favorites", "bookmarks", "saved-filters", "pins", "audio-sets", "themes"),
        "Your favorites, bookmarks, saved filters, pins, saved playlists and soundboards, "
        "and themes",
        "campaigns",
    ),
    # Administration
    "files": Permission(
        ("files",),
        "Browse, upload, move, rename and delete files in the library folder",
        "admin",
    ),
    "duplicates": Permission(
        ("duplicates",), "Find, compare, link and merge duplicate items", "admin"
    ),
    "addons": Permission(
        ("addons",), "Community metadata add-ons: install, update, enable, run", "admin"
    ),
    "codex": Permission(
        ("codex",),
        "Grimoire Codex DB: connection settings, sending records and unlinking them",
        "admin",
    ),
    "maintenance": Permission(("maintenance",), "Metadata sidecar settings and export", "admin"),
    "backups": Permission(
        ("backups",), "List, create, download and delete backups, and the backup schedule", "admin"
    ),
    "logs": Permission(("logs",), "Read the application logs", "admin"),
    "settings": Permission(("settings",), "App settings", "admin"),
    "users": Permission(
        ("users",), "User accounts, roles and access grants, and your own preferences", "admin"
    ),
}

# A key's permissions may also hold this, raising every permission - present and
# future - to at least its level. Explicit entries can still go higher.
ALL_PERMISSIONS = "*"

TAG_PERMISSIONS: dict[str, str] = {
    tag: perm for perm, spec in PERMISSIONS.items() for tag in spec.tags
}

# Tags a key can never reach, whatever its permissions (ALL_PERMISSIONS included):
# sign-in and session flows (all but the ANY_KEY read of who is signed in), and
# key management itself - a key must never be able to mint or widen keys.
# "share" is the public share-link route (issue #541): it takes no login of any
# kind - the token in the path is the credential - so a key has nothing to add.
# "api-docs" is the signed-in API documentation (API_DOCS=signed-in): a page
# for a person in a browser, and API_DOCS=public serves it to anyone instead.
# "oauth" is the consent page's API for MCP sign-in (issue #906): approving a
# client mints a grant, which is key management by another name.
# "events" is the live update stream (issue #1155): it spans campaigns, scans
# and logs at once, so no one permission describes it. An integration polls
# those areas' own endpoints, each under its own permission.
EXCLUDED_TAGS = frozenset({"auth", "api-keys", "share", "api-docs", "oauth", "events"})

# Roles, weakest first.
ROLE_RANK = {"guest": 0, "player": 1, "gm": 2, "admin": 3}

# Route markers, passed as ``openapi_extra=`` so they also show in the schema.
_MARKER = "x-api-key-access"
READ_ONLY: dict[str, Any] = {_MARKER: LEVEL_READ}
EXCLUDED: dict[str, Any] = {_MARKER: LEVEL_NONE}
# Reads open to every working key, though their tag is in EXCLUDED_TAGS.
ANY_KEY: dict[str, Any] = {_MARKER: "any"}

KEY_PREFIX = "grim_"
# Characters of a new key kept for display: "grim_" plus seven random ones.
DISPLAY_PREFIX_LEN = 12
# last_used_at is written at most this often per key, so a busy integration
# does not turn every request into a write.
LAST_USED_THROTTLE = datetime.timedelta(seconds=60)


def generate_key() -> str:
    return KEY_PREFIX + secrets.token_urlsafe(32)


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def as_utc(dt: Optional[datetime.datetime]) -> Optional[datetime.datetime]:
    """SQLite hands datetimes back naive; they were written as UTC."""
    if dt is None or dt.tzinfo is not None:
        return dt
    return dt.replace(tzinfo=datetime.timezone.utc)


def is_expired(expires_at: Optional[datetime.datetime], now: datetime.datetime) -> bool:
    expiry = as_utc(expires_at)
    return expiry is not None and expiry <= now


# ---------------------------------------------------------------------------
# Route → permission
# ---------------------------------------------------------------------------


def granted_level(permissions: Optional[dict[str, str]], permission: str) -> str:
    """The level a key holds for ``permission``, counting ALL_PERMISSIONS."""
    perms = permissions or {}
    explicit = perms.get(permission, LEVEL_NONE)
    floor = perms.get(ALL_PERMISSIONS, LEVEL_NONE)
    return explicit if _RANK.get(explicit, 0) >= _RANK.get(floor, 0) else floor


def has_level(permissions: Optional[dict[str, str]], permission: str, needed: str) -> bool:
    """Whether a key with ``permissions`` holds at least ``needed`` on ``permission``."""
    return _RANK.get(granted_level(permissions, permission), 0) >= _RANK[needed]


SESSION_ONLY = "This change needs a signed-in session, not an API key"


def assert_session(user: Any, detail: str = SESSION_ONLY) -> None:
    """Refuse a key-authenticated ``user`` (a ``CurrentUser``) with 403.

    For the few changes inside a key-reachable route that only a signed-in
    session may make: passwords, sign-in addresses, the admin role, sign-in
    settings.
    """
    if getattr(user, "is_api_key", False):
        raise HTTPException(403, detail)


def route_permission(route: Any) -> Optional[str]:
    """The permission a route falls under, or None when keys may not use it."""
    tags = list(getattr(route, "tags", None) or [])
    if not tags:
        return None
    if (getattr(route, "openapi_extra", None) or {}).get(_MARKER) == LEVEL_NONE:
        return None
    perms = set()
    for tag in tags:
        if tag in EXCLUDED_TAGS or tag not in TAG_PERMISSIONS:
            return None
        perms.add(TAG_PERMISSIONS[tag])
    return perms.pop() if len(perms) == 1 else None


def open_to_any_key(route: Any, method: str) -> bool:
    """Whether a key needs no permission here: a read marked :data:`ANY_KEY`."""
    marker = (getattr(route, "openapi_extra", None) or {}).get(_MARKER)
    return marker == ANY_KEY[_MARKER] and method.upper() in ("GET", "HEAD")


def required_level(route: Any, method: str) -> str:
    """Read for GET/HEAD and marked read-only POSTs; Read and Write otherwise."""
    if method.upper() in ("GET", "HEAD"):
        return LEVEL_READ
    if (getattr(route, "openapi_extra", None) or {}).get(_MARKER) == LEVEL_READ:
        return LEVEL_READ
    return LEVEL_WRITE


def _guard_calls(dependant: Any) -> Iterable[Any]:
    for dep in getattr(dependant, "dependencies", None) or ():
        yield dep.call
        yield from _guard_calls(dep)


def route_min_role(route: Any) -> Optional[str]:
    """The weakest role a route's guard dependencies admit, or None if public.

    Read from the dependency tree (router-level guards included), so it tracks
    the code rather than a hand-kept list. A handler that checks the role inline
    instead is seen as open here and still refuses on its own; this only decides
    what the UI offers, never what a key may actually do.
    """
    from .auth import get_current_user, require_admin, require_gm_or_admin, require_not_guest

    calls = set(_guard_calls(getattr(route, "dependant", None)))
    if get_current_user not in calls:
        # Public (health, sign-in, feeds with their own token): not a key's to use.
        return None
    if require_admin in calls:
        return "admin"
    if require_gm_or_admin in calls:
        return "gm"
    if require_not_guest in calls:
        return "player"
    return "guest"


def available_levels(routes: Iterable[Any], role: str) -> dict[str, list[str]]:
    """Levels worth offering ``role`` per permission, from the routes that exist.

    A permission is offered only if the role can call at least one of its
    routes, and Read and Write only if it can call a write route - so a player
    sees game systems as Read at most, and never sees logs or users at all.
    """
    from .route_table import effective_routes

    rank = ROLE_RANK.get(role, 0)
    reach: dict[str, str] = {}
    # The routes as served, with tags and guards merged from every router they
    # were included into - not the bare module-router declarations.
    for route in effective_routes(routes):
        perm = route_permission(route)
        min_role = route_min_role(route) if perm else None
        if perm is None or min_role is None or ROLE_RANK[min_role] > rank:
            continue
        for method in getattr(route, "methods", None) or ():
            level = required_level(route, method)
            if _RANK[level] > _RANK[reach.get(perm, LEVEL_NONE)]:
                reach[perm] = level
    return {
        perm: list(LEVELS[: _RANK[reach[perm]] + 1]) for perm in PERMISSIONS if perm in reach
    }


def normalize_permissions(raw: Any, levels: dict[str, list[str]]) -> dict[str, str]:
    """Validate a ``{permission: level}`` map from a client, dropping No access.

    ``levels`` is :func:`available_levels` for the key's owner. Raises
    ``ValueError`` naming the first bad entry: a level the owner's role doesn't
    offer should be refused, not silently downgraded.
    """
    if not isinstance(raw, dict):
        raise ValueError("permissions must be an object of permission → level")
    out: dict[str, str] = {}
    for perm, level in raw.items():
        if perm == ALL_PERMISSIONS:
            if level not in LEVELS:
                raise ValueError(f"Level {level!r} is not available for all permissions")
            if level != LEVEL_NONE:
                out[perm] = level
            continue
        if perm not in PERMISSIONS:
            raise ValueError(f"Unknown permission: {perm}")
        if perm not in levels:
            raise ValueError(f"Your role cannot use {perm}")
        if level not in levels.get(perm, ()):
            raise ValueError(f"Level {level!r} is not available for {perm}")
        if level != LEVEL_NONE:
            out[perm] = level
    return out


# ---------------------------------------------------------------------------
# Authenticating a request
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class KeyPrincipal:
    """Who a key-authenticated request is: the key, and the user it acts as."""

    id: str
    user_id: str
    username: str
    role: str
    # The key's own permission map, for callers that check per action rather
    # than per route - the MCP server checks it once per tool call.
    permissions: dict[str, str] = field(default_factory=dict)


def keys_enabled() -> bool:
    """Whether API keys exist on this instance at all (``API_KEYS_ENABLED``)."""
    from . import config

    return config.API_KEYS_ENABLED


def user_keys_allowed(user: Any) -> bool:
    """Whether ``user`` (an ORM ``User``) may create and use API keys.

    Never while the instance has keys turned off. Otherwise admins always may,
    and everyone else only once an admin (or the OIDC permissions claim) has
    turned ``api_keys_enabled`` on for them. Guests never may: their account
    exists only to reach one campaign by invite code.
    """
    if user is None or not keys_enabled():
        return False
    role = getattr(user, "role", None)
    if role == "admin":
        return True
    if role not in ROLE_RANK or role == "guest":
        return False
    return bool(getattr(user, "api_keys_enabled", False))


def _refuse(request: Request, detail: str) -> NoReturn:
    """Refuse a key that doesn't work: 429 once this client is over its
    failed-key allowance, otherwise 401 and the failure is counted."""
    from .security import api_key_attempts_blocked, record_api_key_failure

    if api_key_attempts_blocked(request):
        raise HTTPException(429, "Too many invalid API key attempts - try again later")
    record_api_key_failure(request)
    raise HTTPException(401, detail)


class OwnerRefused(Exception):
    """A key's or grant's owner may not use it: ``status`` 401 when the owner is
    gone, 403 when they may no longer hold keys."""

    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail


def check_owner(db: Any, user_id: str) -> Any:
    """The owner (an ORM ``User``) of a key or OAuth grant, if they may still use it.

    Read fresh on every use, so a demoted user's keys and grants lose what the
    demotion took away, and turning keys off for a user (or the instance)
    refuses every key and grant they hold at once. Raises :class:`OwnerRefused`.
    """
    from .models import User

    owner = db.query(User).filter_by(id=user_id).first()
    if owner is None:
        raise OwnerRefused(401, "Invalid API key")
    if not user_keys_allowed(owner):
        raise OwnerRefused(403, "API keys are not enabled for your account")
    return owner


def touch(db: Any, row: Any, owner: Any, now: datetime.datetime) -> None:
    """Record that ``row`` (a key or grant) was used, at most once a minute."""
    from .services.user_activity import record_activity

    last = as_utc(row.last_used_at)
    if last is None or now - last >= LAST_USED_THROTTLE:
        row.last_used_at = now
        # The owner's own activity (issue #576) rides the same write.
        record_activity(db, owner.id, now.replace(tzinfo=None))
        db.commit()


def principal_for(row: Any, owner: Any) -> KeyPrincipal:
    return KeyPrincipal(
        id=row.id,
        user_id=owner.id,
        username=owner.username,
        role=owner.role or "player",
        permissions=dict(row.permissions or {}),
    )


def authenticate(presented: str, request: Request, *, check_route: bool = True) -> KeyPrincipal:
    """Resolve ``presented`` to a key and check it may call the matched route.

    401 for a key that doesn't exist or has expired; 403 for a valid key on a
    route keys can't use, or without the level the request needs - the latter
    names both, so the owner knows exactly what to grant - and for a key whose
    owner may no longer hold keys. With keys off for the instance, every key is
    refused outright. Failed attempts are throttled per client IP (429), see
    ``security.py``.

    ``check_route=False`` skips the route check for an endpoint that checks the
    key's permissions itself, per action (the MCP server, one ``/mcp`` route
    fronting many tools). Everything else - existence, expiry, the owner still
    being allowed keys, throttling - still applies.
    """
    from .config import SessionLocal
    from .models import ApiKey

    if not keys_enabled():
        raise HTTPException(403, "API keys are disabled on this server")

    from .route_table import request_route

    # The effective route (parent routers' tags and guards merged in). None when
    # it cannot be resolved, which route_permission() refuses below.
    route = request_route(request)
    method = request.method
    presented_hash = hash_key(presented.strip())
    now = datetime.datetime.now(datetime.timezone.utc)
    db = SessionLocal()
    try:
        row = db.query(ApiKey).filter_by(key_hash=presented_hash).first()
        # An OAuth grant's key_hash belongs to a value nobody holds; refusing
        # the row outright keeps a grant from ever acting as a key regardless.
        if (
            row is None
            or row.client_id is not None
            or not hmac.compare_digest(row.key_hash, presented_hash)
        ):
            _refuse(request, "Invalid API key")
        if is_expired(row.expires_at, now):
            _refuse(request, "API key has expired")

        try:
            owner = check_owner(db, row.user_id)
        except OwnerRefused as refused:
            if refused.status == 401:
                _refuse(request, refused.detail)
            raise HTTPException(refused.status, refused.detail)

        if check_route and not open_to_any_key(route, method):
            permission = route_permission(route)
            if permission is None:
                raise HTTPException(403, "API keys cannot be used for this endpoint")
            needed = required_level(route, method)
            granted = granted_level(row.permissions, permission)
            if _RANK.get(granted, 0) < _RANK[needed]:
                raise HTTPException(
                    403,
                    f"This API key needs {needed!r} access to {permission!r} "
                    f"(it has {granted!r})",
                )

        touch(db, row, owner, now)
        return principal_for(row, owner)
    finally:
        db.close()
