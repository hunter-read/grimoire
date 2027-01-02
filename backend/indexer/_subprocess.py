"""Isolated PDF text extraction and deferred-OCR execution.

Everything that runs work under a timeout or in a spawned child process:
in-thread timeouts, isolated PDF text extraction, per-page OCR, and the
page-by-page ``ocr_book`` driver.

Patch-safety: the intra-cluster calls that tests stub via
``patch.object(indexer, "…")`` (``_book_page_count``,
``ocr_book_page_isolated_wrapper``, ``ocr_page_isolated``) are invoked through
the package namespace (``indexer.NAME``) so the patches take effect regardless
of module boundaries.
"""
import os
import pickle
import signal
import logging
import tempfile
import threading
from contextvars import ContextVar
from typing import Any, Callable, Optional

import pymupdf
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend import indexer  # package namespace, for patch-sensitive calls
from .. import config, ocr
from ..models import Book
from ..render.documents import check_document
from ._db import DatabaseBusyError, _db_call
from .constants import (
    MAX_UNREADABLE_RUNS,
    OCR_FAILED,
    _COMIC_ARCHIVE_EXTS,
    _EXTRACT_TIMEOUT,
    _FITZ_TIMEOUT,
    _MP_CONTEXT,
)

logger = logging.getLogger("grimoire.indexer")


class _AbandonedPage(str):
    """Marker for a page OCR gave up on, as distinct from one that read blank.

    Subclasses ``str`` (and is falsy, being empty) so every existing caller and
    test stub that treats the OCR result as a plain string keeps working — it
    concatenates, compares equal to "", and is skipped by ``if text_out:`` just
    as a blank page is. Only code that asks ``is OCR_PAGE_ABANDONED`` sees the
    difference, which is what lets ``ocr_book`` count skipped pages without
    mistaking a legitimately blank scan for a failure (issue #450).
    """

    __slots__ = ()


# Singleton returned by ``ocr_page_isolated`` when a page times out or its
# worker crashes. Compare with ``is``, never ``==`` (it equals ""); ask
# ``is_abandoned`` to include pages Tesseract failed on.
OCR_PAGE_ABANDONED = _AbandonedPage()


class FailedPage(_AbandonedPage):
    """A page Tesseract failed on (issue #1010): abandoned, with its own text.

    The text is whatever the page held before OCR - a running header, say -
    so a failure costs the page nothing it went in with. It may be empty.
    ``error`` is Tesseract's message, folded onto one line.
    """

    def __new__(cls, text: str, error: str) -> "FailedPage":
        page = super().__new__(cls, text)
        page.error = error
        return page

    error: str


def is_abandoned(text: str) -> bool:
    """Whether an OCR result is a page that was skipped rather than read."""
    return isinstance(text, _AbandonedPage)


# The errors already logged for the book being read in this thread. A setting
# Tesseract can't use fails every page the same way, and one line per page
# buried the message that says why; ``ocr_book`` starts each book afresh.
_logged_failures: ContextVar[Optional[set[str]]] = ContextVar("_logged_failures", default=None)


def _log_page_failure(page_index: int, filepath: str, error: str) -> None:
    seen = _logged_failures.get()
    if seen is not None and error in seen:
        logger.debug(f"OCR page {page_index + 1} failed for {filepath} the same way: {error}")
        return
    if seen is not None:
        seen.add(error)
    logger.error(
        f"OCR page {page_index + 1} failed for {filepath} - skipping it: {error}"
        + (" (later pages failing the same way are logged at debug level)" if seen is not None else "")
    )


class PdfExtractionCrashError(Exception):
    """The isolated extraction worker died (segfault, OOM-kill, or timeout).

    Raised by ``extract_text_isolated`` when the child process terminates
    without producing a result — e.g. a native crash inside MuPDF or an
    out-of-memory kill on a low-RAM host.  The caller marks the book failed so
    the file is skipped instead of crashing the server and re-looping the scan.
    """


