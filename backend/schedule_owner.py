"""Which worker runs the scheduled rescans and backups.

Exactly one, whatever ``WORKERS`` is. Each scheduler is a thread in one
process, and an admin's change to a schedule reaches whichever worker serves
the request. When that worker started a scheduler of its own, the old one kept
running in the worker that had it, and turning the schedule off stopped only
the new one.

So the role goes with a file lock held for the life of the process, as the
session purger's is (see ``session_purger``). Every worker runs a small
follower thread. With several workers, the one holding the lock re-reads both
schedules every ``POLL_SECONDS`` and brings its scheduler threads in line, and
the others only try for the lock, which is how a survivor takes over from a
worker that died. ``scheduler.apply`` and ``backup_scheduler.apply`` change
nothing outside the owner, so a settings change served by another worker takes
effect at the owner's next look, a few seconds later. With one worker every
change is saved in the owner, which applies it at once, so once the role is
claimed, and both schedules applied, the follower sleeps until shutdown.
"""
import multiprocessing
import os
import threading
from typing import Callable, Optional

from sqlalchemy.orm import Session

from .config import logger
from .file_locks import FileLock

# How often each worker looks: the owner at the schedules, the rest at the lock.
POLL_SECONDS = 10.0

LOCK_NAME = ".schedulers.lock"

_lock: Optional[FileLock] = None
_thread: Optional[threading.Thread] = None
_stop: Optional[threading.Event] = None
_poke = threading.Event()
# The last error each schedule's look raised, so one that repeats on every
# look is logged once rather than every few seconds.
_errors: dict[str, str] = {}


def owns() -> bool:
    """Whether this process runs the schedulers."""
    return _lock is not None


def _claim(data_path: str) -> bool:
    """Take the role if no other worker has it. True when this process holds it."""
    global _lock
    if _lock is not None:
        return True
    lock = FileLock(os.path.join(data_path, LOCK_NAME))
    try:
        if not lock.acquire(blocking=False):
            return False
    except OSError as e:
        logger.warning("Scheduler could not open its lock file: %s", e)
        return False
    _lock = lock
    logger.info("This worker runs the scheduled rescans and backups")
    return True


def sync(data_path: str, session_factory: Callable[[], Session]) -> None:
    """One look: claim the role if it is free, then apply both schedules if held."""
    from . import backup_scheduler, scheduler

    if not _claim(data_path):
        return
    db = session_factory()
    try:
        # Each on its own, so a setting one cannot read leaves the other running.
        for name, apply in (("rescan", scheduler.apply), ("backup", backup_scheduler.apply)):
            try:
                apply(db)
            except Exception as e:  # noqa: BLE001 - a bad read must not end the thread
                db.rollback()
                if _errors.get(name) != str(e):
                    logger.error("Could not apply the %s schedule: %s", name, e)
                _errors[name] = str(e)
            else:
                _errors.pop(name, None)
    finally:
        db.close()


def _follow(data_path: str, session_factory: Callable[[], Session], stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            sync(data_path, session_factory)
        except Exception as e:  # noqa: BLE001 - a bad read must not end the thread
            logger.error("Scheduler settings error: %s", e)
        _poke.wait(None if _alone() else POLL_SECONDS)
        _poke.clear()


def _alone() -> bool:
    """Whether this owner can stop looking: every change reaches it directly.

    uvicorn runs a single worker in its own process and starts several as
    child processes, so a process with no parent is the only worker whatever
    ``WORKERS`` says. It keeps looking until it owns the role and its last
    look worked, so a startup it could not read is tried again.
    """
    return owns() and not _errors and multiprocessing.parent_process() is None


def start(data_path: str, session_factory: Callable[[], Session]) -> None:
    """Start following the schedules in this worker. Called once, at startup."""
    global _thread, _stop
    stop()
    _stop = threading.Event()
    _thread = threading.Thread(
        target=_follow,
        args=(data_path, session_factory, _stop),
        daemon=True,
        name="grimoire-schedule-owner",
    )
    _thread.start()


def stop(timeout: float = 1.0) -> None:
    """Stop following, stop this worker's schedulers, and give up the role.

    Waits up to ``timeout`` for each thread, short by default: at shutdown a
    scan or backup in progress is not waited for. Its stop flag is set, and
    the threads are daemons, so they go with the process.
    """
    global _thread, _stop, _lock
    from . import backup_scheduler, scheduler

    if _stop is not None:
        _stop.set()
        _poke.set()
    if _thread is not None and _thread.is_alive():
        _thread.join(timeout=timeout)
    _thread = None
    _stop = None
    if _lock is not None:
        scheduler.stop(timeout)
        backup_scheduler.stop(timeout)
        _lock.release()
        _lock = None
