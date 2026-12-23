"""Telling the log viewer that there are new lines to read.

The event says only that: the viewer asks ``/api/logs`` for the lines past its
last one, with its own level and user filter. Sent at most once a second.
"""
from ..config import _memory_handler
from .hub import Event
from .publisher import register_source, touch

LOGS_CHANGED = "logs.changed"


def _event() -> Event:
    return Event(LOGS_CHANGED, roles=frozenset({"admin"}))


def _on_entry() -> None:
    touch(LOGS_CHANGED)


def watch_logs() -> None:
    """Send an event as lines arrive. Safe to repeat."""
    register_source(LOGS_CHANGED, _event)
    _memory_handler.on_entry = _on_entry