def _fitz_open_with_timeout(
    filepath: str,
    timeout: int = _FITZ_TIMEOUT,
    should_stop: Optional[Callable[[], bool]] = None,
) -> "pymupdf.Document":
    """Open a PDF with PyMuPDF, raising TimeoutError if it hangs beyond `timeout` seconds.

    If `should_stop` callable is provided, the wait is interrupted early when it
    returns True, raising TimeoutError so the caller can exit cleanly.
    """
    result: list[Any] = [None]
    exc: list[Optional[Exception]] = [None]

    def _open() -> None:
        try:
            check_document(filepath)
            result[0] = pymupdf.open(filepath)
        except Exception as e:
            exc[0] = e

    t = threading.Thread(target=_open, daemon=True)
    t.start()
    deadline = timeout
    poll_interval = 0.5  # check stop flag every 500ms
    elapsed = 0.0
    while t.is_alive() and elapsed < deadline:
        t.join(poll_interval)
        elapsed += poll_interval
        if should_stop and should_stop():
            raise TimeoutError(f"pymupdf.open() aborted by stop request for {filepath}")
    if t.is_alive():
        raise TimeoutError(f"pymupdf.open() timed out after {timeout}s for {filepath}")
    if exc[0] is not None:
        raise exc[0]
    return result[0]


def extract_text_from_pdf(
    filepath: str,
    should_stop: Optional[Callable[[], bool]] = None,
    text_only: bool = False,
) -> tuple[list[dict], bool]:
    """Extract text from all pages of a PDF.

    Returns ``(pages, used_ocr)`` where ``pages`` is a list of
    ``{page, content}`` dicts and ``used_ocr`` is True if any page's text came
    from OCR rather than an embedded text layer.

    Pages with a text layer of their own are read directly. Pages with none, and
    pages carrying so little text that it reads as a running header rather than
    a text layer, are OCR'd when OCR is available (default image); otherwise
    they are left as they are, so a PDF with no extractable text yields an empty
    list — the caller then marks it ``image-only``.

    When ``text_only`` is True, OCR is skipped: image-only pages are left out and
    the book is queued for deferred OCR by the caller instead of being OCR'd
    inline (which could stall the scan for hours on a large scanned book).
    """
    from .. import pdf_worker

    pages = []
    used_ocr = False
    ocr_on = False if text_only else ocr.ocr_available()
    try:
        doc = _fitz_open_with_timeout(filepath, should_stop=should_stop)
        # A reflowable book (EPUB) paginates according to the layout box, so the
        # page numbers we write into the FTS index only line up with what the
        # reader renders if both use the shared layout (issue #373).
        from .formats import apply_reflow_layout

        apply_reflow_layout(doc)
        for i, page in enumerate(doc.pages()):
            if should_stop and should_stop():
                break
            page_text = page.get_text().strip()
            content = page_text
            # A page with only a header is read by OCR too, not just a blank
            # one - but its own text is kept when OCR manages less, so a page
            # can never come out of this with less text than it went in with.
            if ocr_on and pdf_worker.text_is_thin(page_text):
                scale = config.OCR_DPI / 72.0
                pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
                ocr_text = ocr.ocr_pixmap(pix, should_stop=should_stop) or ""
                if len(ocr_text) > len(content):
                    content = ocr_text
                    used_ocr = True
            if content:
                pages.append({"page": i + 1, "content": content})
        doc.close()
    except Exception as e:
        logger.error(f"Text extraction failed for {filepath}: {e}")
    return pages, used_ocr



def _kill_worker(proc: Any) -> None:
    """Kill a spawned worker *and anything it spawned*.

    ``Process.terminate()`` signals only the worker itself.  The OCR workers run
    the ``tesseract`` binary through pytesseract, so that binary is a grandchild
    of this process: terminating its parent leaves it running, reparented to
    init, still holding a core.  Abandoned pages therefore kept consuming CPU
    indefinitely, which starved the pages still being worked on and caused more
    of them to overrun the same budget.

    Workers call ``os.setsid()`` on start (see ``pdf_worker._prepare_worker``),
    so a worker's pid is also its process-group id and signalling that group
    reaches the grandchild.  Falls back to ``terminate()`` if the group cannot
    be confirmed, which is the old behaviour rather than a regression.
    """
    pid = getattr(proc, "pid", None)
    if pid and hasattr(os, "killpg") and hasattr(os, "getpgid"):
        try:
            if os.getpgid(pid) == pid:  # confirm setsid() took effect
                os.killpg(pid, signal.SIGKILL)
                return
        except (ProcessLookupError, PermissionError, OSError):
            pass  # gone already, or not ours — fall through
    try:
        proc.terminate()
    except Exception:  # pragma: no cover - the process is already gone
        pass


