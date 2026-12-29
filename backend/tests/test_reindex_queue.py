"""The re-index queue behind replace uploads, and the per-book claims (issue #657).

A batch of replace uploads used to fail on the re-index the previous replace had
just started. Each replace now queues its book for one shared drain, and only a
claim on the very same book holds a replace back. What matters here: every
queued book is indexed exactly once, including books queued while the drain
runs; a claimed book is never read; and nothing is left claimed or running.
"""
import threading
from unittest.mock import MagicMock, patch

import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from backend import config
from backend.config import SessionLocal
from backend.models import Book
from backend.services.library_scan import claims, reindex_queue, runner

from .conftest import live_scan_status, make_book, make_game_system


class FakeValkey:
    """Just enough of a Valkey client for the status, claims and queue."""

    def __init__(self) -> None:
        self.kv: dict = {}
        self.sets: dict = {}
        self.ttl: dict = {}

    def set(self, key, value, nx=False, ex=None):
        if nx and key in self.kv:
            return None
        self.kv[key] = value
        self.ttl[key] = ex
        return True

    def get(self, key):
        return self.kv.get(key)

    def delete(self, key):
        self.kv.pop(key, None)
        self.sets.pop(key, None)

    def exists(self, key):
        return key in self.kv

    def sadd(self, key, value):
        self.sets.setdefault(key, set()).add(value)

    def expire(self, key, seconds):
        self.ttl[key] = seconds

    def spop(self, key):
        members = self.sets.get(key)
        return members.pop().encode() if members else None

    def scard(self, key):
        return len(self.sets.get(key, ()))

    def srem(self, key, value):
        members = self.sets.get(key, set())
        if value in members:
            members.discard(value)
            return 1
        return 0


def _broken_valkey() -> MagicMock:
    fake = MagicMock()
    for name in ("set", "get", "delete", "exists", "sadd", "expire", "spop", "scard", "srem"):
        getattr(fake, name).side_effect = RedisConnectionError("down")
    return fake


@pytest.fixture(autouse=True)
def _clean_state():
    def reset():
        runner.clear_stop()
        # Cleared, not just reset: a live status carries a heartbeat key too.
        runner.SCAN_JOB._status.clear()
        runner.set_status({**runner.DEFAULT_STATUS})
        reindex_queue._queue.clear()
        reindex_queue._refresh.clear()
        claims._claims.clear()
        for book_id in list(claims._leases):
            claims.release_book(book_id)

    reset()
    yield
    reset()


@pytest.fixture(scope="module")
def system():
    return make_game_system()


def _book(system, **fields) -> Book:
    return make_book(system.id, **fields)


def _row(book_id: str) -> Book:
    db = SessionLocal()
    try:
        return db.get(Book, book_id)
    finally:
        db.close()


class TestClaims:
    def test_a_claim_is_held_until_released(self):
        assert claims.claim_book("b1") is True
        assert claims.claim_book("b1") is False
        claims.release_book("b1")
        assert claims.claim_book("b1") is True

    def test_force_takes_a_held_claim(self):
        assert claims.claim_book("b1") is True
        assert claims.claim_book("b1", force=True) is True

    def test_claims_are_per_book(self):
        assert claims.claim_book("b1") is True
        assert claims.claim_book("b2") is True

    def test_shared_through_valkey(self):
        fake = FakeValkey()
        with patch.object(config, "_valkey", fake):
            assert claims.claim_book("b1") is True
            assert claims.claim_book("b1") is False
            assert claims.claim_book("b1", force=True) is True
            claims.release_book("b1")
            assert fake.kv == {}
        assert claims._claims == set()

    def test_falls_back_in_process_when_valkey_fails(self):
        with patch.object(config, "_valkey", _broken_valkey()):
            assert claims.claim_book("b1") is True
            assert claims.claim_book("b1") is False
            claims.release_book("b1")
            assert claims.claim_book("b1") is True


