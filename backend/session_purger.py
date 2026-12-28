"""Background thread that deletes what has expired: auth sessions, and wiki trash.

Every login writes an ``auth_sessions`` row, and revoking or expiring one only
marks it — nothing removes it. Without this the table grows for the life of the
install. Runs once at startup, then daily.

The same pass purges notes that have been in a campaign's trash for their 30
days, and forgets content packs whose folder was deleted by hand. Both used to
happen when somebody looked at the list, so that reading it wrote to the database.

Only one worker purges. The work is idempotent, so a double run would be
harmless, but there is no reason for every worker to issue the same DELETE, and
concurrent writers on SQLite serialise anyway. The lock is held for the life of
the process rather than per-pass: whichever worker wins at startup keeps the
job, and if that worker dies its file lock is released by the OS so a survivor
picks it up on the next restart.
"""

import datetime
import os
import threading
from typing import Optional

from .clock import utcnow_naive
from .config import logger
from .file_locks import FileLock

# Sessions stay in the table this long after they die, so a refresh token
# replayed shortly after logout is still recognisable as a reuse rather than
# looking like an unknown token. Matches purge_expired_sessions' own default.
RETAIN_DAYS = 7

_PURGE_INTERVAL_SECONDS = 24 * 60 * 60

_thread: Optional[threading.Thread] = None
_stop_event = threading.Event()
_lock: Optional[FileLock] = None


def _acquire_lock(data_path: str) -> bool:
    """Claim the purger role for this process. False if another worker has it."""
    global _lock

    lock = FileLock(os.path.join(data_path, ".session_purge.lock"))
    try:
        if not lock.acquire(blocking=False):
            return False
    except OSError as e:
        logger.warning(f"Session purger could not open its lock file: {e}")
        return False

    _lock = lock
    return True


def _release_lock() -> None:
    global _lock
    if _lock is None:
        return
    _lock.release()
    _lock = None


def _purge_once() -> None:
    from .config import SessionLocal
    from .services.campaigns.wiki_history import purge_expired_trash
    from .services.characters.packs import prune_removed_packs
    from .sessions import purge_expired_sessions

    for what, purge in (
        ("auth sessions", lambda db: purge_expired_sessions(db, retain_days=RETAIN_DAYS)),
        ("wiki trash", purge_expired_trash),
        ("content packs", prune_removed_packs),
    ):
        # A session each, so one failing keeps none of the others from running.
        db = SessionLocal()
        try:
            purge(db)
        except Exception as e:
            logger.error(f"Daily purge of {what} failed: {e}")
        finally:
            db.close()


def _run() -> None:
    # Once at startup, to clear whatever accumulated while the server was down.
    try:
        _purge_once()
    except Exception as e:
        logger.error(f"Session purge startup error: {e}")

    while not _stop_event.is_set():
        if _stop_event.wait(_PURGE_INTERVAL_SECONDS):
            break
        try:
            _purge_once()
        except Exception as e:
            # Never let a bad pass kill the thread — the next one may well work,
            # and an unpurged table is a slow leak rather than an outage.
            logger.error(f"Session purge error: {e}")


def start(data_path: str) -> None:
    """Start the purge thread in whichever worker claims the lock first."""
    global _thread

    if not _acquire_lock(data_path):
        logger.debug("Session purge running in another worker, skipping.")
        return

    _stop_event.clear()
    _thread = threading.Thread(target=_run, daemon=True, name="session-purger")
    _thread.start()
    logger.info(
        "Session purge enabled: daily, retaining dead sessions for %d day(s)", RETAIN_DAYS
    )


def stop() -> None:
    global _thread
    _stop_event.set()
    if _thread and _thread.is_alive():
        _thread.join(timeout=5)
    _thread = None
    _stop_event.clear()
    _release_lock()


def next_run_after(now: Optional[datetime.datetime] = None) -> datetime.datetime:
    """When the next purge is due. Exposed for tests and diagnostics."""
    base = now or utcnow_naive()
    return base + datetime.timedelta(seconds=_PURGE_INTERVAL_SECONDS)
