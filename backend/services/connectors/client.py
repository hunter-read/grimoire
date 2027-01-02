"""Sending a connector's requests.

Every request goes to the connection's own address, with the user's key in the
header the connector names. Three rules keep the key where it belongs:

* Redirects are never followed. httpx drops ``Authorization`` on a redirect to
  another host, but not a custom header such as ``X-API-Key``, so following one
  could hand the key to wherever the service pointed.
* An address a user entered, or a fixed public one, is reached only through
  ``PublicOnlyTransport``: every connection goes to a public address that was
  checked when the connection opened.
* Nothing logs the key: it is added as a header here and appears in no URL.

Every request also waits on somebody else's server with a worker thread held,
so what one user can take up is bounded: ``TOTAL_TIMEOUT`` for everything one
action sends, and ``MAX_CONCURRENT`` actions at once.
"""
import json
import re
import socket
import threading
from collections import Counter
from dataclasses import dataclass
from typing import Any, Optional

import httpx

from ... import config
from ...addons.fetch import public_only_options
from ...addons.hosts import NotPublicError
from ...addons.jsonpath import values
from .content import FilePart
from .errors import ConnectorError

CONNECT_TIMEOUT = 10.0
#: Long enough for a large map to upload and be imported on the other side.
READ_TIMEOUT = 180.0
#: For everything one action sends and reads, uploads included. ``READ_TIMEOUT``
#: starts again with every byte received, so it bounds no request by itself.
TOTAL_TIMEOUT = 600.0
#: How many of one user's actions may wait on another service at once.
MAX_CONCURRENT = 4
#: A response is a JSON answer, never a download: anything bigger is refused.
MAX_RESPONSE_BYTES = 5 * 1024 * 1024
MAX_MESSAGE_LENGTH = 300
#: Control characters, and the halves of a surrogate pair JSON can carry alone:
#: neither can be stored or sent on.
_CONTROL = re.compile(r"[\x00-\x1f\x7f\ud800-\udfff]+")


@dataclass
class Endpoint:
    """Where requests go and how they are signed. ``key`` never leaves here."""

    service: str
    address: str
    header: str
    prefix: str
    key: str
    public_only: bool
    error_message: Optional[str] = None
    #: Where people open the service in a browser, when not ``address`` (a
    #: Docker address only Grimoire can reach). Links use it; requests never do.
    public_address: Optional[str] = None
    #: The user's saved connection this signs with, to note when it last worked.
    connection_id: Optional[str] = None
    #: Whose action this is, to count how many they have waiting.
    user_id: Optional[str] = None

    @property
    def link_base(self) -> str:
        return self.public_address or self.address


@dataclass
class Answer:
    status: int
    body: Any


class _Deadline:
    """Ends whatever a client is waiting for once its time is up.

    The wait is inside a socket read or write, out of reach of a check made
    between them, so a timer shuts the client's connections down and the read
    or write fails there and then. ``trace`` is httpcore's hook for following a
    request; it hands over each connection as it opens.
    """

    def __init__(self, seconds: float) -> None:
        self.expired = False
        self._lock = threading.Lock()
        self._sockets: list[socket.socket] = []
        self._timer = threading.Timer(seconds, self._expire)
        self._timer.daemon = True

    def start(self) -> None:
        self._timer.start()

    def cancel(self) -> None:
        self._timer.cancel()

    def _expire(self) -> None:
        with self._lock:
            self.expired = True
            waiting, self._sockets = self._sockets, []
        for sock in waiting:
            _shut_down(sock)

    def trace(self, event: str, info: dict[str, Any]) -> None:
        if not event.endswith((".connect_tcp.complete", ".start_tls.complete")):
            return
        sock = info["return_value"].get_extra_info("socket")
        if sock is None:
            return
        with self._lock:
            if not self.expired:
                self._sockets.append(sock)
                return
        _shut_down(sock)