class TestClaimLease:
    """A claim in Valkey outlives only briefly the process that held it (issue #1190)."""

    KEY = claims._CLAIM_PREFIX + "b1"

    def test_a_claim_expires_soon_and_is_renewed(self):
        fake = FakeValkey()
        with patch.object(config, "_valkey", fake):
            claims.claim_book("b1")
            assert fake.ttl[self.KEY] == claims.CLAIM_TTL_SECONDS
            assert claims._RENEW_INTERVAL_SECONDS * 3 <= claims.CLAIM_TTL_SECONDS
            fake.ttl[self.KEY] = 1
            claims._leases["b1"].renew()
            assert fake.ttl[self.KEY] == claims.CLAIM_TTL_SECONDS

    def test_renewed_in_the_background_until_released(self):
        fake = FakeValkey()
        renewed = threading.Event()
        fake.expire = lambda key, seconds: renewed.set()  # type: ignore[method-assign]
        with patch.object(config, "_valkey", fake), patch.object(
            claims, "_RENEW_INTERVAL_SECONDS", 0.01
        ):
            claims.claim_book("b1")
            assert renewed.wait(5)
            lease = claims._leases["b1"]
            claims.release_book("b1")
        assert lease._done.is_set()
        assert fake.kv == {}

    def test_a_failed_renewal_is_tried_again(self):
        fake = FakeValkey()
        tries = []
        again = threading.Event()

        def expire(key, seconds):
            tries.append(key)
            if len(tries) == 1:
                raise RedisConnectionError("blip")
            again.set()

        fake.expire = expire  # type: ignore[method-assign]
        with patch.object(config, "_valkey", fake), patch.object(
            claims, "_RENEW_INTERVAL_SECONDS", 0.01
        ):
            claims.claim_book("b1")
            assert again.wait(5)
            claims.release_book("b1")

    def test_a_claim_valkey_lost_is_taken_again(self):
        fake = FakeValkey()
        with patch.object(config, "_valkey", fake):
            claims.claim_book("b1")
            fake.kv.clear()
            claims._leases["b1"].renew()
            assert claims.is_claimed("b1") is True

    def test_a_released_claim_is_never_put_back(self):
        fake = FakeValkey()
        with patch.object(config, "_valkey", fake):
            claims.claim_book("b1")
            lease = claims._leases["b1"]
            claims.release_book("b1")
            lease.renew()
            assert claims.is_claimed("b1") is False

    def test_a_claim_taken_over_is_left_to_its_new_holder(self):
        fake = FakeValkey()
        with patch.object(config, "_valkey", fake):
            claims.claim_book("b1")
            fake.set(self.KEY, b"another-process", ex=5)
            lease = claims._leases["b1"]
            lease.renew()
            assert lease._done.is_set()
            assert fake.ttl[self.KEY] == 5
            claims.release_book("b1")
            assert fake.kv == {self.KEY: b"another-process"}

    def test_a_claim_from_an_older_version_is_ignored(self):
        fake = FakeValkey()
        fake.set("grimoire:book_claim:b1", b"1", ex=86400)
        with patch.object(config, "_valkey", fake):
            assert claims.claim_book("b1") is True

    def test_a_failed_release_leaves_the_claim_to_expire(self):
        fake = FakeValkey()
        with patch.object(config, "_valkey", fake):
            claims.claim_book("b1")
            lease = claims._leases["b1"]
            with patch.object(fake, "get", side_effect=RedisConnectionError("down")):
                claims.release_book("b1")
        assert lease._done.is_set()
        assert claims._leases == {}

    def test_is_claimed_falls_back_in_process(self):
        with patch.object(config, "_valkey", _broken_valkey()):
            assert claims.is_claimed("b1") is False
            claims.claim_book("b1")
            assert claims.is_claimed("b1") is True


class TestQueue:
    def test_queuing_twice_queues_once(self):
        reindex_queue.queue_reindex("b1")
        reindex_queue.queue_reindex("b1")
        assert reindex_queue.queued_count() == 1
        assert reindex_queue._pop_queued() == "b1"
        assert reindex_queue._pop_queued() is None

    def test_shared_through_valkey(self):
        fake = FakeValkey()
        with patch.object(config, "_valkey", fake):
            reindex_queue.queue_reindex("b1")
            assert reindex_queue.queued_count() == 1
            assert reindex_queue._pop_queued() == "b1"
            assert reindex_queue.queued_count() == 0
        assert reindex_queue._queue == set()

    def test_falls_back_in_process_when_valkey_fails(self):
        with patch.object(config, "_valkey", _broken_valkey()):
            reindex_queue.queue_reindex("b1")
            assert reindex_queue.queued_count() == 1
            assert reindex_queue._pop_queued() == "b1"

    def test_a_book_queued_in_process_is_still_drained_once_valkey_is_back(self):
        reindex_queue.queue_reindex("b1")
        with patch.object(config, "_valkey", FakeValkey()):
            assert reindex_queue.queued_count() == 1
            assert reindex_queue._pop_queued() == "b1"


