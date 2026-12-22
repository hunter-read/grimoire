"""HTTP fetching for add-ons, with an on-disk response cache.

Every outbound add-on request goes through here so the limits (timeout, size
cap, redirect cap) apply uniformly no matter what a definition asks for. Sources
publish whole catalogues, so responses are cached on disk for the manifest's
``cache_ttl`` — one fetch a day typically serves every lookup.

A declarative add-on definition's own data requests pass ``public_only``, which
sends them only to public addresses (see ``hosts``); index and catalogue
downloads from the admin's configured source may be local mirrors, so they do
not.
"""
import hashlib
import json
import logging
import os
import time
from functools import partial
from typing import TYPE_CHECKING, Any, Callable, Optional, Union

import httpx
# The function httpx's own Client reads proxies with; httpx is pinned
# (httpx==0.29.0 in backend/requirements.txt), so the private import is stable.
from httpx._utils import get_environment_proxies

from .. import config
from .constants import (
    ADDON_CACHE_DIR,
    DEFAULT_CACHE_TTL,
    HTTP_MAX_BYTES,
    HTTP_MAX_REDIRECTS,
    HTTP_TIMEOUT,
)
from .hosts import NotPublicError, PublicOnlyTransport

if TYPE_CHECKING:
    from .credentials import SourceCredentials

logger = logging.getLogger("grimoire.addons")


class AddonFetchError(Exception):
    """An add-on's source could not be fetched or parsed.

    Carries a message safe to show the user — the UI surfaces these directly so
    a dead source reads as "couldn't reach it", not a 500.
    """


class DownloadError(AddonFetchError):
    """A ``download`` that failed, and how, so each caller can word it its own way.

    ``reason`` is "status" (``status`` holds the code), "timeout", "network"
    (``detail`` holds httpx's message), "too_large", or "not_public" (``detail``
    holds the host, which resolved to a non-public address).
    """

    def __init__(self, reason: str, status: Optional[int] = None, detail: str = "") -> None:
        self.reason = reason
        self.status = status
        self.detail = detail
        super().__init__(self.describe("file"))

    def describe(self, what: str) -> str:
        """The failure as a sentence about downloading ``what``."""
        if self.reason == "status":
            return f"The {what} download returned HTTP {self.status}"
        if self.reason == "timeout":
            return f"The {what} download timed out"
        if self.reason == "too_large":
            return f"That {what} file is too large"
        if self.reason == "not_public":
            return f"The {what} address {self.detail} is not a public address"
        return f"Could not download the {what}: {self.detail}"


def _cache_path(url: str, public_only: bool = False) -> str:
    # A document fetched with ``public_only`` is kept apart from one fetched
    # without it, so a catalogue download from a local mirror is never served
    # to a definition's own request for the same URL.
    key = f"public_only {url}" if public_only else url
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
    return os.path.join(ADDON_CACHE_DIR, f"{digest}.json")


def read_cache(url: str, ttl: int, public_only: bool = False) -> Optional[Any]:
    """Return the cached document for ``url`` when still fresh, else None."""
    if ttl <= 0:
        return None
    path = _cache_path(url, public_only)
    try:
        age = time.time() - os.path.getmtime(path)
        if age > ttl:
            return None
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        # Missing, unreadable, or corrupt cache is simply a miss.
        return None


def write_cache(url: str, document: Any, public_only: bool = False) -> None:
    """Persist a fetched document.  Cache failures are never fatal."""
    path = _cache_path(url, public_only)
    try:
        os.makedirs(ADDON_CACHE_DIR, exist_ok=True)
        # Write-then-rename so a crash mid-write cannot leave a truncated file
        # that later reads as corrupt.
        tmp = f"{path}.tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(document, fh)
        os.replace(tmp, path)
    except (OSError, TypeError, ValueError) as exc:
        logger.warning("Add-on cache write failed for %s: %s", url, exc)


def clear_cache(url: Optional[str] = None) -> None:
    """Drop one cached response, or the whole cache."""
    try:
        if url is not None:
            for public_only in (False, True):
                try:
                    os.unlink(_cache_path(url, public_only))
                except FileNotFoundError:
                    pass
            return
        for name in os.listdir(ADDON_CACHE_DIR):
            if name.endswith(".json"):
                os.unlink(os.path.join(ADDON_CACHE_DIR, name))
    except OSError:
        pass


