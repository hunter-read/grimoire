"""A book OCR can never read leaves the queue after a few runs instead of being re-probed forever.

A queued scan whose every sampled page fails OCR - a PDF MuPDF can't rasterise,
rather than a missing language - used to stay queued and be sampled again on
every run, costing a full sample of page renders and a warning each time. It is
now counted, and after ``MAX_UNREADABLE_RUNS`` runs in a row it is taken out of
the queue as ``index_error = 'ocr-failed'``. A manual Re-OCR, or different OCR
languages, put it back. A missing language (#1010) still leaves it queued.
"""
import os
import tempfile
from unittest.mock import patch

from sqlalchemy import text

from backend import config, indexer, ocr
from backend.config import SessionLocal
from backend.indexer import MAX_UNREADABLE_RUNS, OCR_FAILED, ocr_probe, reocr_applies
from backend.models import Book
from backend.services.library_scan import runner
from backend.tests.test_ocr_queue import _clear_pending, _queued_book, _search_pages

_PAGES = 4


def _always_fails(fp, i, should_stop=None, dpi=None, languages=None):
    """The isolated page OCR as it comes back when the renderer raised."""
    return indexer.FailedPage("", "cannot rasterise page")


def _thin_text_layer(*_args, **_kwargs):
    """A scan with a running header on its first page and nothing else."""
    return [{"page": 1, "content": "Chapter"}], None


def _drain(probe_spy=None) -> None:
    runner.clear_stop()
    runner.set_status({**runner.DEFAULT_STATUS})
    with patch.object(indexer, "_book_page_count", return_value=_PAGES), \
         patch.object(indexer, "extract_text_isolated", side_effect=_thin_text_layer), \
         patch.object(indexer, "ocr_book_page_isolated_wrapper", side_effect=_always_fails), \
         patch.object(ocr_probe, "should_sample", return_value=True), \
         patch.object(ocr, "installed_languages", return_value=frozenset()), \
         patch.object(ocr_probe, "probe", wraps=ocr_probe.probe) as spy:
        runner.run_ocr_queue()
    if probe_spy is not None:
        probe_spy.append(spy.call_count)


def _book(bid: str) -> Book:
    db = SessionLocal()
    try:
        book = db.get(Book, bid)
        db.expunge(book)
        return book
    finally:
        db.close()