class TestRefreshFlag:
    def test_taken_once(self):
        reindex_queue.queue_reindex("b1", refresh_file=True)
        assert reindex_queue._take_refresh("b1") is True
        assert reindex_queue._take_refresh("b1") is False

    def test_a_plain_queue_does_not_refresh(self):
        reindex_queue.queue_reindex("b1")
        assert reindex_queue._take_refresh("b1") is False

    def test_shared_through_valkey(self):
        fake = FakeValkey()
        with patch.object(config, "_valkey", fake):
            reindex_queue.queue_reindex("b1", refresh_file=True)
            assert reindex_queue._take_refresh("b1") is True
            assert reindex_queue._take_refresh("b1") is False
        assert reindex_queue._refresh == set()

    def test_falls_back_in_process_when_valkey_fails(self):
        with patch.object(config, "_valkey", _broken_valkey()):
            reindex_queue.queue_reindex("b1", refresh_file=True)
            assert reindex_queue._take_refresh("b1") is True


class TestReindexRunning:
    def test_only_a_live_drain_counts(self):
        assert reindex_queue.reindex_running() is False
        runner.set_status(live_scan_status(kind=reindex_queue.REINDEX_KIND))
        assert reindex_queue.reindex_running() is True

    def test_another_job_does_not(self):
        runner.set_status(live_scan_status(phase="scanning"))
        assert reindex_queue.reindex_running() is False