def _shut_down(sock: socket.socket) -> None:
    try:
        # The plain socket's own method: a TLS socket's also drops its state,
        # which the thread reading from it is still using.
        socket.socket.shutdown(sock, socket.SHUT_RDWR)
    except OSError:
        pass  # Closed already, or replaced by the TLS socket made from it.


_waiting: Counter[str] = Counter()
_waiting_lock = threading.Lock()


class ConnectorClient(httpx.Client):
    """An httpx client for one action, with its deadline and its user's turn.

    Both start on entering the ``with`` block and end on leaving it.
    """

    def __init__(self, endpoint: Endpoint, **options: Any) -> None:
        super().__init__(**options)
        self.deadline = _Deadline(TOTAL_TIMEOUT)
        self._service = endpoint.service
        self._user_id = endpoint.user_id

    def __enter__(self) -> "ConnectorClient":
        if self._user_id is not None:
            with _waiting_lock:
                if _waiting[self._user_id] >= MAX_CONCURRENT:
                    raise ConnectorError(
                        f"You already have {MAX_CONCURRENT} requests waiting for an answer. "
                        "Try again when one has finished.",
                        status=429,
                        retry_after=10,
                    )
                _waiting[self._user_id] += 1
        try:
            self.deadline.start()
            super().__enter__()
        except BaseException:
            self._give_back()
            raise
        return self

    def __exit__(self, *exc: Any) -> None:
        self.deadline.cancel()
        try:
            super().__exit__(*exc)
        finally:
            self._give_back()

    def _give_back(self) -> None:
        if self._user_id is not None:
            with _waiting_lock:
                _waiting[self._user_id] -= 1
                if _waiting[self._user_id] <= 0:
                    del _waiting[self._user_id]


def open_client(endpoint: Endpoint) -> ConnectorClient:
    options = public_only_options() if endpoint.public_only else {}
    return ConnectorClient(
        endpoint,
        timeout=httpx.Timeout(READ_TIMEOUT, connect=CONNECT_TIMEOUT),
        follow_redirects=False,
        headers={"User-Agent": f"Grimoire/{config.VERSION}", "Accept": "application/json"},
        **options,
    )


def without_controls(text: str) -> str:
    """``text`` from another service, each run of characters unfit to keep a space."""
    return _CONTROL.sub(" ", text).strip()


def _clean(text: str) -> str:
    text = without_controls(text)
    return text if len(text) <= MAX_MESSAGE_LENGTH else text[: MAX_MESSAGE_LENGTH - 1] + "…"


def _their_message(endpoint: Endpoint, body: Any) -> str:
    """The service's own explanation, when its error response has one."""
    if endpoint.error_message and isinstance(body, (dict, list)):
        for value in values(body, endpoint.error_message):
            if isinstance(value, str) and value.strip():
                return _clean(value)
    return ""


def _retry_after(response: httpx.Response) -> Optional[int]:
    raw = response.headers.get("retry-after", "")
    return int(raw) if raw.isdigit() else None


def _failure(endpoint: Endpoint, response: httpx.Response, body: Any) -> ConnectorError:
    """What a non-2xx answer means, in words for the user."""
    name = endpoint.service
    status = response.status_code
    theirs = _their_message(endpoint, body)
    if 300 <= status < 400:
        where = response.headers.get("location", "")
        return ConnectorError(
            f"{name} redirected to {_clean(where) or 'another address'}. "
            "Save the address it redirects to instead.",
            status=502,
        )
    if status == 401:
        return ConnectorError(
            f"{name} refused the key. It may have expired or been revoked: "
            "make a new one and save it again.",
            status=502,
        )
    if status == 403:
        return ConnectorError(theirs or f"{name} says this key may not do that.", status=502)
    if status == 404:
        return ConnectorError(theirs or f"{name} could not find that.", status=502)
    if status == 413:
        return ConnectorError(f"That file is too large for {name}.", status=502)
    if status in (429, 503):
        wait = _retry_after(response)
        return ConnectorError(
            theirs or f"{name} is busy. Try again in a moment.", status=503, retry_after=wait
        )
    if status >= 500:
        return ConnectorError(f"{name} had a problem ({status}). Try again later.", status=502)
    return ConnectorError(theirs or f"{name} turned the request down ({status}).", status=502)