def extract_text_isolated(
    filepath: str,
    should_stop: Optional[Callable[[], bool]] = None,
    text_only: bool = False,
) -> tuple[list[dict], bool]:
    """Extract text from a PDF in a separate process, isolating native crashes.

    Returns ``(pages, used_ocr)`` exactly like ``extract_text_from_pdf``.  The
    extraction runs in a spawned child process; if that process dies without
    producing a result — a segfault inside MuPDF, an out-of-memory kill, or
    exceeding ``_EXTRACT_TIMEOUT`` — this raises ``PdfExtractionCrashError`` so
    the caller can mark the book failed and continue, instead of the whole
    worker crashing and re-looping the scan on restart.

    A cooperative ``should_stop`` cancels by terminating the child and raising
    TimeoutError, matching the abort semantics of the rest of the indexer.

    With ``text_only`` the child skips OCR (fast scan phase); image-only books
    return empty ``pages`` and are queued for deferred OCR by the caller.
    """
    from .. import pdf_worker

    fd, result_path = tempfile.mkstemp(prefix="grimoire_extract_", suffix=".pkl")
    os.close(fd)
    proc = _MP_CONTEXT.Process(target=pdf_worker.main, args=(filepath, result_path, text_only))
    try:
        proc.start()
        poll_interval = 0.5
        elapsed = 0.0
        while proc.is_alive() and elapsed < _EXTRACT_TIMEOUT:
            proc.join(poll_interval)
            elapsed += poll_interval
            if should_stop and should_stop():
                _kill_worker(proc)
                proc.join()
                raise TimeoutError(f"Text extraction aborted by stop request for {filepath}")

        if proc.is_alive():
            logger.error(f"Text extraction timed out after {_EXTRACT_TIMEOUT}s for {filepath}")
            _kill_worker(proc)
            proc.join()
            raise PdfExtractionCrashError(f"extraction timed out after {_EXTRACT_TIMEOUT}s")

        # Child exited.  A clean run left a result file; a crash (negative
        # exitcode = killed by signal, or nonzero without a result) did not.
        if os.path.getsize(result_path) == 0:
            code = proc.exitcode
            reason = (
                f"killed by signal {-code}"
                if code is not None and code < 0
                else f"exited with code {code}"
            )
            logger.error(f"Text extraction worker crashed ({reason}) for {filepath}")
            raise PdfExtractionCrashError(f"extraction worker {reason}")

        with open(result_path, "rb") as fh:
            return pickle.load(fh)
    finally:
        if proc.is_alive():
            _kill_worker(proc)
            proc.join()
        try:
            os.unlink(result_path)
        except OSError as e:
            # Temp result file may already be gone; only worth a debug note.
            logger.debug("Failed to remove temp result file %s: %s", result_path, e)


def ocr_page_isolated(
    filepath: str,
    page_index: int,
    should_stop: Optional[Callable[[], bool]] = None,
    dpi: int | None = None,
    languages: str | None = None,
) -> str:
    """OCR a single page in a spawned child, bounded by ``config.OCR_PAGE_TIMEOUT``.

    Returns the recognised text, or "" when the page is blank or the run was
    cancelled; never raises.  A page abandoned because it exceeded the budget,
    because its worker crashed, or because Tesseract failed on it (a language
    it can't load, issue #1010) comes back abandoned: ``OCR_PAGE_ABANDONED``, an
    empty, falsy string subclass, or for a Tesseract failure a ``FailedPage``
    holding the page's own text. Callers that just want the text are
    unaffected, while ``ocr_book`` can tell a skipped page from a blank one
    (``is_abandoned``) and count it.

    Isolation means a native OCR/MuPDF crash or a wedged page kills only this
    throwaway process; the caller checkpoints the page as done and moves on
    rather than losing the whole book or crashing the server.

    ``dpi`` overrides the rasterization resolution (per-book re-OCR); None uses
    the global ``OCR_DPI`` default. ``languages`` is the book's Tesseract
    language string (``ocr_language.book_languages``); None uses ``OCR_LANGUAGES``.
    """
    from .. import pdf_worker

    fd, result_path = tempfile.mkstemp(prefix="grimoire_ocr_", suffix=".pkl")
    os.close(fd)
    proc = _MP_CONTEXT.Process(
        target=pdf_worker.ocr_page_main,
        args=(filepath, page_index, languages or ocr.effective_languages(), result_path, dpi),
    )
    try:
        budget = config.OCR_PAGE_TIMEOUT
        proc.start()
        poll_interval = 0.5
        elapsed = 0.0
        # budget <= 0 means "no limit": keep polling so ``should_stop`` still
        # cancels, but never abandon the page for taking too long.
        while proc.is_alive() and (budget <= 0 or elapsed < budget):
            proc.join(poll_interval)
            elapsed += poll_interval
            if should_stop and should_stop():
                _kill_worker(proc)
                proc.join()
                return ""
        if proc.is_alive():
            logger.error(
                f"OCR page {page_index + 1} timed out after {budget:g}s for {filepath} - "
                f"skipping it. Raise OCR_PAGE_TIMEOUT to give slow pages more time."
            )
            _kill_worker(proc)
            proc.join()
            return OCR_PAGE_ABANDONED
        if os.path.getsize(result_path) == 0:
            logger.error(
                f"OCR page {page_index + 1} worker crashed (exit {proc.exitcode}) for {filepath}"
            )
            return OCR_PAGE_ABANDONED
        with open(result_path, "rb") as fh:
            result = pickle.load(fh)
        if isinstance(result, dict):  # pdf_worker.ocr_failure
            error = str(result.get("error") or "unknown error")
            _log_page_failure(page_index, filepath, error)
            return FailedPage(str(result.get("text") or ""), error)
        return result
    finally:
        if proc.is_alive():
            _kill_worker(proc)
            proc.join()
        try:
            os.unlink(result_path)
        except OSError as e:
            logger.debug("Failed to remove temp OCR result file %s: %s", result_path, e)


