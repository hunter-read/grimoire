"""The event streams open on this worker, and handing events to them.

A stream lives on the event loop; events come from anywhere - a request's
thread, the scan, the relay - so everything here can be called from any thread.
"""
import asyncio
import json
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Optional

#: Tells a page it may have missed something, so it should ask again.
RESYNC = "resync"
#: Never sent to a page: the stream checks at once that it may still be open.
RECHECK = "account.changed"

#: Events waiting for a page that is not reading them. Past this the backlog is
#: dropped for a single "ask again", which is worth as much and costs less.
MAX_QUEUED = 200
#: Streams one account may have open on a worker. Far above any real number of
#: visible tabs; it stops a broken client from collecting connections.
MAX_PER_USER = 30


@dataclass(frozen=True)
class Event:
    """Something that changed, and who may be told.

    ``data`` is what the page receives beside ``type``. ``users`` are account
    ids and ``roles`` account roles; an event reaches a stream that matches
    either, and one with neither reaches nobody.
    """

    type: str
    data: dict[str, Any] = field(default_factory=dict)
    users: frozenset[str] = frozenset()
    roles: frozenset[str] = frozenset()

    def reaches(self, user_id: str, role: str) -> bool:
        return user_id in self.users or role in self.roles

    def payload(self) -> str:
        return json.dumps({**self.data, "type": self.type}, separators=(",", ":"))

    def to_wire(self) -> dict[str, Any]:
        """The event as another worker needs it, its audience included."""
        return {
            "type": self.type,
            "data": self.data,
            "users": sorted(self.users),
            "roles": sorted(self.roles),
        }

    @classmethod
    def from_wire(cls, raw: dict[str, Any]) -> "Event":
        return cls(
            type=str(raw["type"]),
            data=dict(raw.get("data") or {}),
            users=frozenset(raw.get("users") or ()),
            roles=frozenset(raw.get("roles") or ()),
        )


class Subscription:
    """One open stream: who it belongs to, and the events waiting for it."""

    def __init__(self, user_id: str, role: str, loop: asyncio.AbstractEventLoop) -> None:
        self.user_id = user_id
        self.role = role
        self._loop = loop
        # None ends the stream.
        self._queue: asyncio.Queue[Optional[Event]] = asyncio.Queue()

    def offer(self, event: Optional[Event]) -> None:
        """Queue ``event``, from any thread. None closes the stream."""
        try:
            self._loop.call_soon_threadsafe(self._put, event)
        except RuntimeError:
            pass  # The loop has closed, and the stream with it.

    def _put(self, event: Optional[Event]) -> None:
        if event is not None and self._queue.qsize() >= MAX_QUEUED:
            while not self._queue.empty():
                if self._queue.get_nowait() is None:
                    event = None  # Already closing: that must not be dropped.
            if event is not None:
                # The dropped events may have included a recheck.
                self._queue.put_nowait(Event(RECHECK))
                event = Event(RESYNC)
        self._queue.put_nowait(event)

    async def next(self, timeout: float) -> Optional[Event]:
        """The next event, or None once closed. TimeoutError after ``timeout`` seconds."""
        async with asyncio.timeout(timeout):
            return await self._queue.get()


class Hub:
    """Every stream open on this worker."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscriptions: set[Subscription] = set()
        self._closed = False
        # The last job status another worker sent, by event type, and when: that
        # worker's status is not visible here without Valkey.
        self._remote: dict[str, tuple[float, Event]] = {}

    def subscribe(self, user_id: str, role: str) -> Subscription:
        """Open a stream for an account. Call from the event loop that serves it."""
        subscription = Subscription(user_id, role, asyncio.get_running_loop())
        with self._lock:
            self._subscriptions.add(subscription)
            closed = self._closed
        if closed:
            subscription.offer(None)
        return subscription

    def unsubscribe(self, subscription: Subscription) -> None:
        with self._lock:
            self._subscriptions.discard(subscription)
            if not self._subscriptions:
                self._remote.clear()

    def has_room(self, user_id: str) -> bool:
        """Whether an account may open one more stream here."""
        return sum(s.user_id == user_id for s in self._all()) < MAX_PER_USER

    def has_streams(self) -> bool:
        return bool(self._subscriptions)

    def _all(self) -> list[Subscription]:
        with self._lock:
            return list(self._subscriptions)

    def deliver(self, event: Event, *, remote: bool = False) -> None:
        """Hand ``event`` to every stream it may reach."""
        if remote and "status" in event.data:
            with self._lock:
                self._remote[event.type] = (time.monotonic(), event)
        for subscription in self._all():
            if event.reaches(subscription.user_id, subscription.role):
                subscription.offer(event)

    def remote_status(self, event_type: str) -> tuple[float, Optional[Event]]:
        """The last status another worker sent, and its age in seconds."""
        with self._lock:
            held = self._remote.get(event_type)
        return (time.monotonic() - held[0], held[1]) if held else (0.0, None)

    def resync(self) -> None:
        """Tell every page to ask again: events from other workers were missed."""
        for subscription in self._all():
            subscription.offer(Event(RECHECK))
            subscription.offer(Event(RESYNC))

    def close(self) -> None:
        """End every stream, and any opened from now on. For shutdown."""
        with self._lock:
            self._closed = True
        for subscription in self._all():
            subscription.offer(None)

    def reopen(self) -> None:
        with self._lock:
            self._closed = False


hub = Hub()
