"""Sending Grimoire content to other services through connector add-ons.

A connector add-on (``kind: connector``) describes a service and the requests
that put a map, token, track, handout or character into it. This package keeps
each user's key for it, sealed (``connections``), decides which addresses a key
may go to (``addresses``), and runs the requests (``engine``, ``client``), so
the definition never sees the key. Each area of the app builds the ``SendItem``
for its own content, after its own access checks, and calls :func:`engine.send`.

See ``docs/connectors.md``.
"""
from . import addresses, connections, engine
from .content import FilePart, SendItem, audio_part, image_part
from .errors import ConnectorError

__all__ = [
    "ConnectorError",
    "FilePart",
    "SendItem",
    "addresses",
    "audio_part",
    "connections",
    "engine",
    "image_part",
]
