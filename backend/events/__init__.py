"""Live updates: telling open pages that something changed (issue #1155).

A page subscribes once, to ``GET /api/events`` (Server-Sent Events), and is told
*what* changed - ``{"type": "character.updated", "id": "...", "campaign_id":
"..."}`` - never the new content. It then asks for that through the ordinary
endpoint, whose own access checks decide what the user sees. Job progress is
the exception: the event carries the status, so a scan costs no request a tick.

Every event names who may be told about it (:class:`Event`), so somebody who
can't open a note is not told it exists.

* ``hub`` - the streams open on this worker, and handing them events.
* ``capture`` - watches database sessions, and publishes what a commit changed.
  Handlers therefore publish nothing themselves; the few bulk updates that skip
  the ORM say what they changed with :func:`character_left`,
  :func:`note_sharing_changes` and the like.
* ``publisher`` - :func:`publish`, safe from any thread and never slow, and
  :func:`touch` for something that changes many times a second.
* ``relay`` - passing events between workers: Valkey, or files they all see.
* ``origin`` - which tab made a change, so it can ignore its own echo.
* ``shutdown`` - closing the streams, which would otherwise hold up a restart.

An outbound integration (webhooks, issue #543) can listen to the same events
with :func:`add_listener`.
"""
from .capture import account_changed, character_left, guests_changed, note_sharing_changes
from .hub import Event, Hub, Subscription, hub
from .logs import watch_logs
from .origin import OriginMiddleware
from .publisher import add_listener, publish, register_source, remove_listener, touch
from .relay import multiple_workers
from .shutdown import close_streams_on_shutdown

__all__ = [
    "Event",
    "Hub",
    "OriginMiddleware",
    "Subscription",
    "account_changed",
    "add_listener",
    "character_left",
    "close_streams_on_shutdown",
    "guests_changed",
    "hub",
    "multiple_workers",
    "note_sharing_changes",
    "publish",
    "register_source",
    "remove_listener",
    "touch",
    "watch_logs",
]