class TestDrain:
    def test_indexes_every_queued_book_and_goes_idle(self, system):
        books = [_book(system, title=f"Queued {i}") for i in range(3)]
        for b in books:
            reindex_queue.queue_reindex(b.id)
        with patch.object(reindex_queue, "index_book_text") as index, patch.object(
            runner, "run_ocr_queue"
        ) as ocr:
            reindex_queue.drain_reindex_queue()
        assert sorted(c.args[0].id for c in index.call_args_list) == sorted(b.id for b in books)
        assert ocr.called
        status = runner.get_status()
        assert (status["running"], status["phase"], status["kind"]) == (False, None, None)
        assert status["indexed"] == 3
        assert reindex_queue.queued_count() == 0
        assert claims._claims == set()

    def test_runs_as_a_reindex_job(self, system):
        book = _book(system)
        reindex_queue.queue_reindex(book.id)
        seen = []

        def index(*args, **kwargs):
            seen.append(reindex_queue.reindex_running())

        with patch.object(reindex_queue, "index_book_text", side_effect=index), patch.object(
            runner, "run_ocr_queue"
        ):
            reindex_queue.drain_reindex_queue()
        assert seen == [True]

    def test_picks_up_a_book_queued_while_it_runs(self, system):
        """The batch case: the next replace lands while the first is indexed."""
        first, second = _book(system, title="First"), _book(system, title="Second")
        reindex_queue.queue_reindex(first.id)
        order = []

        def index(book, *args, **kwargs):
            order.append(book.id)
            if book.id == first.id:
                reindex_queue.queue_reindex(second.id)

        with patch.object(reindex_queue, "index_book_text", side_effect=index), patch.object(
            runner, "run_ocr_queue"
        ):
            reindex_queue.drain_reindex_queue()
        assert order == [first.id, second.id]

    def test_goes_back_to_indexing_for_a_book_queued_during_ocr(self, system):
        first, second = _book(system, title="First"), _book(system, title="Second")
        reindex_queue.queue_reindex(first.id)
        ocr_rounds = []

        def ocr():
            ocr_rounds.append(1)
            if len(ocr_rounds) == 1:
                reindex_queue.queue_reindex(second.id)
            return 0

        with patch.object(reindex_queue, "index_book_text") as index, patch.object(
            runner, "run_ocr_queue", side_effect=ocr
        ):
            reindex_queue.drain_reindex_queue()
        assert [c.args[0].id for c in index.call_args_list] == [first.id, second.id]
        assert len(ocr_rounds) == 2

    def test_a_book_queued_after_the_run_lets_go_is_drained_again(self, system):
        """The window between the last pop and clearing the status."""
        first, second = _book(system, title="First"), _book(system, title="Second")
        reindex_queue.queue_reindex(first.id)
        runs = []
        real_drain_once = reindex_queue._drain_once

        def drain_once():
            runs.append(1)
            result = real_drain_once()
            if len(runs) == 1:
                reindex_queue.queue_reindex(second.id)
            return result

        with patch.object(reindex_queue, "_drain_once", side_effect=drain_once), patch.object(
            reindex_queue, "index_book_text"
        ) as index, patch.object(runner, "run_ocr_queue"):
            reindex_queue.drain_reindex_queue()
        assert [c.args[0].id for c in index.call_args_list] == [first.id, second.id]
        assert len(runs) == 2

    def test_leaves_the_queue_to_a_live_job(self, system):
        book = _book(system)
        reindex_queue.queue_reindex(book.id)
        runner.set_status(live_scan_status(phase="scanning"))
        with patch.object(reindex_queue, "index_book_text") as index:
            reindex_queue.drain_reindex_queue()
        assert not index.called
        assert reindex_queue.queued_count() == 1

    def test_an_empty_queue_does_nothing(self):
        with patch.object(runner, "run_ocr_queue") as ocr:
            reindex_queue.drain_reindex_queue()
        assert not ocr.called
        assert runner.get_status()["running"] is False

    def test_stop_leaves_the_rest_queued(self, system):
        first, second = _book(system, title="First"), _book(system, title="Second")
        reindex_queue.queue_reindex(first.id)
        reindex_queue.queue_reindex(second.id)

        with patch.object(
            reindex_queue, "index_book_text", side_effect=lambda *a, **k: runner.request_stop()
        ) as index, patch.object(runner, "run_ocr_queue") as ocr:
            reindex_queue.drain_reindex_queue()
        assert index.call_count == 1
        assert not ocr.called
        assert reindex_queue.queued_count() == 1
        assert runner.get_status()["running"] is False

    def test_a_skipped_book_is_named_in_the_log(self, system, caplog):
        book = _book(system)
        claims.claim_book(book.id)
        with caplog.at_level("INFO", logger="grimoire"):
            reindex_queue._index_queued_book(book.id)
            reindex_queue._index_queued_book(book.id)
        assert caplog.text.count(f"Not re-reading '{book.filename}'") == 2

    def test_skips_a_book_a_replace_has_claimed(self, system):
        """The replace is mid-write; it queues the book again when it is done."""
        book = _book(system)
        reindex_queue.queue_reindex(book.id)
        claims.claim_book(book.id)
        with patch.object(reindex_queue, "index_book_text") as index, patch.object(
            runner, "run_ocr_queue"
        ):
            reindex_queue.drain_reindex_queue()
        assert not index.called
        # Still the replace's claim, not released by the drain.
        assert claims.claim_book(book.id) is False

    @pytest.mark.parametrize(
        "fields", [{"indexed": True}, {"ocr_pending": True}, {"index_failed": True}]
    )
    def test_skips_a_book_with_nothing_left_to_index(self, system, fields):
        book = _book(system, **fields)
        reindex_queue.queue_reindex(book.id)
        with patch.object(reindex_queue, "index_book_text") as index, patch.object(
            runner, "run_ocr_queue"
        ):
            reindex_queue.drain_reindex_queue()
        assert not index.called

    def test_skips_a_deleted_book(self):
        reindex_queue.queue_reindex("no-such-book")
        with patch.object(reindex_queue, "index_book_text") as index, patch.object(
            runner, "run_ocr_queue"
        ):
            reindex_queue.drain_reindex_queue()
        assert not index.called
        assert claims._claims == set()

    def test_a_failed_index_is_recorded_and_the_drain_goes_on(self, system):
        bad, good = _book(system, title="Bad"), _book(system, title="Good")
        reindex_queue.queue_reindex(bad.id)
        reindex_queue.queue_reindex(good.id)
        indexed = []

        def index(book, *args, **kwargs):
            if book.id == bad.id:
                raise RuntimeError("unreadable")
            indexed.append(book.id)

        with patch.object(reindex_queue, "index_book_text", side_effect=index), patch.object(
            runner, "run_ocr_queue"
        ):
            reindex_queue.drain_reindex_queue()
        assert indexed == [good.id]
        row = _row(bad.id)
        assert row.index_failed is True
        assert row.index_error == "unreadable"
        assert claims._claims == set()


