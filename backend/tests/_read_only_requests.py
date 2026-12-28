"""Catches a request that should only read, writing to the database.

``GET`` and ``HEAD`` promise to change nothing, and a ``POST`` marked
``READ_ONLY`` is open to an API key with Read access (see ``backend/api_keys.py``).
conftest installs this over the whole suite: every statement such a request
runs is looked at, and the test that made it fails if one writes something not
listed below. A new route is covered by whatever tests it has, without being
added anywhere.
"""
import contextvars
import re
from typing import Any, Optional

from sqlalchemy import event
from sqlalchemy.engine import Engine

from backend.api_keys import _MARKER, LEVEL_READ
from backend.route_table import request_route

_WRITE = re.compile(r"\s*(INSERT\s+(?:OR\s+\w+\s+)?INTO|UPDATE|DELETE\s+FROM|REPLACE\s+INTO)\s+[\"`]?(\w+)", re.I)
_SET = re.compile(r"\bSET\b(.*?)(?:\bWHERE\b|\bFROM\b|$)", re.I | re.S)
_COLUMN = re.compile(r"(?:^|,)\s*[\"`]?(\w+)[\"`]?\s*=")

#: Bookkeeping about who is asking, which any request does: when a key was last
#: used, and when its user was last here. (table -> the columns it may set)
_ANY_REQUEST = {"api_keys": {"last_used_at"}, "users": {"last_active_at"}}

#: What asking for a file finds out about it: that it is gone from the disk, or
#: that its thumbnail is. The next scan would record the same; until it does,
#: the item is not offered as one that can be opened.
_FOUND_ON_DISK = {"is_missing", "has_thumbnail"}
_LIBRARY = {"books", "generic_maps", "tokens", "audio", "models_3d"}

#: Routes that are a GET because a browser follows a link to them, and what
#: following it writes. (path -> table -> columns, or None for any write)
_LINKS: dict[str, dict[str, Optional[set[str]]]] = {
    # The identity provider sends the browser back here, which signs it in.
    "/api/auth/openid/callback": {"users": None, "auth_sessions": None},
    # A share link counts its uses, and may be limited to so many.
    "/api/share/{token}": {"share_links": {"last_used_at", "use_count"}},
    "/api/share/{token}/{filename}": {"share_links": {"last_used_at", "use_count"}},
}

_request: contextvars.ContextVar[Optional[dict]] = contextvars.ContextVar("request", default=None)
_found: list[str] = []


class _Scope:
    """Remembers the request being served, for the statements it runs."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        token = _request.set(scope)
        try:
            await self.app(scope, receive, send)
        finally:
            _request.reset(token)


class _Request:
    """As much of a request as ``request_route`` reads."""

    def __init__(self, scope: dict) -> None:
        self.scope = scope
        self.app = scope["app"]


def reading_route(scope: dict) -> Optional[str]:
    """The path of the route serving ``scope`` if it must write nothing, else None."""
    route = request_route(_Request(scope))
    extra = getattr(route, "openapi_extra", None) or {}
    if scope["method"] not in ("GET", "HEAD") and extra.get(_MARKER) != LEVEL_READ:
        return None
    return getattr(route, "path", scope["path"])


def write_in(statement: str) -> Optional[tuple[str, Optional[set[str]]]]:
    """The table ``statement`` writes to and, for an UPDATE, the columns it sets."""
    match = _WRITE.match(statement)
    if match is None:
        return None
    if match.group(1).upper() != "UPDATE":
        return match.group(2), None
    return match.group(2), set(_COLUMN.findall(_SET.search(statement).group(1)))


def allowed(path: str, table: str, columns: Optional[set[str]]) -> bool:
    if columns and columns <= _ANY_REQUEST.get(table, set()):
        return True
    # A book's updated_at moves with any change to its row.
    if table in _LIBRARY and columns and columns & _FOUND_ON_DISK:
        return columns <= _FOUND_ON_DISK | {"updated_at"}
    link = _LINKS.get(path, {})
    if table not in link:
        return False
    settable = link[table]
    return settable is None or (columns is not None and columns <= settable)


def _look(conn, cursor, statement, parameters, context, executemany) -> None:
    scope = _request.get()
    write = write_in(statement) if scope is not None else None
    if write is None:
        return
    path = reading_route(scope)
    if path is not None and not allowed(path, *write):
        _found.append(f"{scope['method']} {path} ran: {' '.join(statement.split())[:200]}")


def install(app: Any) -> None:
    app.add_middleware(_Scope)
    event.listen(Engine, "before_cursor_execute", _look)


def take() -> list[str]:
    """What has been found since this was last asked."""
    found = list(_found)
    _found.clear()
    return found