def _read(response: httpx.Response) -> bytes:
    chunks: list[bytes] = []
    total = 0
    for chunk in response.iter_bytes():
        total += len(chunk)
        if total > MAX_RESPONSE_BYTES:
            raise ConnectorError(f"{response.request.url.host} sent back too much", status=502)
        chunks.append(chunk)
    return b"".join(chunks)


def _check_json(endpoint: Endpoint, body: Any) -> None:
    """Refuse a body JSON can't hold: an earlier answer may have had NaN in it."""
    try:
        json.dumps(body, allow_nan=False)
    except ValueError:
        raise ConnectorError(
            f"There is a number in this that {endpoint.service} can't be sent", status=400
        ) from None


def send(
    client: httpx.Client,
    endpoint: Endpoint,
    method: str,
    path: str,
    *,
    query: Optional[dict[str, str]] = None,
    json_body: Any = None,
    fields: Optional[dict[str, str]] = None,
    files: Optional[dict[str, FilePart]] = None,
) -> Answer:
    """One request to ``endpoint``; raises ``ConnectorError`` unless it succeeds.

    ``path`` is already rendered: it starts with one ``/`` and every value in it
    is an escaped segment, so the URL stays under the address.
    """
    url = endpoint.address + path
    headers = {endpoint.header: f"{endpoint.prefix}{endpoint.key}"}
    opened = []
    deadline: Optional[_Deadline] = getattr(client, "deadline", None)
    too_slow = ConnectorError(f"{endpoint.service} did not answer in time", status=504)
    try:
        if deadline is not None and deadline.expired:
            raise too_slow
        kwargs: dict[str, Any] = {"params": query or None, "headers": headers}
        if files:
            parts = {}
            for name, part in files.items():
                handle = part.open()
                opened.append(handle)
                parts[name] = (part.filename, handle, part.mime)
            kwargs["files"] = parts
            kwargs["data"] = fields or {}
        elif fields is not None:
            # A multipart step with no file still goes as multipart.
            kwargs["files"] = {name: (None, value) for name, value in fields.items()}
        elif json_body is not None:
            _check_json(endpoint, json_body)
            kwargs["json"] = json_body
        if deadline is not None:
            kwargs["extensions"] = {"trace": deadline.trace}
        with client.stream(method, url, **kwargs) as response:
            raw = _read(response)
        # An answer that ends when its connection does looks complete when the
        # deadline cut it short.
        if deadline is not None and deadline.expired:
            raise too_slow
    except ConnectorError:
        raise
    except NotPublicError:
        raise ConnectorError(
            f"{endpoint.address} is on a private network now. Only an admin can set an "
            "address like that.",
            status=400,
        ) from None
    except httpx.TimeoutException:
        raise too_slow from None
    except (httpx.InvalidURL, UnicodeError):
        raise ConnectorError(f"{endpoint.address} is not a valid address", status=400) from None
    except httpx.HTTPError:
        if deadline is not None and deadline.expired:
            raise too_slow from None
        raise ConnectorError(
            f"Could not reach {endpoint.service} at {endpoint.address}", status=502
        ) from None
    finally:
        for handle in opened:
            handle.close()

    body: Any = None
    if raw:
        try:
            body = json.loads(raw)
        except (ValueError, RecursionError):  # not JSON, or nested past reading
            body = None
    if not 200 <= response.status_code < 300:
        error = _failure(endpoint, response, body)
        error.remote_status = response.status_code
        raise error
    return Answer(status=response.status_code, body=body)