class TestOcrRespectsClaims:
    def test_a_claimed_book_is_not_read(self, system):
        book = _book(system, ocr_pending=True)
        claims.claim_book(book.id)
        with patch.object(runner, "ocr_book") as ocr:
            assert runner._ocr_one_book(book.id) == "busy"
        assert not ocr.called

    def test_the_claim_is_held_while_reading_and_released_after(self, system):
        book = _book(system, ocr_pending=True)
        held = []

        def ocr(*args, **kwargs):
            held.append(claims.claim_book(book.id))
            return "done"

        with patch.object(runner, "ocr_book", side_effect=ocr):
            assert runner._ocr_one_book(book.id) == "done"
        assert held == [False]
        assert claims.claim_book(book.id) is True


class TestOcrWaitsForClaims:
    """A restart mid-OCR leaves the book claimed; the run has to outlast that (issue #1190)."""

    @pytest.fixture(autouse=True)
    def _only_our_books(self):
        db = SessionLocal()
        try:
            db.query(Book).filter_by(ocr_pending=True).update({"ocr_pending": False})
            db.commit()
        finally:
            db.close()
        with patch.object(runner, "CLAIM_POLL_SECONDS", 0.01):
            yield

    @staticmethod
    def _read(read: list):
        def ocr(book, db, should_stop=None):
            read.append(book.id)
            book.ocr_pending = False
            db.commit()
            return "done"

        return patch.object(runner, "ocr_book", side_effect=ocr)

    @pytest.mark.parametrize("concurrency", [1, 2])
    def test_a_book_left_claimed_by_a_dead_process_is_read(self, system, caplog, concurrency):
        left, other = _book(system, ocr_pending=True), _book(system, ocr_pending=True)
        fake = FakeValkey()
        key = claims._CLAIM_PREFIX + left.id
        fake.set(key, b"dead-process", ex=claims.CLAIM_TTL_SECONDS)
        read: list = []

        def expires(seconds):
            assert read == [other.id]  # everything else was read first
            fake.delete(key)

        with patch.object(config, "_valkey", fake), self._read(read), patch.object(
            runner.time, "sleep", side_effect=expires
        ), patch.object(config, "OCR_CONCURRENCY", concurrency), caplog.at_level(
            "INFO", logger="grimoire"
        ):
            assert runner.run_ocr_queue() == 2
            status = runner.get_status()
        assert read == [other.id, left.id]
        assert (status["ocr_done"], status["total_ocr"]) == (2, 2)
        assert f"Not reading '{left.filename}' yet" in caplog.text
        assert "2 of 2" in caplog.text

    def test_a_book_still_claimed_after_the_wait_is_named_and_left(self, system, caplog):
        book = _book(system, ocr_pending=True)
        claims.claim_book(book.id)
        read: list = []
        with self._read(read), patch.object(runner, "CLAIM_WAIT_SECONDS", 0.05), caplog.at_level(
            "INFO", logger="grimoire"
        ):
            assert runner.run_ocr_queue() == 0
        assert read == []
        assert _row(book.id).ocr_pending is True
        assert f"left for later: '{book.filename}'" in caplog.text

    def test_a_stop_ends_the_wait(self, system):
        book = _book(system, ocr_pending=True)
        claims.claim_book(book.id)
        with patch.object(
            runner.time, "sleep", side_effect=lambda s: runner.request_stop()
        ) as sleep:
            assert runner.run_ocr_queue() == 0
        assert sleep.call_count == 1
        assert _row(book.id).ocr_pending is True

    def test_a_replaced_book_that_left_the_queue_is_not_read(self, system):
        book = _book(system, ocr_pending=True)
        claims.claim_book(book.id)
        read: list = []

        def replaced(seconds):
            db = SessionLocal()
            db.get(Book, book.id).ocr_pending = False
            db.commit()
            db.close()
            claims.release_book(book.id)

        with self._read(read), patch.object(runner.time, "sleep", side_effect=replaced):
            assert runner.run_ocr_queue() == 0
        assert read == []

    def test_a_book_queued_during_the_wait_is_counted(self, system):
        left = _book(system, ocr_pending=True)
        claims.claim_book(left.id)
        read: list = []

        def expires(seconds):
            read.append(_book(system, ocr_pending=True).id)
            claims.release_book(left.id)

        with self._read(read), patch.object(runner.time, "sleep", side_effect=expires):
            assert runner.run_ocr_queue() == 2
        status = runner.get_status()
        assert (status["ocr_done"], status["total_ocr"]) == (2, 2)

    def test_a_book_claimed_again_each_time_does_not_loop(self, system):
        book = _book(system, ocr_pending=True)
        claims.claim_book(book.id)
        with patch.object(runner, "is_claimed", return_value=False), patch.object(
            runner, "CLAIM_WAIT_SECONDS", 0
        ), patch.object(runner, "claim_book", wraps=claims.claim_book) as claim:
            assert runner.run_ocr_queue() == 0
        assert claim.call_count == 2

    def test_a_label_for_a_deleted_book_is_its_id(self):
        assert runner.book_label("no-such-book") == "no-such-book"

    def test_the_wait_outlasts_a_dead_claim(self):
        assert runner.CLAIM_WAIT_SECONDS > claims.CLAIM_TTL_SECONDS


