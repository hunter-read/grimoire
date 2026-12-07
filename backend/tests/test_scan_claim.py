"""Only one library scan runs at a time, on any worker.

``run_rescan_sync`` used to check the status and set it only later, so two calls
- two quick Rescans, the library watcher beside the schedule, triggers on two
workers without Valkey - could both pass the check and scan side by side. Every
scan now takes ``.scan.lock`` before anything else and returns at once when it
can't. The lock belongs to the open file, so a crash or a dead process lets go.
"""
import os
import signal
import subprocess
import sys
import threading
import time
from unittest.mock import patch

import pytest

import backend
from backend.file_locks import FileLock
from backend.services.library_scan import runner


@pytest.fixture(autouse=True)
def _clean_status():
    runner.clear_stop()
    runner.set_status({**runner.DEFAULT_STATUS})
    yield
    runner.clear_stop()
    runner.set_status({**runner.DEFAULT_STATUS})


@pytest.fixture
def walk_only(monkeypatch):
    """Keep a scan to its file walk: the later phases are covered elsewhere."""
    monkeypatch.setattr(runner, "index_book_text", lambda *a, **k: False)
    monkeypatch.setattr(runner, "run_model_thumbnail_queue", lambda: 0)
    monkeypatch.setattr(runner, "run_ocr_queue", lambda: 0)


def _held_elsewhere() -> FileLock:
    """Take the scan's lock on a file of its own, as a scan on another worker does."""
    lock = FileLock(runner.SCAN_JOB.lock_path())
    assert lock.acquire(blocking=False)
    return lock


class TestOneScanAtATime:
    def test_two_concurrent_rescans_run_one_scan(self, walk_only, monkeypatch):
        entered = threading.Event()
        release = threading.Event()
        calls: list[str] = []

        def scan_library(*args, **kwargs):
            calls.append(threading.current_thread().name)
            entered.set()
            assert release.wait(10)
            return {}

        monkeypatch.setattr(runner, "scan_library", scan_library)
        # Widen the gap between deciding to scan and saying so in the status,
        # where the old status check let both calls through.
        clear_stop = runner.clear_stop

        def slow_clear_stop() -> None:
            time.sleep(0.2)
            clear_stop()

        monkeypatch.setattr(runner, "clear_stop", slow_clear_stop)
        both = threading.Barrier(2)

        def rescan() -> None:
            both.wait()
            runner.run_rescan_sync()

        threads = [threading.Thread(target=rescan, name=f"rescan-{i}") for i in range(2)]
        for thread in threads:
            thread.start()
        try:
            assert entered.wait(10)
            # The second is turned away at once, not queued behind the first.
            deadline = time.monotonic() + 10
            while all(t.is_alive() for t in threads) and time.monotonic() < deadline:
                time.sleep(0.01)
            assert sum(t.is_alive() for t in threads) == 1
            # And it left the running scan's status as it was.
            assert runner.get_status()["running"] is True
            assert runner.get_status()["phase"] == "scanning"
        finally:
            release.set()
            for thread in threads:
                thread.join(10)
        assert len(calls) == 1
        assert runner.get_status()["running"] is False
        assert runner.scan_claimed() is False

    def test_a_scan_on_another_worker_is_not_doubled_or_disturbed(self):
        """Without Valkey this worker's status shows nothing; the lock does."""
        lock = _held_elsewhere()
        try:
            runner.request_stop()  # the admin's Stop, meant for the other scan
            with patch.object(runner, "scan_library") as scan:
                assert runner.run_rescan_sync(scope_path="books/Some System") is False
            scan.assert_not_called()
            assert runner.is_stop_requested() is True
            assert runner.get_status()["running"] is False
            assert runner.scan_busy() is True
        finally:
            lock.release()
        assert runner.scan_busy() is False

    def test_the_startup_scan_runs_under_the_lock_its_worker_took(self, walk_only):
        lock = _held_elsewhere()  # what main.lifespan holds while it starts up
        try:
            with patch.object(runner, "scan_library", return_value={}) as scan:
                assert runner.run_rescan_sync(claimed=True) is True
            scan.assert_called_once()
            with patch.object(runner, "scan_library") as other:
                assert runner.run_rescan_sync() is False
            other.assert_not_called()
        finally:
            lock.release()


class TestTheLockIsLetGo:
    def test_after_a_scan_that_crashed(self, walk_only):
        with patch.object(runner, "scan_library", side_effect=RuntimeError("boom")):
            with pytest.raises(RuntimeError):
                runner.run_rescan_sync()
        assert runner.scan_claimed() is False
        assert runner.get_status()["running"] is False
        with patch.object(runner, "scan_library", return_value={}) as scan:
            runner.run_rescan_sync()
        scan.assert_called_once()

    def test_when_the_process_holding_it_dies(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(backend.__file__)))
        script = (
            "import sys\n"
            "from backend.file_locks import FileLock\n"
            "lock = FileLock(sys.argv[1])\n"
            "assert lock.acquire(blocking=False)\n"
            "print('held', flush=True)\n"
            "sys.stdin.read()\n"
        )
        proc = subprocess.Popen(
            [sys.executable, "-c", script, runner.SCAN_JOB.lock_path()],
            cwd=root, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
        )
        try:
            assert proc.stdout is not None
            assert proc.stdout.readline().strip() == "held"
            assert runner.scan_claimed() is True
            with patch.object(runner, "scan_library") as scan:
                runner.run_rescan_sync()
            scan.assert_not_called()
            os.kill(proc.pid, signal.SIGKILL)
            proc.wait(10)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(10)
        assert runner.scan_claimed() is False


class TestRescanEndpoint:
    def test_reports_a_scan_on_another_worker(self, client, admin_headers):
        lock = _held_elsewhere()
        try:
            with patch.object(runner, "run_rescan_sync") as run:
                resp = client.post("/api/rescan", headers=admin_headers, json={})
        finally:
            lock.release()
        assert resp.json() == {"status": "already_running"}
        run.assert_not_called()

    def test_starts_one_when_nothing_holds_the_lock(self, client, admin_headers):
        with patch.object(runner, "run_rescan_sync") as run:
            resp = client.post("/api/rescan", headers=admin_headers, json={})
        assert resp.json() == {"status": "scan_started"}
        run.assert_called_once()
