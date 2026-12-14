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

pytestmark = pytest.mark.xdist_group("schedulers")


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
        assert backup_scheduler._running == ("weekly", 6, 0, 4)

        self._saved_elsewhere(lambda: _backups(client, admin_headers, schedule="off"))
        schedule_owner.sync(data_dir, SessionLocal)
        assert _threads("grimoire-backup-scheduler") == []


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