class TestSingleBookRescan:
    """``POST /api/books/:id/rescan`` runs on the same queue as replaces."""

    def test_re_reads_the_file_even_when_already_indexed(self, system):
        book = _book(system, indexed=True)
        with patch.object(reindex_queue, "reindex_single_book") as reread, patch.object(
            reindex_queue, "index_book_text"
        ) as index, patch.object(reindex_queue, "invalidate_book_cache") as invalidate, patch.object(
            runner, "run_ocr_queue"
        ):
            runner.rescan_single_book(book.id)
        assert reread.call_args.args[0].id == book.id
        assert not index.called
        assert invalidate.called
        status = runner.get_status()
        assert (status["running"], status["kind"]) == (False, None)

    def test_joins_a_running_re_index_instead_of_being_dropped(self, system):
        book = _book(system)
        runner.set_status(live_scan_status(kind=reindex_queue.REINDEX_KIND))
        with patch.object(reindex_queue, "reindex_single_book") as reread:
            runner.rescan_single_book(book.id)
        # Left to the running drain, flagged to re-read the file.
        assert not reread.called
        assert reindex_queue._pop_queued() == book.id
        assert reindex_queue._take_refresh(book.id) is True

    def test_skipped_while_a_library_scan_runs(self, system):
        book = _book(system)
        runner.set_status(live_scan_status(phase="scanning"))
        runner.rescan_single_book(book.id)
        assert reindex_queue.queued_count() == 0

    def test_a_replace_mid_write_takes_over_the_re_read(self, system):
        """The replace re-reads the file itself and queues the book again."""
        book = _book(system, indexed=True)
        claims.claim_book(book.id)
        with patch.object(reindex_queue, "reindex_single_book") as reread, patch.object(
            runner, "run_ocr_queue"
        ):
            runner.rescan_single_book(book.id)
        assert not reread.called
        assert reindex_queue._take_refresh(book.id) is False

    def test_a_failed_re_read_is_recorded(self, system):
        book = _book(system, indexed=True)
        with patch.object(
            reindex_queue, "reindex_single_book", side_effect=RuntimeError("corrupt")
        ), patch.object(runner, "run_ocr_queue"):
            runner.rescan_single_book(book.id)
        row = _row(book.id)
        assert (row.index_failed, row.index_error) == (True, "corrupt")
        assert claims._claims == set()