def _user_agent(template: str) -> str:
    if not template:
        return f"Grimoire/{config.VERSION}"
    return template.replace("{version}", config.VERSION)


def _network_transport(proxy: Optional[str] = None) -> httpx.BaseTransport:
    """The transport that does the network I/O, direct or through ``proxy``."""
    return httpx.HTTPTransport(proxy=proxy)


def _public_only_transports() -> tuple[
    httpx.BaseTransport, dict[str, Union[httpx.BaseTransport, None]]
]:
    """The direct transport and per-proxy mounts for a ``public_only`` client.

    The proxies are the ones httpx itself reads from the environment
    (``HTTP(S)_PROXY``, ``ALL_PROXY``, ``NO_PROXY``), mounted the way httpx
    mounts them, so a request goes through a proxy exactly when it would have
    without ``public_only``.
    """
    mounts: dict[str, Union[httpx.BaseTransport, None]] = {}
    for pattern, proxy in get_environment_proxies().items():
        mounts[pattern] = (
            PublicOnlyTransport(partial(_network_transport, proxy), proxied=True)
            if proxy
            else None
        )
    return PublicOnlyTransport(_network_transport), mounts


def public_only_options() -> dict[str, Any]:
    """httpx client options that send every request only to public addresses.

    The direct transport and the environment's proxies, each through a
    ``PublicOnlyTransport``. ``trust_env=False`` keeps httpx's other
    environment settings (such as .netrc credentials) out of these requests.
    """
    transport, mounts = _public_only_transports()
    return {"transport": transport, "mounts": mounts, "trust_env": False}


def open_client(
    *,
    timeout: float = HTTP_TIMEOUT,
    headers: Optional[dict[str, str]] = None,
    credentials: Optional["SourceCredentials"] = None,
    public_only: bool = False,
) -> httpx.Client:
    """An httpx client with the shared redirect limits, for catalogue downloads.

    ``credentials`` attaches a private source's token to each request that falls
    inside that source - re-checked on every redirect hop, so a redirect out of
    the source never carries it (see ``credentials.SourceCredentials.apply``).
    ``public_only`` refuses, on every hop, a host that resolves to a loopback,
    private, link-local or other non-public address, and connects to the
    address it checked (see ``hosts.PublicOnlyTransport``).
    """
    hooks = {"request": [credentials.apply]} if credentials else {}
    options: dict[str, Any] = {}
    if public_only:
        options = public_only_options()
    return httpx.Client(
        timeout=timeout,
        follow_redirects=True,
        max_redirects=HTTP_MAX_REDIRECTS,
        headers=headers or {"User-Agent": f"Grimoire/{config.VERSION}"},
        event_hooks=hooks,
        **options,
    )


def download(
    url: str,
    *,
    max_bytes: Optional[int] = None,
    timeout: float = HTTP_TIMEOUT,
    headers: Optional[dict[str, str]] = None,
    credentials: Optional["SourceCredentials"] = None,
    public_only: bool = False,
) -> bytes:
    """GET ``url`` and return its body, reading no more than ``max_bytes`` of it.

    The body is streamed and counted as it arrives, so a response with no
    Content-Length (or a wrong one) stops one chunk past the limit rather than
    being read whole first. ``max_bytes`` is capped at ``HTTP_MAX_BYTES``.
    Raises ``DownloadError``.
    """
    limit = HTTP_MAX_BYTES if max_bytes is None else min(max_bytes, HTTP_MAX_BYTES)
    try:
        with open_client(
            timeout=timeout, headers=headers, credentials=credentials, public_only=public_only
        ) as client:
            with client.stream("GET", url) as response:
                if response.status_code != 200:
                    raise DownloadError("status", status=response.status_code)

                # Trust the declared length when present, but still count bytes:
                # a lying or absent Content-Length must not let us read forever.
                declared = response.headers.get("content-length")
                if declared and declared.isdigit() and int(declared) > limit:
                    raise DownloadError("too_large")

                chunks: list[bytes] = []
                total = 0
                for chunk in response.iter_bytes():
                    total += len(chunk)
                    if total > limit:
                        raise DownloadError("too_large")
                    chunks.append(chunk)
    except NotPublicError as exc:
        logger.info("Add-on request refused: %s", exc)
        raise DownloadError("not_public", detail=exc.host) from exc
    except httpx.TimeoutException as exc:
        raise DownloadError("timeout") from exc
    except httpx.HTTPError as exc:
        raise DownloadError("network", detail=str(exc)) from exc
    return b"".join(chunks)