def ocr_book(
    book: Book,
    session: Session,
    should_stop: Optional[Callable[[], bool]] = None,
    on_page: Optional[Callable[..., None]] = None,
) -> str:
    """OCR one queued book page-by-page, checkpointing progress as it goes.

    Resumes from ``book.ocr_pages_done``: pages at or below that index were
    already OCR'd and committed to the FTS index in a prior run, so a restart or
    crash never loses work and never re-does a page.  Each recognised page is
    inserted into ``book_pages`` and ``ocr_pages_done`` is advanced and
    committed before moving on, so the whole-book 30-min wall no longer applies —
    a multi-hour scanned book makes steady, durable progress.

    Returns one of: ``"done"`` (all pages processed, book indexed), ``"stopped"``
    (cancelled via ``should_stop`` — resumable), ``"waiting"`` (Tesseract can't
    read it as things stand, so it is left queued untouched for the next run),
    or ``"error"`` (page count unreadable).  ``on_page(done, total)`` is called
    after each page for live status.
    """
    token = _logged_failures.set(set())
    try:
        return _ocr_book(book, session, should_stop, on_page)
    finally:
        _logged_failures.reset(token)


def clear_ocr_failures(book: Book) -> None:
    """Forget a book's run of unreadable OCR samples, so it starts counting afresh."""
    book.ocr_failed_runs = 0
    book.ocr_failed_languages = None


def _keep_own_text(book: Book, session: Session) -> int:
    """Index the text layer ``book`` carries itself; return how many pages hold text.

    For a book OCR gave up on: a scan with a few text pages keeps those pages
    searchable rather than losing them with the OCR. Nothing is kept when the
    file can't even be read for its text.
    """
    session.execute(text("DELETE FROM book_pages WHERE book_id = :bid"), {"bid": book.id})
    try:
        pages, _ = indexer.extract_text_isolated(book.filepath, text_only=True)
    except Exception as e:  # a crash or timeout: the book simply keeps no text
        logger.debug(f"OCR: no text layer kept for '{book.filename}': {e}")
        return 0
    for page in pages or []:
        session.execute(
            text(
                "INSERT INTO book_pages (book_id, page_number, content) "
                "VALUES (:bid, :pnum, :content)"
            ),
            {"bid": book.id, "pnum": page["page"], "content": page["content"]},
        )
    # Counted as the indexer counts them: a page holding only a running header
    # is not a page of text.
    from .. import pdf_worker

    return sum(1 for page in pages or [] if not pdf_worker.text_is_thin(page["content"]))


