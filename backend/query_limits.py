"""Answer a query parameter longer than any route takes with a 422.

A search box's text, a folder, a tag or an id travels in the query string, and
most of the routes reading one give it no length of its own. Searched for with
``LIKE``, a value past SQLite's 50,000-byte pattern limit failed inside the
query ("LIKE or GLOB pattern too complex") and came back as a 500. One limit
here covers every route at once, including ones added later: no value a route
uses comes near it, and it sits well under SQLite's, however the value's
characters are escaped or encoded. A route can still set a tighter
``max_length`` of its own, as ``/api/search`` does.

Pure ASGI, like the other middleware here: only the query string is read.
"""
from urllib.parse import parse_qsl

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

#: The most characters one query parameter's value may hold.
MAX_QUERY_VALUE_LENGTH = 10_000


def too_long(query_string: bytes) -> str | None:
    """The name of the first parameter whose value is over the limit, or None."""
    if len(query_string) <= MAX_QUERY_VALUE_LENGTH:
        return None  # no value can be longer than the whole string
    text = query_string.decode("latin-1")
    for name, value in parse_qsl(text, keep_blank_values=True, encoding="utf-8", errors="replace"):
        if len(value) > MAX_QUERY_VALUE_LENGTH:
            return name
    return None


class QueryLengthMiddleware:
    """Refuse a request with an over-long query parameter before any route reads it."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        name = too_long(scope.get("query_string") or b"") if scope["type"] == "http" else None
        if name is None:
            await self.app(scope, receive, send)
            return
        response = JSONResponse(
            {
                "detail": [
                    {
                        "type": "string_too_long",
                        "loc": ["query", name[:100]],
                        "msg": f"Must be at most {MAX_QUERY_VALUE_LENGTH} characters",
                    }
                ]
            },
            status_code=422,
        )
        await response(scope, receive, send)
