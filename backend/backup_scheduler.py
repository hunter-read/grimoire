"""Background scheduler for periodic backups (issue #338).

Mirrors `scheduler.py`, which drives library rescans: 'hourly' fires every
3600 s from start, while 'daily' and 'weekly' target the next wall-clock UTC
occurrence of the configured time so the backup lands at the same hour
regardless of when the server was last restarted.

Kept separate from the rescan scheduler rather than folded into it: the two
have independent schedules, and a user who wants hourly backups but weekly
rescans (or vice versa) should not have to choose.
"""
import threading
from typing import Optional

from sqlalchemy.orm import Session

from .config import logger
from .scheduler import _seconds_until_next
from .services import backup as backup_service_module

_thread: Optional[threading.Thread] = None
# The running thread's own stop flag, never cleared - see scheduler._stop
# (issue #786).
_stop: Optional[threading.Event] = None

# The schedule the running thread follows, or None - see scheduler._running.
_running: Optional[tuple] = None

# Held for the whole of apply() - see scheduler._apply_lock.
_apply_lock = threading.Lock()

# How long stop() waits for the thread; a backup in progress may take longer.
JOIN_TIMEOUT = 5.0

_DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def _run(
    schedule: str, hour: int, minute: int, weekday: Optional[int], stop_event: threading.Event
) -> None:
    from .config import SessionLocal

    while not stop_event.is_set():
        secs = 3600.0 if schedule == "hourly" else _seconds_until_next(hour, minute, weekday)

        if stop_event.wait(secs):
            break  # stop() was called

        logger.info("Scheduled backup starting…")
        db = SessionLocal()
        try:
            record = backup_service_module.create_backup(db, trigger="scheduled")
            logger.info(f"Scheduled backup complete: {record.filename}")
        except Exception as e:
            # A failed backup must not kill the thread — the next run should
            # still get its chance (a full disk today may be fine tomorrow).
            logger.error(f"Scheduled backup error: {e}")
        finally:
            db.close()


def start(schedule: str, hour: int, minute: int, weekday: int) -> None:
    """Start (or restart) the background backup thread."""
    global _thread, _stop
    stop()
    _stop = threading.Event()
    _wd = weekday if schedule == "weekly" else None
    _thread = threading.Thread(
        target=_run,
        args=(schedule, hour, minute, _wd, _stop),
        daemon=True,
        name="grimoire-backup-scheduler",
    )
    _thread.start()
    if schedule == "hourly":
        logger.info("Scheduled backups enabled: every hour")
    elif schedule == "weekly":
        logger.info(
            f"Scheduled backups enabled: weekly on {_DAYS[weekday]} "
            f"at {hour:02d}:{minute:02d} UTC"
        )
    else:
        logger.info(f"Scheduled backups enabled: daily at {hour:02d}:{minute:02d} UTC")


def stop(timeout: float = JOIN_TIMEOUT) -> None:
    """Stop the background backup thread if one is running.

    A thread still writing a backup after ``timeout`` finishes it and exits;
    its stop flag stays set, so it cannot carry on.
    """
    global _thread, _stop, _running
    if _stop is not None:
        _stop.set()
    if _thread and _thread.is_alive():
        _thread.join(timeout=timeout)
        if _thread.is_alive():
            logger.info("Scheduled backup still running; it will stop when it finishes")
    _thread = None
    _stop = None
    _running = None


def apply(db: Session) -> None:
    """Read backup settings from the DB and start/stop the scheduler.

    Called by the worker that runs the schedulers (see ``schedule_owner``) every
    few seconds, and after backup settings are updated. Does nothing in any
    other worker, and nothing when the schedule is the one already running.
    """
    global _running
    from . import schedule_owner

    if not schedule_owner.owns():
        return
    with _apply_lock:
        config = backup_service_module.backup_settings(db)
        wanted = (
            None
            if config.schedule == "off"
            else (config.schedule, config.hour, config.minute, config.weekday)
        )
        if wanted == _running and (
            wanted is None or (_thread is not None and _thread.is_alive())
        ):
            return
        if wanted is None:
            stop()
        else:
            start(*wanted)
        _running = wanted
