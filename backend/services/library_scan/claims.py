"""Per-book claims: which book's file and index something is working on (issue #657).

A replace upload swaps a book's file and resets its index, so it must never run
on a book a worker is reading at the same moment - an OCR worker resuming from a
page checkpoint would splice the new file's pages onto the old file's text and
then write the stale checkpoint back over the reset. Refusing every replace
while *any* background job ran was the old guard, and it made a batch of
replaces fail on the re-index the previous replace had just started.

A claim narrows that to the one book. The replace upload, the replace re-index
queue and the OCR worker each claim a book before touching it and release it
afterwards; whoever finds the book already claimed backs off.

Held in Valkey when it is available, so every worker sees the same claims, and
in-process otherwise, like the scan status. A claim in Valkey outlives a process
that dies holding it, so it expires after ``CLAIM_TTL_SECONDS`` and its holder
keeps renewing it for as long as it works on the book (issue #1190). It also
names its holder, so a process whose claim was taken over never renews or
releases somebody else's.
"""
import threading
import uuid
from typing import Any, Optional

from ...config import logger, valkey_client, valkey_errors

# Not "grimoire:book_claim:", which older versions wrote with a 24-hour expiry
# and nothing to say who held it: one of those left by a crash is ignored.
_CLAIM_PREFIX = "grimoire:book_lease:"
# How long a claim outlives a process that died holding it. Several renewals
# long, so a slow or briefly unreachable Valkey does not let a live one lapse.
CLAIM_TTL_SECONDS = 120
_RENEW_INTERVAL_SECONDS = 30

_claims: set[str] = set()
_claims_lock = threading.Lock()


class _Lease:
    """A claim this process holds in Valkey, renewed until it is released."""

    def __init__(self, client: Any, book_id: str) -> None:
        self._client = client
        self.key = _CLAIM_PREFIX + book_id
        self.token = uuid.uuid4().hex
        self._done = threading.Event()
        # Held across each renewal, so one in flight can't put the claim back
        # after ``release`` has deleted it.
        self._lock = threading.Lock()

    def take(self, force: bool) -> bool:
        """Claim the book, and keep the claim renewed. Raises Valkey's own errors."""
        if not self._client.set(self.key, self.token, nx=not force, ex=CLAIM_TTL_SECONDS):
            return False
        # A daemon thread, so it dies with the process and the claim lapses.
        threading.Thread(target=self._run, name="book-claim", daemon=True).start()
        return True

    def _run(self) -> None:
        while not self._done.wait(_RENEW_INTERVAL_SECONDS):
            try:
                self.renew()
            except Exception as e:  # noqa: BLE001 - try again next time, while it lasts
                logger.warning("Couldn't renew a book claim: %s", e)

    def _holder(self) -> Optional[str]:
        raw = self._client.get(self.key)
        return raw.decode() if isinstance(raw, bytes) else raw

    def renew(self) -> None:
        with self._lock:
            if self._done.is_set():
                return
            holder = self._holder()
            if holder == self.token:
                self._client.expire(self.key, CLAIM_TTL_SECONDS)
            elif holder is None:
                # Valkey lost it, by restarting for one. Take it again.
                self._client.set(self.key, self.token, nx=True, ex=CLAIM_TTL_SECONDS)
            else:
                self._done.set()

    def release(self) -> None:
        """Stop renewing, and drop the claim if it is still this one."""
        self._done.set()
        with self._lock:
            if self._holder() == self.token:
                self._client.delete(self.key)


# The claims this process holds in Valkey, by book id.
_leases: dict[str, _Lease] = {}


def claim_book(book_id: str, force: bool = False) -> bool:
    """Claim a book; False when someone else already holds it.

    ``force`` takes the claim regardless, for a caller that knows no worker is
    running and any existing claim must be left over from one that died.
    """
    if (client := valkey_client()) is not None:
        lease = _Lease(client, book_id)
        try:
            if not lease.take(force):
                return False
            with _claims_lock:
                _leases[book_id] = lease
            return True
        except valkey_errors() as e:
            logger.warning("Valkey set(claim) failed, using in-process claims: %s", e)
    with _claims_lock:
        if book_id in _claims and not force:
            return False
        _claims.add(book_id)
        return True


def is_claimed(book_id: str) -> bool:
    """Whether anything holds a claim on the book."""
    if (client := valkey_client()) is not None:
        try:
            return bool(client.exists(_CLAIM_PREFIX + book_id))
        except valkey_errors() as e:
            logger.warning("Valkey exists(claim) failed, using in-process claims: %s", e)
    with _claims_lock:
        return book_id in _claims


def release_book(book_id: str) -> None:
    """Drop a claim taken by ``claim_book``."""
    with _claims_lock:
        _claims.discard(book_id)
        lease = _leases.pop(book_id, None)
    if lease is not None:
        try:
            lease.release()
        except valkey_errors() as e:
            # No longer renewed, so it lapses by itself.
            logger.warning("Valkey delete(claim) failed, leaving it to expire: %s", e)
