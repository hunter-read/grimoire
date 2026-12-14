"""Scheduled rescans and backups run in exactly one worker (see schedule_owner).

The role is a file lock held for the life of the process. A second worker is
stood in for by a second open of the same lock file: ``flock`` locks belong to
the open file, so two opens in one process exclude each other as two processes
would.
"""
import os
import threading
from unittest.mock import patch

import pytest

from backend import backup_scheduler, schedule_owner, scheduler
from backend.config import SessionLocal
from backend.file_locks import FileLock

@pytest.fixture(autouse=True)
def _no_owner():
    """Each test starts with no owner and no schedulers, and leaves none."""
    schedule_owner.stop()
    scheduler.stop()
    backup_scheduler.stop()
    yield
    schedule_owner.stop()
    scheduler.stop()
    backup_scheduler.stop()


@pytest.fixture
def data_dir(tmp_path):
    return str(tmp_path)


def _threads(name: str) -> list:
    return [t for t in threading.enumerate() if t.name == name and t.is_alive()]


def _rescan(client, headers, **schedule):
    body = {f"rescan_schedule_{k}": v for k, v in schedule.items()}
    resp = client.patch("/api/settings", json=body, headers=headers)
    assert resp.status_code == 200, resp.text


def _backups(client, headers, **schedule):
    body = {
        ("backup_schedule" if k == "schedule" else f"backup_schedule_{k}"): v
        for k, v in schedule.items()
    }
    resp = client.put("/api/backups/settings", json=body, headers=headers)
    assert resp.status_code == 200, resp.text


@pytest.fixture
def schedules_off(client, admin_headers):
    yield
    _rescan(client, admin_headers, enabled=False)
    _backups(client, admin_headers, schedule="off")


class TestTheRole:
    def test_a_worker_without_the_lock_runs_no_scheduler(
        self, client, admin_headers, data_dir, schedules_off
    ):
        _rescan(client, admin_headers, enabled=True, interval="daily", hour=3, minute=0)
        other = FileLock(os.path.join(data_dir, schedule_owner.LOCK_NAME))
        assert other.acquire(blocking=False)
        try:
            schedule_owner.sync(data_dir, SessionLocal)
            assert not schedule_owner.owns()
            assert _threads("grimoire-scheduler") == []
        finally:
            other.release()

        # The worker that had it is gone: the next look takes the role over.
        schedule_owner.sync(data_dir, SessionLocal)
        assert schedule_owner.owns()
        assert len(_threads("grimoire-scheduler")) == 1

    def test_an_unchanged_schedule_is_not_restarted(
        self, client, admin_headers, data_dir, schedules_off
    ):
        _rescan(client, admin_headers, enabled=True, interval="hourly")
        _backups(client, admin_headers, schedule="hourly")
        schedule_owner.sync(data_dir, SessionLocal)
        rescans, backups = scheduler._thread, backup_scheduler._thread
        assert rescans is not None and backups is not None
        schedule_owner.sync(data_dir, SessionLocal)
        assert scheduler._thread is rescans
        assert backup_scheduler._thread is backups

    def test_stop_gives_the_role_up(self, client, admin_headers, data_dir, schedules_off):
        _backups(client, admin_headers, schedule="daily", hour=4)
        schedule_owner.sync(data_dir, SessionLocal)
        assert len(_threads("grimoire-backup-scheduler")) == 1
        schedule_owner.stop()
        assert not schedule_owner.owns()
        assert _threads("grimoire-backup-scheduler") == []
        other = FileLock(os.path.join(data_dir, schedule_owner.LOCK_NAME))
        assert other.acquire(blocking=False)
        other.release()


