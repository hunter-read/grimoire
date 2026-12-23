"""Which tab a change came from, so that tab can ignore the event for it.

The app sends a random ``X-Client-Id`` with each request, made up anew on every
page load. An event published by that request carries it back as ``origin``: the
tab that made the change already shows it, and fetching it again would only race
with whatever the user does next. It identifies nobody and grants nothing.
"""
import contextvars
import re
from typing import Optional

from starlette.types import ASGIApp, Receive, Scope, Send

HEADER = b"x-client-id"
_VALID = re.compile(rb"[A-Za-z0-9-]{8,64}")

_origin: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar(
    "grimoire_event_origin", default=None
)


def current_origin() -> Optional[str]:
    """The client id sent with the current request, if any."""
    return _origin.get()


class OriginMiddleware:
    """Pure-ASGI middleware that notes each request's client id."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        raw = dict(scope["headers"]).get(HEADER) if scope["type"] == "http" else None
        if raw is None or not _VALID.fullmatch(raw):
            await self.app(scope, receive, send)
            return
        token = _origin.set(raw.decode("ascii"))
        try:
            await self.app(scope, receive, send)
        finally:
            _origin.reset(token)