def _record_unreadable(book: Book, session: Session, languages: str, name: str) -> str:
    """Count a run in which every sampled page failed; give up after a few in a row.

    The failure is not a missing language - that is caught before sampling and
    leaves the book queued for as long as it takes - so it is something about
    the file itself, and sampling it again on every run would only repeat the
    same page renders and the same warning. Runs count only while the
    languages stay the same: different languages are a different attempt.
    """
    same = book.ocr_failed_languages == languages
    runs = (book.ocr_failed_runs or 0) + 1 if same else 1
    book.ocr_failed_runs = runs
    book.ocr_failed_languages = languages
    if runs < MAX_UNREADABLE_RUNS:
        logger.warning(
            f"Leaving '{name}' queued: Tesseract failed on every page sampled from it "
            f"(the error is above). It is tried again on the next run "
            f"({runs} of {MAX_UNREADABLE_RUNS})."
        )
        _commit(session, f"ocr unreadable '{book.filepath}'")
        return "waiting"
    # Taken out of the queue as processed, the way an image-only book is, so
    # the next library scan doesn't index and queue it all over again. What
    # its own text layer holds stays searchable.
    kept = _keep_own_text(book, session)
    book.ocr_pending = False
    book.ocr_pages_done = 0
    book.indexed = True
    book.index_failed = False
    book.index_error = OCR_FAILED
    book.text_pages = kept
    _commit(session, f"ocr failed '{book.filepath}'")
    logger.warning(
        f"Giving up on reading text from '{name}': Tesseract failed on every page "
        f"sampled from it in {runs} runs in a row. Re-OCR it from its menu, or change "
        f"OCR_LANGUAGES, to try again."
    )
    return "error"


def _ocr_book(
    book: Book,
    session: Session,
    should_stop: Optional[Callable[[], bool]],
    on_page: Optional[Callable[..., None]],
) -> str:
    try:
        page_count = indexer._book_page_count(book.filepath)
    except Exception as e:
        logger.error(f"OCR: cannot open '{book.filename}' to count pages: {e}")
        book.ocr_pending = False
        book.index_failed = True
        book.index_error = f"ocr open failed: {e}"[:500]
        _commit(session, f"ocr open-failed '{book.filepath}'")
        return "error"

    # Read in the book's own language when its metadata or file names one.
    from . import ocr_language, ocr_probe

    languages = ocr_language.book_languages(book)
    name = book.title or book.filename

    # Reading with no language Tesseract can load fails on every page, and the
    # book would be marked read with all of them skipped. Left queued, it is
    # read on its own once the setting or the language data is fixed.
    if not ocr.languages_usable(languages):
        logger.warning(
            f"Leaving '{name}' queued: Tesseract has no language data for {languages}. "
            f"It is read on the next run after OCR_LANGUAGES is fixed or the data is added."
        )
        return "waiting"

    # A thin text layer may be artwork rather than a scan: sample it first.
    if ocr_probe.should_sample(book):
        verdict = ocr_probe.probe(book, session, page_count, should_stop, languages=languages)
        if verdict == "stopped":
            return "stopped"
        if verdict == "unreadable":
            return _record_unreadable(book, session, languages, name)
        if book.ocr_failed_runs:
            # A sample read: the run of failures is over. Committed now, so a
            # stop before the first page is read can't leave the old count.
            clear_ocr_failures(book)
            _commit(session, f"ocr failures cleared '{book.filepath}'")
        if verdict == "artwork":
            return "done"

    start = book.ocr_pages_done or 0
    # Resuming keeps the skips already recorded, so the count is for the whole
    # book across restarts rather than just this pass.
    skipped = book.ocr_pages_skipped or 0
    dpi = book.ocr_dpi  # per-book override; None => global OCR_DPI default
    _where = f" (from page {start + 1})" if start else ""
    logger.info(
        f"Reading text from '{book.title or book.filename}' - {page_count} page(s){_where}…"
    )
    logger.debug(
        f"OCR: '{book.filename}' - {page_count} page(s), resuming at page {start + 1}, "
        f"languages={languages}"
        + (f" (dpi={dpi})" if dpi else "")
    )
    for i in range(start, page_count):
        if should_stop and should_stop():
            logger.debug(f"OCR: stop requested during '{book.filename}' at page {i + 1}")
            return "stopped"

        text_out = indexer.ocr_book_page_isolated_wrapper(
            book.filepath, i, should_stop, dpi=dpi, languages=languages
        )

        # A page cancelled mid-flight comes back empty; treat that as a stop, not a
        # processed page, so it isn't silently skipped forever on resume. Checked
        # here (not just at the top) because the OCR call can take up to the
        # per-page timeout, during which a stop may have been requested.
        if should_stop and should_stop():
            logger.debug(f"OCR: stop requested during '{book.filename}' at page {i + 1}")
            return "stopped"

        if is_abandoned(text_out):
            # Timed out, crashed or failed — already logged there. Counted so
            # the book can report how much of its text is actually missing
            # instead of claiming a clean read (issue #450).
            skipped += 1
            book.ocr_pages_skipped = skipped
        if text_out:
            # A failed page still keeps the text it had before OCR.
            session.execute(
                text(
                    "INSERT INTO book_pages (book_id, page_number, content) "
                    "VALUES (:bid, :pnum, :content)"
                ),
                {"bid": book.id, "pnum": i + 1, "content": text_out},
            )
        # Advance the checkpoint whether the page yielded text, was legitimately
        # blank, or was abandoned (crash/timeout in the isolated worker — already
        # logged there). The page is counted as processed exactly once and never
        # re-OCR'd on resume, so a single pathological page can't stall or loop the
        # book forever. Committed per page so a crash right after loses at most the
        # page in flight.
        book.ocr_pages_done = i + 1
        _commit(session, f"ocr page {i + 1} '{book.filepath}'")
        if on_page:
            on_page(i + 1, page_count)

    # All pages processed: the book is now indexed.  ``index_error='ocr'``
    # badges it in the UI as OCR-sourced (same convention as inline OCR).
    book.ocr_pending = False
    book.indexed = True
    book.index_failed = False
    book.index_error = "ocr"
    book.ocr_pages_skipped = skipped
    clear_ocr_failures(book)
    _commit(session, f"ocr done '{book.filepath}'")
    if skipped:
        # Say plainly that the book is only partly readable. Reporting a book as
        # searchable when most of its pages were abandoned is the failure mode
        # issue #450 reported — the timeout was tunable, but only once the user
        # knew it had fired at all, and nothing but container logs said so.
        logger.warning(
            f"Finished reading '{name}' - but {skipped} of {page_count} page(s) were skipped "
            f"(they exceeded OCR_PAGE_TIMEOUT, currently {config.OCR_PAGE_TIMEOUT:g}s, their "
            f"worker crashed, or Tesseract failed on them - the log above says which), so that "
            f"text is not searchable. If the pages timed out, raise OCR_PAGE_TIMEOUT and re-read "
            f"the book to recover them."
        )
    elif not _has_text(session, book.id):
        # Every page read, none of them holding a word: usually a scan too
        # coarse for Tesseract. "Now searchable" would promise what search
        # can't deliver (issue #1010).
        logger.warning(
            f"Finished reading '{name}', but no text was found on any of its {page_count} "
            f"page(s), so search won't find it. If it is a low-resolution scan, Re-OCR it "
            f"at a higher DPI."
        )
    else:
        logger.info(f"Finished reading '{name}' - it's now searchable.")
    return "done"