class TestUnreadableBookIsParked:
    def test_probed_at_most_n_times_across_n_plus_two_drains(self):
        _clear_pending()
        bid = _queued_book(page_count=_PAGES)
        probes: list[int] = []
        for _ in range(MAX_UNREADABLE_RUNS + 2):
            _drain(probes)

        assert sum(probes) == MAX_UNREADABLE_RUNS
        book = _book(bid)
        assert book.ocr_pending is False
        assert book.index_error == OCR_FAILED
        assert book.index_failed is False
        # Processed, as an image-only book is: a library scan leaves it be.
        assert book.indexed is True
        assert book.ocr_failed_runs == MAX_UNREADABLE_RUNS
        # The UI offers Re-OCR on it, and the endpoint accepts it.
        assert reocr_applies(book)
        # Its own text layer is kept searchable; a header-only page isn't a
        # page of text.
        assert _search_pages(bid) == [1]
        assert book.text_pages == 0

    def test_a_library_scan_does_not_index_it_again(self):
        from backend.indexer import INDEXABLE_MIMES

        _clear_pending()
        bid = _queued_book(page_count=_PAGES)
        for _ in range(MAX_UNREADABLE_RUNS):
            _drain()
        db = SessionLocal()
        try:
            # The library scan's Phase 2 query.
            to_index = {
                book_id
                for (book_id,) in db.query(Book.id).filter(
                    Book.indexed.is_(False),
                    Book.index_failed.is_(False),
                    Book.ocr_pending.is_not(True),
                    Book.mime_type.in_(INDEXABLE_MIMES),
                )
            }
        finally:
            db.close()
        assert bid not in to_index

    def test_a_file_with_no_readable_text_keeps_none(self):
        _clear_pending()
        bid = _queued_book(page_count=_PAGES)
        for _ in range(MAX_UNREADABLE_RUNS - 1):
            _drain()
        runner.clear_stop()
        calls = iter([_thin_text_layer()])

        def extract(*_args, **_kwargs):
            # The probe reads the text layer; the give-up's own read crashes.
            try:
                return next(calls)
            except StopIteration:
                raise indexer.PdfExtractionCrashError("boom")

        with patch.object(indexer, "_book_page_count", return_value=_PAGES), \
             patch.object(indexer, "extract_text_isolated", side_effect=extract), \
             patch.object(indexer, "ocr_book_page_isolated_wrapper", side_effect=_always_fails), \
             patch.object(ocr_probe, "should_sample", return_value=True), \
             patch.object(ocr, "installed_languages", return_value=frozenset()):
            runner.run_ocr_queue()
        book = _book(bid)
        assert book.index_error == OCR_FAILED
        assert book.indexed is True
        assert _search_pages(bid) == []

    def test_stays_queued_and_counts_before_the_limit(self, caplog):
        import logging

        _clear_pending()
        bid = _queued_book(page_count=_PAGES)
        with caplog.at_level(logging.WARNING, logger="grimoire.indexer"):
            _drain()
        book = _book(bid)
        assert book.ocr_pending is True
        assert book.ocr_failed_runs == 1
        assert book.ocr_failed_languages == config.OCR_LANGUAGES
        assert f"(1 of {MAX_UNREADABLE_RUNS})" in caplog.text

    def test_giving_up_is_logged(self, caplog):
        import logging

        _clear_pending()
        bid = _queued_book(page_count=_PAGES)
        with caplog.at_level(logging.WARNING, logger="grimoire.indexer"):
            for _ in range(MAX_UNREADABLE_RUNS):
                _drain()
        assert _book(bid).index_error == OCR_FAILED
        assert "Giving up on reading text from" in caplog.text

    def test_different_languages_start_the_count_again(self):
        _clear_pending()
        bid = _queued_book(page_count=_PAGES)
        for _ in range(MAX_UNREADABLE_RUNS - 1):
            _drain()
        assert _book(bid).ocr_failed_runs == MAX_UNREADABLE_RUNS - 1
        with patch.object(config, "OCR_LANGUAGES", "eng+deu"):
            _drain()
        book = _book(bid)
        assert book.ocr_pending is True
        assert book.ocr_failed_runs == 1
        assert book.ocr_failed_languages == "eng+deu"

    def test_a_sample_that_reads_clears_the_count(self):
        _clear_pending()
        bid = _queued_book(page_count=_PAGES)
        _drain()
        assert _book(bid).ocr_failed_runs == 1

        runner.clear_stop()
        with patch.object(indexer, "_book_page_count", return_value=_PAGES), \
             patch.object(indexer, "extract_text_isolated", side_effect=_thin_text_layer), \
             patch.object(
                 indexer, "ocr_book_page_isolated_wrapper",
                 side_effect=lambda fp, i, should_stop=None, dpi=None, languages=None:
                 "plenty of words on this page " * 20,
             ), \
             patch.object(ocr_probe, "should_sample", return_value=True), \
             patch.object(ocr, "installed_languages", return_value=frozenset()):
            runner.run_ocr_queue()
        book = _book(bid)
        assert book.indexed is True
        assert book.ocr_failed_runs == 0
        assert book.ocr_failed_languages is None

    def test_artwork_verdict_clears_the_count(self):
        _clear_pending()
        bid = _queued_book(page_count=_PAGES)
        _drain()
        runner.clear_stop()
        with patch.object(indexer, "_book_page_count", return_value=_PAGES), \
             patch.object(ocr_probe, "should_sample", return_value=True), \
             patch.object(ocr_probe, "probe", return_value="artwork"), \
             patch.object(ocr, "installed_languages", return_value=frozenset()):
            runner.run_ocr_queue()
        assert _book(bid).ocr_failed_runs == 0

    def test_a_missing_language_still_waits_without_counting(self):
        """#1010: no loadable language is a setting to fix, not a failed run."""
        _clear_pending()
        bid = _queued_book(page_count=_PAGES)
        for _ in range(MAX_UNREADABLE_RUNS + 2):
            runner.clear_stop()
            with patch.object(indexer, "_book_page_count", return_value=_PAGES), \
                 patch.object(config, "OCR_LANGUAGES", "deu"), \
                 patch.object(ocr, "installed_languages", return_value=frozenset({"eng"})), \
                 patch.object(indexer, "ocr_book_page_isolated_wrapper") as page:
                runner.run_ocr_queue()
            page.assert_not_called()
        book = _book(bid)
        assert book.ocr_pending is True
        assert (book.ocr_failed_runs or 0) == 0