class TestAChangeFromAnotherWorker:
    """A worker that does not own the schedulers saves a change; the owner follows it."""

    def _saved_elsewhere(self, save):
        with patch.object(schedule_owner, "owns", return_value=False):
            save()

    def test_rescan_schedule_changed_then_turned_off(
        self, client, admin_headers, data_dir, schedules_off
    ):
        _rescan(client, admin_headers, enabled=True, interval="daily", hour=2, minute=0)
        schedule_owner.sync(data_dir, SessionLocal)
        [first] = _threads("grimoire-scheduler")

        self._saved_elsewhere(
            lambda: _rescan(
                client, admin_headers, enabled=True, interval="weekly", hour=5, weekday=2
            )
        )
        # Saving in that worker started nothing there.
        assert _threads("grimoire-scheduler") == [first]

        schedule_owner.sync(data_dir, SessionLocal)
        assert len(_threads("grimoire-scheduler")) == 1
        assert first not in _threads("grimoire-scheduler")
        assert scheduler._running == ("weekly", 5, 0, 2, False)

        self._saved_elsewhere(lambda: _rescan(client, admin_headers, enabled=False))
        schedule_owner.sync(data_dir, SessionLocal)
        assert _threads("grimoire-scheduler") == []

    def test_backup_schedule_changed_then_turned_off(
        self, client, admin_headers, data_dir, schedules_off
    ):
        _backups(client, admin_headers, schedule="daily", hour=1)
        schedule_owner.sync(data_dir, SessionLocal)
        [first] = _threads("grimoire-backup-scheduler")

        self._saved_elsewhere(
            lambda: _backups(client, admin_headers, schedule="weekly", hour=6, weekday=4)
        )
        assert _threads("grimoire-backup-scheduler") == [first]

        schedule_owner.sync(data_dir, SessionLocal)
        assert len(_threads("grimoire-backup-scheduler")) == 1
        assert first not in _threads("grimoire-backup-scheduler")
        assert backup_scheduler._running == ("weekly", 6, 0, 4)

        self._saved_elsewhere(lambda: _backups(client, admin_headers, schedule="off"))
        schedule_owner.sync(data_dir, SessionLocal)
        assert _threads("grimoire-backup-scheduler") == []


class TestTwoAppliesAtOnce:
    def test_leave_one_scheduler_while_the_old_one_finishes_a_scan(
        self, client, admin_headers, data_dir, schedules_off, monkeypatch
    ):
        """The follower and a settings save in the owner can apply at the same time."""
        from backend.services.library_scan import runner

        scanning, release = threading.Event(), threading.Event()

        def long_scan():
            scanning.set()
            release.wait(10)

        monkeypatch.setattr(runner, "run_rescan_sync", long_scan)
        monkeypatch.setattr(scheduler, "_seconds_until_next", lambda *_a: 0.01)
        monkeypatch.setattr(scheduler, "JOIN_TIMEOUT", 0.3)
        monkeypatch.setattr(schedule_owner, "_lock", object())

        _rescan(client, admin_headers, enabled=True, interval="daily", hour=1, minute=0)
        [old] = _threads("grimoire-scheduler")
        assert scanning.wait(5)

        with patch.object(schedule_owner, "owns", return_value=False):
            _rescan(client, admin_headers, enabled=True, interval="daily", hour=7, minute=0)

        def apply():
            db = SessionLocal()
            try:
                scheduler.apply(db)
            finally:
                db.close()

        applies = [threading.Thread(target=apply) for _ in range(2)]
        for t in applies:
            t.start()
        for t in applies:
            t.join(10)
        try:
            # The old thread is still in its scan; beside it, exactly one new one.
            assert len([t for t in _threads("grimoire-scheduler") if t is not old]) == 1
            assert scheduler._running[:3] == ("daily", 7, 0)
        finally:
            release.set()
        scheduler.stop()
        old.join(5)
        assert _threads("grimoire-scheduler") == []


class TestALookThatFails:
    def test_the_other_schedule_still_applies_and_the_error_is_logged_once(
        self, client, admin_headers, data_dir, schedules_off, monkeypatch, caplog
    ):
        _backups(client, admin_headers, schedule="daily", hour=2)

        def broken(db):
            raise ValueError("invalid literal for int(): 'two'")

        monkeypatch.setattr(scheduler, "apply", broken)
        with caplog.at_level("ERROR", logger="grimoire"):
            schedule_owner.sync(data_dir, SessionLocal)
            schedule_owner.sync(data_dir, SessionLocal)
        assert len(_threads("grimoire-backup-scheduler")) == 1
        logged = [r for r in caplog.records if "rescan schedule" in r.getMessage()]
        assert len(logged) == 1

        monkeypatch.undo()
        schedule_owner.sync(data_dir, SessionLocal)
        assert schedule_owner._errors == {}


