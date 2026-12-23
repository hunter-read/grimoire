"""Publishing an event, from any thread, without making the caller wait.

:func:`publish` hands the event to this worker's own streams there and then,
which only queues it, and leaves everything slower - other workers, listeners -
to a background thread. A commit hook or the library scan can call it freely.

:func:`touch` is for what changes many times a second, such as scan progress. It
only marks the source as changed; the thread reads it at most once every
``MIN_INTERVAL``, so a fast scan sends about one event a second and the last
state always goes out.

The thread starts on first use and sleeps until there is something to do.
"""
import logging
import threading
import time
from collections import deque
from dataclasses import replace
from typing import Callable, Optional

from .hub import Event, hub
from .origin import current_origin
from .relay import relay

logger = logging.getLogger("grimoire.events")

#: Seconds between two events from the same source.
MIN_INTERVAL = 1.0
# Events waiting for the thread. It falls this far behind only when Valkey hangs,
# and then the oldest go: other workers' pages ask again once it is back.
_MAX_OUTBOX = 1000

Listener = Callable[[Event], None]
Source = Callable[[], Optional[Event]]


class Publisher:
    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._outbox: deque[Event] = deque(maxlen=_MAX_OUTBOX)
        self._changed: set[str] = set()
        self._last_read: dict[str, float] = {}
        self._sources: dict[str, Source] = {}
        self._listeners: list[Listener] = []
        self._thread: Optional[threading.Thread] = None
        self._busy = False

    # --- Called from anywhere -------------------------------------------------

    def publish(self, event: Event) -> None:
        origin = current_origin()
        if origin and "origin" not in event.data:
            event = replace(event, data={**event.data, "origin": origin})
        hub.deliver(event)
        if not (self._listeners or relay.needed()):
            return
        with self._cond:
            self._outbox.append(event)
            self._wake()

    def touch(self, name: str) -> None:
        if name not in self._sources:
            return
        if not (hub.has_streams() or self._listeners or relay.needed()):
            return
        with self._cond:
            if name not in self._changed:
                self._changed.add(name)
                self._wake()

    def register_source(self, name: str, source: Source) -> None:
        self._sources[name] = source

    def add_listener(self, listener: Listener) -> None:
        with self._cond:
            self._listeners = [*self._listeners, listener]

    def remove_listener(self, listener: Listener) -> None:
        with self._cond:
            self._listeners = [item for item in self._listeners if item is not listener]

    def flush(self, timeout: float = 5.0) -> bool:
        """Wait until everything published so far has gone out. For tests."""
        with self._cond:
            return self._cond.wait_for(
                lambda: not (self._outbox or self._changed or self._busy), timeout
            )

    # --- The thread -----------------------------------------------------------

    def _wake(self) -> None:
        """Start the thread or wake it. Call with the condition held."""
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._run, name="grimoire-events", daemon=True)
            self._thread.start()
        self._cond.notify_all()

    def _run(self) -> None:
        while True:
            events, due = self._wait_for_work()
            try:
                for name in due:
                    event = self._read(name)
                    if event is not None:
                        hub.deliver(event)
                        events.append(event)
                if events and relay.needed():
                    relay.send(events)
                for event in events:
                    self._tell_listeners(event)
            except Exception:  # noqa: BLE001 - one bad event must not end live updates
                logger.exception("Couldn't pass on a live update")
            with self._cond:
                self._busy = False
                self._cond.notify_all()

    def _wait_for_work(self) -> tuple[list[Event], list[str]]:
        with self._cond:
            while True:
                now = time.monotonic()
                ready = {
                    name: self._last_read.get(name, float("-inf")) + MIN_INTERVAL
                    for name in self._changed
                }
                due = [name for name, at in ready.items() if at <= now]
                if self._outbox or due:
                    events = list(self._outbox)
                    self._outbox.clear()
                    for name in due:
                        self._changed.discard(name)
                        self._last_read[name] = now
                    self._busy = True
                    return events, due
                self._cond.wait(min(ready.values()) - now if ready else None)

    def _read(self, name: str) -> Optional[Event]:
        try:
            return self._sources[name]()
        except Exception as e:  # noqa: BLE001 - a status that can't be read is not worth more
            logger.debug("Couldn't read %s for a live update: %s", name, e)
            return None

    def _tell_listeners(self, event: Event) -> None:
        for listener in self._listeners:
            try:
                listener(event)
            except Exception:  # noqa: BLE001 - one listener must not cost the others theirs
                logger.exception("A listener failed on a %s event", event.type)


publisher = Publisher()


def publish(event: Event) -> None:
    """Tell whoever ``event`` may reach. Call it after the change is committed."""
    publisher.publish(event)


def touch(name: str) -> None:
    """Say that the source ``name`` changed; its event follows within a second."""
    publisher.touch(name)


def register_source(name: str, source: Source) -> None:
    """Name what :func:`touch` reads: ``source()`` builds the event, or None for none."""
    publisher.register_source(name, source)


def add_listener(listener: Listener) -> None:
    """Call ``listener(event)`` for every event published on this worker.

    On the publisher's thread, after the commit, and once per event however many
    workers there are, so an integration may take its time without holding up a
    request - though a slow one should hand off to a thread of its own.
    """
    publisher.add_listener(listener)


def remove_listener(listener: Listener) -> None:
    publisher.remove_listener(listener)
