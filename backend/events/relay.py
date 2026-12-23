"""Passing events between workers, so an edit on one reaches a tab on another.

* With Valkey, its publish/subscribe.
* Without it, files in the local temp directory, which every worker of one
  server shares: each appends to a file of its own and reads the others'. Not
  the database, where a write each second would compete with the scan's.
* With a single worker, neither: there is nobody to tell.

Writing happens on the publisher's thread. Reading has a thread of its own,
which runs only while this worker has a stream open.
"""
import hashlib
import json
import logging
import multiprocessing
import os
import secrets
import threading
import time
from typing import Any, Optional, Protocol

from .. import config
from ..config import valkey_client
from ..file_locks import twin_dir
from .hub import Event, hub

logger = logging.getLogger("grimoire.events")

CHANNEL = "grimoire:events"
#: Marks what this worker sent, so that it doesn't read it back.
NODE = secrets.token_hex(8)

# Seconds between two looks at the other workers' files.
FILE_POLL_SECONDS = 0.5
# A worker's file is replaced by a new one past this size.
_MAX_FILE_BYTES = 256 * 1024
# A file no worker has written to for this long is a stopped worker's.
_STALE_FILE_SECONDS = 24 * 3600
_VALKEY_WAIT_SECONDS = 2.0
_RETRY_SECONDS = 2.0
# How long a new stream waits for the reader to be listening.
_READY_SECONDS = 3.0


def multiple_workers() -> bool:
    """Whether this process may be one of several serving the same site.

    uvicorn starts its workers with ``multiprocessing``, so one has a parent
    process and a lone server has none. (``--reload`` has one too, at the cost of
    a file nobody else reads.)
    """
    return multiprocessing.parent_process() is not None


def _channel(client: Any) -> str:
    """The channel for this server's Valkey database.

    Channels ignore the database number, so two servers kept apart by it on one
    Valkey would otherwise hear each other's scans.
    """
    pool = getattr(client, "connection_pool", None)
    database = getattr(pool, "connection_kwargs", {}).get("db") or 0
    return f"{CHANNEL}:{database}"


def _encode(events: list[Event]) -> bytes:
    body = {"node": NODE, "events": [event.to_wire() for event in events]}
    return json.dumps(body, separators=(",", ":")).encode("utf-8")


def _deliver(raw: Any) -> None:
    """Hand another worker's message to this worker's streams."""
    try:
        body = json.loads(raw)
        if body.get("node") == NODE:
            return
        events = [Event.from_wire(item) for item in body["events"]]
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        logger.debug("Skipped a live update that can't be read: %s", e)
        return
    for event in events:
        hub.deliver(event, remote=True)


class Reader(Protocol):
    """One way of hearing the other workers. ``read`` waits a moment for more."""

    def read(self) -> None: ...

    def close(self) -> None: ...


class ValkeyReader:
    def __init__(self, client: Any) -> None:
        self._pubsub = client.pubsub(ignore_subscribe_messages=False)
        self._pubsub.subscribe(_channel(client))
        # The server's confirmation: nothing published from here on is missed.
        self._pubsub.get_message(timeout=_VALKEY_WAIT_SECONDS)

    def read(self) -> None:
        message = self._pubsub.get_message(timeout=_VALKEY_WAIT_SECONDS)
        if message and message.get("type") == "message":
            _deliver(message["data"])

    def close(self) -> None:
        self._pubsub.close()


def _relay_dir() -> str:
    """The folder this server's workers share, in this user's own temp folder."""
    digest = hashlib.sha256(
        os.path.realpath(config.DATA_PATH).encode("utf-8", "surrogateescape")
    ).hexdigest()[:16]
    folder = os.path.join(twin_dir(), f"events-{digest}")
    os.makedirs(folder, mode=0o700, exist_ok=True)
    return folder