def download_file(
    url: str,
    *,
    what: str,
    error: Callable[[str], Exception],
    max_bytes: Optional[int] = None,
    timeout: float = HTTP_TIMEOUT,
    credentials: Optional["SourceCredentials"] = None,
) -> bytes:
    """``download``, with a failure raised as ``error`` and worded about ``what``.

    For the catalogue installers (sheets, packs, themes, wiki templates, add-on
    files), which each have their own error type but say the same things.
    """
    try:
        return download(url, max_bytes=max_bytes, timeout=timeout, credentials=credentials)
    except DownloadError as exc:
        raise error(exc.describe(what)) from exc


def fetch_json(
    url: str,
    user_agent: str = "",
    timeout: int = HTTP_TIMEOUT,
    credentials: Optional["SourceCredentials"] = None,
    public_only: bool = False,
) -> Any:
    """GET ``url`` and parse JSON, enforcing the shared network limits.

    Raises ``AddonFetchError`` with a user-facing message on any failure.
    """
    headers = {"User-Agent": _user_agent(user_agent), "Accept": "application/json"}
    try:
        body = download(
            url, timeout=timeout, headers=headers, credentials=credentials, public_only=public_only
        )
    except DownloadError as exc:
        raise AddonFetchError(_source_message(exc)) from exc

    try:
        return json.loads(body)
    except (ValueError, RecursionError):
        # If strict JSON decoding fails, attempt parsing as YAML for index sources
        # (e.g. index.yaml) before raising a fetch error.
        try:
            from ..services import untrusted_yaml

            parsed = untrusted_yaml.safe_load(body)
            if isinstance(parsed, (dict, list)):
                return parsed
        except Exception:
            pass
        raise AddonFetchError("source did not return valid JSON or YAML")


def is_not_found(exc: BaseException) -> bool:
    """Whether a fetch failed because the source answered 404.

    For a catalogue kept beside others in one repository: a source that has no
    such directory yet holds nothing of that kind, which is not a failure.
    """
    cause = exc.__cause__
    return isinstance(cause, DownloadError) and cause.reason == "status" and cause.status == 404


def _source_message(exc: DownloadError) -> str:
    """``fetch_json``'s wording: the thing fetched is an add-on's source."""
    if exc.reason == "status":
        return f"source returned HTTP {exc.status}"
    if exc.reason == "timeout":
        return "source timed out"
    if exc.reason == "too_large":
        return "source response is too large"
    if exc.reason == "not_public":
        return f"source address {exc.detail} is not a public address"
    return f"could not reach source: {exc.detail}"


def fetch_document(
    url: str,
    user_agent: str = "",
    cache_ttl: int = DEFAULT_CACHE_TTL,
    force: bool = False,
    timeout: int = HTTP_TIMEOUT,
    credentials: Optional["SourceCredentials"] = None,
    public_only: bool = False,
) -> Any:
    """Fetch ``url``, serving from the disk cache while it is fresh.

    ``timeout`` lets a caller fetching a small file fail faster than the
    catalogue-sized default. ``credentials`` is for catalogue sources only -
    a scraper's requests to its target site never pass it. ``public_only`` is
    for an add-on definition's own requests (see ``open_client``).
    """
    if not force:
        cached = read_cache(url, cache_ttl, public_only)
        # Early return on cache hit to avoid redundant network round trips
        if cached is not None:
            logger.debug("Add-on cache hit for %s", url)
            return cached

    logger.debug("Add-on fetching %s", url)
    document = fetch_json(
        url,
        user_agent=user_agent,
        timeout=timeout,
        credentials=credentials,
        public_only=public_only,
    )
    if cache_ttl > 0:
        write_cache(url, document, public_only)
    return document
