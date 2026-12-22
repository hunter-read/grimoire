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
"""
import json
import re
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
#: A response is a JSON answer, never a download: anything bigger is refused.
MAX_RESPONSE_BYTES = 5 * 1024 * 1024
MAX_MESSAGE_LENGTH = 300
_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")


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

    @property
    def link_base(self) -> str:
        return self.public_address or self.address


@dataclass
class Answer:
    status: int
    body: Any


def open_client(endpoint: Endpoint) -> httpx.Client:
    options = public_only_options() if endpoint.public_only else {}
    return httpx.Client(
        timeout=httpx.Timeout(READ_TIMEOUT, connect=CONNECT_TIMEOUT),
        follow_redirects=False,
        headers={"User-Agent": f"Grimoire/{config.VERSION}", "Accept": "application/json"},
        **options,
    )


def _clean(text: str) -> str:
    text = _CONTROL.sub(" ", text).strip()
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
    try:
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
            kwargs["json"] = json_body
        with client.stream(method, url, **kwargs) as response:
            raw = _read(response)
    except ConnectorError:
        raise
    except NotPublicError:
        raise ConnectorError(
            f"{endpoint.address} is on a private network now. Only an admin can set an "
            "address like that.",
            status=400,
        ) from None
    except httpx.TimeoutException:
        raise ConnectorError(f"{endpoint.service} did not answer in time", status=504) from None
    except httpx.HTTPError:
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
        except ValueError:
            body = None
    if not 200 <= response.status_code < 300:
        error = _failure(endpoint, response, body)
        error.remote_status = response.status_code
        raise error
    return Answer(status=response.status_code, body=body)