def _has_text(session: Session, book_id: str) -> bool:
    """Whether any page of the book is in the search index.

    Asked of the table rather than counted during the pass, since a resumed
    pass didn't see the pages an earlier one indexed.
    """
    row = session.execute(
        text("SELECT 1 FROM book_pages WHERE book_id = :bid LIMIT 1"), {"bid": book_id}
    ).first()
    return row is not None


# Indirection so tests can stub the isolated call without spawning subprocesses.
def ocr_book_page_isolated_wrapper(
    filepath: str,
    page_index: int,
    should_stop: Optional[Callable[[], bool]] = None,
    dpi: int | None = None,
    languages: str | None = None,
) -> str:
    return indexer.ocr_page_isolated(
        filepath, page_index, should_stop=should_stop, dpi=dpi, languages=languages
    )


def _book_page_count(filepath: str) -> int:
    """Page count for any book format (issues #180/#200/#373).

    Dispatches on the format family rather than assuming a fitz-openable file,
    so a comic archive counts its images and a text document counts its
    synthetic pages.
    """
    from . import comics, text_documents
    from .formats import TEXT_EXTS
    from .thumbnails import archive_ext

    arc_ext = archive_ext(filepath)
    if arc_ext in _COMIC_ARCHIVE_EXTS:
        return comics.page_count(filepath, arc_ext)
    if os.path.splitext(filepath)[1].lower() in TEXT_EXTS:
        return text_documents.text_page_count(filepath)
    # Read in the scan's helper process, which lays EPUB out in the reader's box
    # (issue #373): PyMuPDF holds the GIL while it opens a file.
    return indexer.document_page_count(filepath)


def _commit(session: Session, label: str) -> None:
    """Commit, rolling back if the database stays locked or rejects the row."""
    try:
        _db_call(session.commit, label, session)
    except (DatabaseBusyError, IntegrityError) as e:
        logger.error(f"DB error on commit ({label}): {e}")
        session.rollback()