class FileWriter:
    """This worker's own file of events."""

    def __init__(self) -> None:
        self._number = 0
        self._previous: Optional[str] = None
        self._path: Optional[str] = None

    def write(self, line: bytes) -> None:
        if self._path is None:
            self._path = self._next_path()
            _remove_stale(os.path.dirname(self._path))
        # Opened each time: a file cleared out of the temp directory comes back.
        fd = os.open(self._path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            os.write(fd, line + b"\n")
            size = os.fstat(fd).st_size
        finally:
            os.close(fd)
        if size > _MAX_FILE_BYTES:
            # The full file stays until the next one fills, for readers behind.
            if self._previous:
                _unlink(self._previous)
            self._previous, self._path = self._path, self._next_path()

    def _next_path(self) -> str:
        self._number += 1
        return os.path.join(_relay_dir(), f"{NODE}-{self._number}.jsonl")


def _unlink(path: str) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass


def _files(folder: str) -> list[str]:
    try:
        return [name for name in os.listdir(folder) if name.endswith(".jsonl")]
    except FileNotFoundError:
        return []


def _remove_stale(folder: str) -> None:
    cutoff = time.time() - _STALE_FILE_SECONDS
    for name in _files(folder):
        path = os.path.join(folder, name)
        try:
            if os.stat(path).st_mtime < cutoff:
                os.unlink(path)
        except OSError:
            pass


class FileReader:
    """Follows every other worker's file, from where each ended when it began."""

    def __init__(self) -> None:
        self._folder = _relay_dir()
        self._offsets = {name: self._size(name) for name in _files(self._folder)}

    def _size(self, name: str) -> int:
        try:
            return os.stat(os.path.join(self._folder, name)).st_size
        except OSError:
            return 0

    def read(self) -> None:
        time.sleep(FILE_POLL_SECONDS)
        self.read_new()

    def read_new(self) -> None:
        names = [name for name in _files(self._folder) if not name.startswith(f"{NODE}-")]
        # Forget the ones that are gone, so the list doesn't grow.
        self._offsets = {name: self._offsets.get(name, 0) for name in names}
        for name in names:
            self._follow(name)

    def _follow(self, name: str) -> None:
        offset, size = self._offsets[name], self._size(name)
        if size < offset:
            offset = 0  # Removed and begun again.
        if size == offset:
            self._offsets[name] = offset
            return
        try:
            with open(os.path.join(self._folder, name), "rb") as handle:
                handle.seek(offset)
                data = handle.read()
        except OSError:
            return
        # Only whole lines: the last may still be being written.
        whole = data.rfind(b"\n") + 1
        self._offsets[name] = offset + whole
        for line in data[:whole].splitlines():
            _deliver(line)

    def close(self) -> None:
        pass


class Relay:
    def __init__(self) -> None:
        self._writer = FileWriter()
        self._send_failed = False
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._ready = threading.Event()

    def needed(self) -> bool:
        return valkey_client() is not None or multiple_workers()

    # --- Sending --------------------------------------------------------------

    def send(self, events: list[Event]) -> None:
        """Pass ``events`` to the other workers. Never raises."""
        message = _encode(events)
        try:
            if (client := valkey_client()) is not None:
                client.publish(_channel(client), message)
            else:
                self._writer.write(message)
        except Exception as e:  # noqa: BLE001 - live updates must not fail what they report
            # Once until it works again: a line for each would itself be a
            # change to the log, to be sent on in turn.
            if not self._send_failed:
                self._send_failed = True
                logger.warning("Couldn't pass live updates to the other workers: %s", e)
            return
        self._send_failed = False

    # --- Listening ------------------------------------------------------------

    def listen(self) -> None:
        """Hear the other workers while this one has a stream open.

        Call it once the stream is subscribed and before reading any state for
        it, so nothing falls between the two. May wait a few seconds for Valkey.
        """
        if not self.needed():
            return
        with self._lock:
            if self._thread is None:
                self._ready.clear()
                self._thread = threading.Thread(
                    target=self._run, name="grimoire-events-relay", daemon=True
                )
                self._thread.start()
        self._ready.wait(_READY_SECONDS)

    def _open(self) -> Reader:
        client = valkey_client()
        return ValkeyReader(client) if client is not None else FileReader()

    def _finished(self) -> bool:
        """Whether nobody is left to read for; if so, the thread is let go."""
        with self._lock:
            if hub.has_streams():
                return False
            self._thread = None
            return True

    def _run(self) -> None:
        began = time.monotonic()
        # Whether events may have gone by unread, and whether that was logged.
        gap = failing = False
        while not self._finished():
            reader: Optional[Reader] = None
            try:
                reader = self._open()
                if time.monotonic() - began >= _READY_SECONDS:
                    gap = True  # A stream stopped waiting and went ahead.
                self._ready.set()
                if gap:
                    hub.resync()
                failing = False
                while hub.has_streams():
                    reader.read()
                # Should a stream open before this thread is let go, it reads
                # again from here, having missed what came in between.
                gap = True
            except Exception as e:  # noqa: BLE001 - retried below
                if not failing:
                    logger.warning("Lost touch with the other workers' live updates: %s", e)
                gap = failing = True
                time.sleep(_RETRY_SECONDS)
            finally:
                if reader is not None:
                    try:
                        reader.close()
                    except Exception as e:  # noqa: BLE001 - it is being dropped anyway
                        logger.debug("Closing the live update reader failed: %s", e)


relay = Relay()