class TestTheFollower:
    def test_follows_until_stopped(self, data_dir, monkeypatch):
        looked = threading.Event()

        def sync(path, factory):
            assert path == data_dir
            looked.set()

        monkeypatch.setattr(schedule_owner, "sync", sync)
        schedule_owner.start(data_dir, SessionLocal)
        assert looked.wait(5)
        schedule_owner.stop()
        assert _threads("grimoire-schedule-owner") == []

    def test_a_failed_look_does_not_end_it(self, data_dir, monkeypatch):
        calls = []
        again = threading.Event()

        def sync(path, factory):
            calls.append(path)
            if len(calls) == 1:
                raise RuntimeError("database is locked")
            again.set()

        monkeypatch.setattr(schedule_owner, "sync", sync)
        monkeypatch.setattr(schedule_owner, "POLL_SECONDS", 0.01)
        schedule_owner.start(data_dir, SessionLocal)
        assert again.wait(5)

    @pytest.mark.parametrize(
        "child, owner, failed, polls",
        [
            (False, True, False, False),  # the only worker: told of every change
            (True, True, False, True),  # one of several, started by uvicorn
            (False, False, False, True),  # still waiting for the lock
            (False, True, True, True),  # its last look failed: try again
        ],
    )
    def test_polls_unless_the_only_worker_has_applied(
        self, monkeypatch, data_dir, child, owner, failed, polls
    ):
        waits = []
        stop = threading.Event()
        monkeypatch.setattr(
            schedule_owner.multiprocessing, "parent_process", lambda: object() if child else None
        )
        if owner:
            monkeypatch.setattr(schedule_owner, "_lock", object())
        monkeypatch.setattr(schedule_owner, "_errors", {"rescan": "down"} if failed else {})
        monkeypatch.setattr(
            schedule_owner._poke, "wait", lambda timeout=None: waits.append(timeout) or True
        )
        monkeypatch.setattr(schedule_owner, "sync", lambda path, factory: stop.set())
        schedule_owner._follow(data_dir, SessionLocal, stop)
        assert waits == [schedule_owner.POLL_SECONDS if polls else None]

    def test_an_unusable_lock_file_claims_nothing(self, monkeypatch, data_dir):
        def refuse(self, blocking=True):
            raise OSError("no locks here")

        monkeypatch.setattr(FileLock, "acquire", refuse)
        schedule_owner.sync(data_dir, SessionLocal)
        assert not schedule_owner.owns()


class TestOneBackupAtATime:
    def test_a_backup_running_in_another_worker_refuses_this_one(
        self, client, admin_headers, monkeypatch
    ):
        from backend import config
        from backend.services.backup import _archive

        made = []
        monkeypatch.setattr(_archive, "_create_backup", lambda db, trigger: made.append(trigger))
        other = FileLock(os.path.join(config.DATA_PATH, _archive.LOCK_NAME))
        assert other.acquire(blocking=False)
        try:
            resp = client.post("/api/backups", headers=admin_headers)
        finally:
            other.release()
        assert resp.status_code == 409
        assert made == []

        db = SessionLocal()
        try:
            _archive.create_backup(db)
        finally:
            db.close()
        assert made == ["manual"]

    def test_an_unusable_lock_file_does_not_block_backups(self, monkeypatch):
        from backend.services.backup import _archive

        def refuse(self, blocking=True):
            raise OSError("no locks here")

        made = []
        monkeypatch.setattr(FileLock, "acquire", refuse)
        monkeypatch.setattr(_archive, "_create_backup", lambda db, trigger: made.append(trigger))
        _archive.create_backup(None, trigger="scheduled")
        assert made == ["scheduled"]