def _park(bid: str, languages: str) -> None:
    db = SessionLocal()
    try:
        book = db.get(Book, bid)
        db.execute(
            text("INSERT INTO book_pages (book_id, page_number, content) VALUES (:b, 1, 'kept')"),
            {"b": bid},
        )
        book.ocr_pending = False
        book.indexed = True
        book.index_error = OCR_FAILED
        book.ocr_failed_runs = MAX_UNREADABLE_RUNS
        book.ocr_failed_languages = languages
        db.commit()
    finally:
        db.close()


class TestParkedBookComesBack:
    def test_new_ocr_languages_requeue_it_on_startup(self):
        bid = _queued_book(page_count=_PAGES)
        _park(bid, "eng")
        db = SessionLocal()
        try:
            with patch.object(ocr, "ocr_available", return_value=True), \
                 patch.object(ocr, "installed_languages", return_value=frozenset()), \
                 patch.object(config, "OCR_LANGUAGES", "eng+fra"):
                assert ocr.requeue_failed_books(db) >= 1
        finally:
            db.close()
        book = _book(bid)
        assert book.ocr_pending is True
        assert book.indexed is False
        assert book.index_error == ""
        assert book.ocr_failed_runs == 0
        assert book.ocr_failed_languages is None
        # The text it kept goes; the OCR pass reads every page again.
        assert _search_pages(bid) == []

    def test_same_languages_leave_it_parked(self):
        bid = _queued_book(page_count=_PAGES)
        _park(bid, "eng")
        db = SessionLocal()
        try:
            with patch.object(ocr, "ocr_available", return_value=True), \
                 patch.object(ocr, "installed_languages", return_value=frozenset()), \
                 patch.object(config, "OCR_LANGUAGES", "eng"):
                ocr.requeue_failed_books(db)
        finally:
            db.close()
        book = _book(bid)
        assert book.ocr_pending is False
        assert book.index_error == OCR_FAILED

    def test_nothing_requeued_without_ocr(self):
        db = SessionLocal()
        try:
            with patch.object(ocr, "ocr_available", return_value=False):
                assert ocr.requeue_failed_books(db) == 0
        finally:
            db.close()

    def test_manual_re_ocr_requeues_it(self, client, admin_headers):
        from backend.tests.conftest import make_book, make_game_system

        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
            f.write(b"%PDF-1.4\n%stub\n")
            fpath = f.name
        try:
            book = make_book(
                system_id=make_game_system().id,
                title="Unrasterisable",
                filename="bad.pdf",
                filepath=fpath,
                mime_type="application/pdf",
                page_count=3,
                indexed=False,
                index_error=OCR_FAILED,
            )
            _park(book.id, "eng")
            got = client.get(f"/api/books/{book.id}", headers=admin_headers).json()
            assert got["can_reocr"] is True
            with patch("backend.services.library_scan.runner.trigger_ocr_queue"):
                resp = client.post(f"/api/books/{book.id}/reindex", headers=admin_headers)
            assert resp.status_code == 200, resp.text
            row = _book(book.id)
            assert row.ocr_pending is True
            assert row.index_error == ""
            assert row.ocr_failed_runs == 0
            assert row.ocr_failed_languages is None
        finally:
            os.unlink(fpath)
