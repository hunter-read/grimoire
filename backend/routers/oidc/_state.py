"""Shared state for the OIDC login flow — OAuth state store and JWKS cache.

Both pieces of state are per-flow rather than per-process, but the original
implementation kept them in module-level dicts. That only works for a single
replica: when run with more than one worker, an authorization callback can
land on a different process than the one that started the flow, and the
``state`` lookup misses.

Each store therefore has two implementations behind a small interface — one
backed by Valkey (shared across replicas/workers) and an in-memory fallback
that preserves the previous behavior for Valkey-less installs. The factories at
the bottom pick a backend based on Valkey availability, mirroring how the page
image cache degrades to disk in ``config/valkey.py``.
"""
import json
import logging
import time
from typing import Any, Optional, Protocol

from ...config import valkey_client


logger = logging.getLogger("grimoire.oidc")


# The authorization flow is short-lived; 10 minutes is generous for a user
# completing a login at the IdP.
_STATE_TTL = 600  # seconds
# Every visit to /openid/login stores a state entry before the user has proved
# anything, so the in-memory store keeps at most this many and drops the
# oldest past it. Far more sign-ins than one instance has in flight at once.
_STATE_MAX = 5000
# Matches the previous in-process JWKS cache window.
_JWKS_TTL = 600  # seconds

_STATE_PREFIX = "oidc:state:"
_JWKS_PREFIX = "oidc:jwks:"


class StateStore(Protocol):
    """Single-use store for the per-flow OAuth state payload."""

    def put(self, state: str, payload: dict, ttl: int = _STATE_TTL) -> None: ...

    def get(self, state: str) -> Optional[dict]: ...

    def pop(self, state: str) -> Optional[dict]: ...


class JWKSCache(Protocol):
    """TTL cache for an identity provider's signing keys."""

    def get(self, jwks_uri: str) -> Optional[dict]: ...

    def set(self, jwks_uri: str, keys: dict) -> None: ...


# ---------------------------------------------------------------------------
# In-memory implementations
# ---------------------------------------------------------------------------


class MemoryStateStore:
    """Process-local state store. Entries expire after their ``ttl``."""

    def __init__(self) -> None:
        self._d: dict[str, dict] = {}

    def put(self, state: str, payload: dict, ttl: int = _STATE_TTL) -> None:
        payload["_ts"] = time.time()
        payload["_ttl"] = ttl
        self._d[state] = payload
        self._gc()
        # Insertion order is age order, so the first keys are the oldest.
        while len(self._d) > _STATE_MAX:
            self._d.pop(next(iter(self._d)))

    def get(self, state: str) -> Optional[dict]:
        """The payload, left in place."""
        self._gc()
        return self._d.get(state)

    def pop(self, state: str) -> Optional[dict]:
        self._gc()
        return self._d.pop(state, None)

    def _gc(self) -> None:
        now = time.time()
        for k, v in list(self._d.items()):
            if v.get("_ts", 0) + v.get("_ttl", _STATE_TTL) < now:
                self._d.pop(k, None)


class MemoryJWKSCache:
    """Process-local JWKS cache keyed by jwks_uri."""

    def __init__(self) -> None:
        self._d: dict[str, tuple[float, dict]] = {}

    def get(self, jwks_uri: str) -> Optional[dict]:
        cached = self._d.get(jwks_uri)
        if cached and (time.time() - cached[0]) < _JWKS_TTL:
            return cached[1]
        return None

    def set(self, jwks_uri: str, keys: dict) -> None:
        self._d[jwks_uri] = (time.time(), keys)

    def clear(self) -> None:
        self._d.clear()


# ---------------------------------------------------------------------------
# Valkey-backed implementations
# ---------------------------------------------------------------------------


