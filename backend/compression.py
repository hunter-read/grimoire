"""Gzip for the large text responses: library JSON, and the app's own scripts.

A library of a few thousand systems is several megabytes of JSON, which a phone
on Wi-Fi feels. A reverse proxy usually compresses it, but a direct address has
none. A proxy passes on a response that already has a ``Content-Encoding``, so
the two together compress once; ``COMPRESS_RESPONSES=false`` leaves it to the
proxy.

What nobody thought about is sent as it is:

* **Where.** Only the API areas in ``_API_AREAS`` and paths outside the API (the
  built frontend). Compressing a response that holds both a secret and text
  someone else chose can give the secret away by its length (BREACH), and
  sign-in, API keys, guest codes, feed links and the like are spread over many
  areas. ``tests/test_compression.py`` checks these areas' response models for
  fields that look like one.
* **What.** Only the types in ``_TYPES``. Images, audio, PDFs, archives and
  models are already compressed.
* **How.** Only a whole ``200`` with a ``Content-Length``, and no download. A
  response that does not say how long it is is a stream (server-sent events, an
  archive built as it is sent), which must arrive as it is written, and a
  ``206`` is a range of bytes of the original.

Pure ASGI, like the other middleware here.
"""
import re
import zlib

import anyio.to_thread
from starlette.applications import Starlette
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from backend.spa_fallback import is_reserved

#: The API areas (``/api/<area>/...``) whose responses may be compressed: the
#: library itself. Add one only if nothing it returns is a secret.
_API_AREAS = frozenset(
    {
        "audio",
        "audio-folders",
        "books",
        "compendium",
        "content",
        "duplicates",
        "favorites",
        "files",
        "map-folders",
        "maps",
        "model-folders",
        "models",
        "rulesets",
        "search",
        "systems",
        "tags",
        "token-folders",
        "tokens",
    }
)

_TYPES = frozenset(
    {
        "application/json",
        "application/javascript",
        "text/javascript",
        "text/css",
        "image/svg+xml",
    }
)

#: Smaller than this, the headers and the work cost more than is saved.
MINIMUM_SIZE = 1024
#: Close to the best ratio for JSON at a fraction of the highest levels' time.
_LEVEL = 4
#: A body handed over in one piece of this size is compressed on a thread, not the
#: event loop. A file is read in smaller pieces, each a millisecond or so.
_THREAD_SIZE = 128 * 1024

_GZIP = re.compile(r"(?:^|,)\s*(?:x-)?gzip\s*(?:;\s*q=([0-9.]+)\s*)?(?=,|$)", re.IGNORECASE)


def accepts_gzip(accept_encoding: str) -> bool:
    """Whether an ``Accept-Encoding`` value takes gzip (``gzip;q=0`` refuses it)."""
    match = _GZIP.search(accept_encoding)
    if match is None:
        return False
    try:
        return match.group(1) is None or float(match.group(1)) > 0
    except ValueError:
        return False


def may_compress(path: str) -> bool:
    """Whether responses at ``path`` may be compressed at all."""
    if path.startswith("/api/"):
        return path.split("/")[2] in _API_AREAS
    # Every other path the server keeps for itself is left out; the rest are
    # the frontend's files.
    return not is_reserved(path)


def _compressible(status: int, headers: Headers) -> bool:
    if status != 200 or "content-encoding" in headers:
        return False
    if headers.get("content-disposition", "").strip().lower().startswith("attachment"):
        return False
    if headers.get("content-type", "").partition(";")[0].strip().lower() not in _TYPES:
        return False
    length = headers.get("content-length", "")
    return length.isdigit() and int(length) >= MINIMUM_SIZE


class CompressionMiddleware:
    """Compress what the module docstring allows, for clients that take gzip."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not may_compress(scope["path"]):
            await self.app(scope, receive, send)
            return
        # A HEAD has the headers of a body and no body to compress.
        headers = Headers(scope=scope)
        gzip = scope["method"] != "HEAD" and accepts_gzip(headers.get("accept-encoding", ""))
        held = headers.get("if-none-match", "")
        await self.app(scope, receive, _Responder(send, gzip, held).send)


def _weaken(headers: MutableHeaders) -> None:
    etag = headers.get("etag")
    if etag and not etag.startswith("W/"):
        headers["ETag"] = f"W/{etag}"


def add_compression(app: Starlette, enabled: bool) -> None:
    """Compress ``app``'s responses, unless ``COMPRESS_RESPONSES`` is off."""
    if enabled:
        app.add_middleware(CompressionMiddleware)


class _Responder:
    """One response's ``send``: passes it on, or compresses it."""

    def __init__(self, send: Send, gzip: bool, held: str):
        self._send = send
        self._gzip = gzip
        # The tags of the copies the client already has.
        self._held = held
        # The response's start, held until its first body says whether that is all.
        self._start: Message | None = None
        self._compressor: "zlib._Compress | None" = None

    async def send(self, message: Message) -> None:
        if message["type"] == "http.response.start":
            await self._on_start(message)
        elif message["type"] == "http.response.body" and self._compressor is not None:
            await self._on_body(message)
        else:
            if self._start is not None:
                # Not a body this can compress (a file handed to the server).
                start, self._start, self._compressor = self._start, None, None
                await self._send(start)
            await self._send(message)

    async def _on_start(self, message: Message) -> None:
        headers = MutableHeaders(raw=message.setdefault("headers", []))
        compressible = _compressible(message["status"], headers)
        # A cache must keep the two forms apart, whichever this one is. A 304
        # repeats the header, and does not say what type it stands for.
        if compressible or message["status"] == 304:
            headers.add_vary_header("Accept-Encoding")
        # The client updates its copy's headers from a 304, so a compressed copy
        # must not be given the original's strong tag.
        if message["status"] == 304 and f"W/{headers.get('etag')}" in self._held:
            _weaken(headers)
        if not (compressible and self._gzip):
            await self._send(message)
            return
        self._start = message
        self._compressor = zlib.compressobj(_LEVEL, zlib.DEFLATED, zlib.MAX_WBITS | 16)

    async def _on_body(self, message: Message) -> None:
        more = message.get("more_body", False)
        body = message.get("body", b"")
        if len(body) >= _THREAD_SIZE:
            packed = await anyio.to_thread.run_sync(self._pack, body, more)
        else:
            packed = self._pack(body, more)
        if self._start is not None:
            start, self._start = self._start, None
            headers = MutableHeaders(raw=start["headers"])
            headers["Content-Encoding"] = "gzip"
            # The length is known only when this is the whole body.
            if more:
                del headers["Content-Length"]
            else:
                headers["Content-Length"] = str(len(packed))
            # Ranges are of the original's bytes, and a strong ETag promises them.
            del headers["Accept-Ranges"]
            _weaken(headers)
            await self._send(start)
        await self._send({**message, "body": packed})

    def _pack(self, body: bytes, more: bool) -> bytes:
        assert self._compressor is not None
        packed = self._compressor.compress(body)
        return packed if more else packed + self._compressor.flush()