class ValkeyStateStore:
    """State store shared across replicas via Valkey.

    Valkey's own key expiry handles the TTL, and ``GETDEL`` makes the pop
    single-use even when two callbacks race. A Valkey error on ``put`` is fatal
    to that login attempt (the callback would find no state), so it propagates
    rather than silently succeeding — unlike the page cache, this is correctness
    state, not an optimisation.
    """

    def __init__(self, client: object) -> None:
        self._client = client

    def put(self, state: str, payload: dict, ttl: int = _STATE_TTL) -> None:
        payload["_ts"] = time.time()
        self._client.set(  # type: ignore[attr-defined]
            f"{_STATE_PREFIX}{state}", json.dumps(payload), ex=ttl
        )

    def get(self, state: str) -> Optional[dict]:
        """The payload, left in place."""
        return self._decode(self._client.get(f"{_STATE_PREFIX}{state}"))  # type: ignore[attr-defined]

    def pop(self, state: str) -> Optional[dict]:
        key = f"{_STATE_PREFIX}{state}"
        try:
            raw = self._client.getdel(key)  # type: ignore[attr-defined]
        except Exception:
            # GETDEL needs Valkey/Redis 6.2+. Fall back to GET + DELETE: of two
            # pops at once, only the one whose DELETE removed it gets it.
            raw = self._client.get(key)  # type: ignore[attr-defined]
            if raw is not None and not self._client.delete(key):  # type: ignore[attr-defined]
                raw = None
        return self._decode(raw)

    @staticmethod
    def _decode(raw: Any) -> Optional[dict]:
        if raw is None:
            return None
        try:
            payload = json.loads(raw)
        except (TypeError, ValueError) as e:
            logger.warning("OIDC state payload could not be decoded: %s", e)
            return None
        return payload if isinstance(payload, dict) else None


class ValkeyJWKSCache:
    """JWKS cache shared across replicas via Valkey.

    Unlike the state store this *is* an optimisation — a miss just refetches
    from the IdP — so Valkey errors are logged and treated as a cache miss.
    """

    def __init__(self, client: object) -> None:
        self._client = client

    def get(self, jwks_uri: str) -> Optional[dict]:
        try:
            raw = self._client.get(f"{_JWKS_PREFIX}{jwks_uri}")  # type: ignore[attr-defined]
        except Exception as e:
            logger.warning("Valkey JWKS cache read failed: %s", e)
            return None
        if raw is None:
            return None
        try:
            keys = json.loads(raw)
        except (TypeError, ValueError):
            return None
        return keys if isinstance(keys, dict) else None

    def set(self, jwks_uri: str, keys: dict) -> None:
        try:
            self._client.set(  # type: ignore[attr-defined]
                f"{_JWKS_PREFIX}{jwks_uri}", json.dumps(keys), ex=_JWKS_TTL
            )
        except Exception as e:
            logger.warning("Valkey JWKS cache write failed: %s", e)


# ---------------------------------------------------------------------------
# Backend selection
# ---------------------------------------------------------------------------


def make_state_store(client: object = None) -> StateStore:
    """Return the Valkey-backed store when Valkey is configured, else in-memory."""
    client = client if client is not None else valkey_client()
    if client is None:
        return MemoryStateStore()
    logger.info("OIDC login state is shared through Valkey")
    return ValkeyStateStore(client)


def make_jwks_cache(client: object = None) -> JWKSCache:
    """Return the Valkey-backed JWKS cache when configured, else in-memory."""
    client = client if client is not None else valkey_client()
    if client is None:
        return MemoryJWKSCache()
    return ValkeyJWKSCache(client)


class _LazyStateStore:
    """Chooses its backend on first use, not at import.

    Valkey is connected by config.startup(), after this module is imported, so
    choosing at import would always pick the in-memory store and break OIDC
    logins that land on a different worker than the one that started them.
    """

    def __init__(self) -> None:
        self._store: Optional[StateStore] = None

    def _backend(self) -> StateStore:
        if self._store is None:
            self._store = make_state_store()
        return self._store

    def put(self, state: str, payload: dict, ttl: int = _STATE_TTL) -> None:
        self._backend().put(state, payload, ttl)

    def get(self, state: str) -> Optional[dict]:
        return self._backend().get(state)

    def pop(self, state: str) -> Optional[dict]:
        return self._backend().pop(state)


class _LazyJWKSCache:
    """The JWKS counterpart of _LazyStateStore."""

    def __init__(self) -> None:
        self._cache: Optional[JWKSCache] = None

    def _backend(self) -> JWKSCache:
        if self._cache is None:
            self._cache = make_jwks_cache()
        return self._cache

    def get(self, jwks_uri: str) -> Optional[dict]:
        return self._backend().get(jwks_uri)

    def set(self, jwks_uri: str, keys: dict) -> None:
        self._backend().set(jwks_uri, keys)


_state_store: StateStore = _LazyStateStore()
_jwks_cache: JWKSCache = _LazyJWKSCache()
