"""Optional OCR support for image-only PDFs.

Image-only PDFs (scanned pages with no embedded text layer) yield no text from
PyMuPDF's ``get_text()`` and are otherwise excluded from full-text search. When
Tesseract is available, the indexer renders each such page to an image and runs
it through OCR here so the recognised text can be added to the FTS index.

Everything is best-effort and degrades gracefully: on the ``-slim`` image the
tesseract binary is absent, ``ocr_available()`` returns False, and callers fall
back to the pre-OCR ``image-only`` behaviour. OCR is CPU-heavy and can hang on
pathological input, so ``ocr_image`` runs Tesseract in a daemon thread with a
timeout, mirroring the rest of the indexer.
"""

import logging
import threading
from typing import Any, Callable, Optional, cast

import pymupdf
from PIL import Image
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session

from . import config

logger = logging.getLogger("grimoire.ocr")

# Per-page OCR budget, from ``OCR_PAGE_TIMEOUT`` (seconds; 0 = no limit). Read
# live rather than bound at import so tests — and an operator restarting after a
# config change — get the current value. Scanned pages are slow; anything beyond
# the budget is treated as a hang and abandoned so a single bad page can't stall
# the whole scan.

# Cached result of the tesseract-binary probe (None = not yet probed).
_available: bool | None = None
# Cached ``tesseract --list-langs`` (None = not yet listed).
_installed: frozenset[str] | None = None


def _probe_tesseract() -> bool:
    """Return True if pytesseract is importable and the tesseract binary runs."""
    try:
        import pytesseract  # local import keeps startup light on slim images

        pytesseract.get_tesseract_version()
        return True
    except Exception as exc:  # ImportError, TesseractNotFoundError, etc.
        logger.debug(f"Tesseract not available: {exc}")
        return False


def ocr_available() -> bool:
    """Whether OCR can run: enabled in config AND tesseract is usable.

    The tesseract probe is cached after the first call; ``OCR_ENABLED`` and
    ``OCR_CONCURRENCY`` are read live so tests can toggle them without clearing
    the cache. ``OCR_CONCURRENCY == 0`` is a runtime off switch, equivalent to
    ``OCR_ENABLED=false``.
    """
    global _available
    if not config.OCR_ENABLED or config.OCR_CONCURRENCY == 0:
        return False
    if _available is None:
        _available = _probe_tesseract()
        if _available:
            logger.info(f"Text recognition for scanned books is on (languages: {config.OCR_LANGUAGES}).")
            _check_languages()
        else:
            logger.info("Text recognition for scanned books is off - Tesseract isn't installed.")
    return _available


def _check_languages() -> None:
    """Log an error for each ``OCR_LANGUAGES`` entry Tesseract has no data for.

    Tesseract drops a language it can't load and reads with the rest, and with
    none left it reads nothing at all. Either way nothing else would say so,
    since a page it failed on looks just like a blank one (issue #1010).
    Silent when the installed list can't be had: there is nothing to check
    against.
    """
    installed = installed_languages()
    if not installed:
        return
    configured = [c for c in config.OCR_LANGUAGES.split("+") if c]
    missing = [c for c in configured if c not in installed]
    if not missing:
        return
    usable = [c for c in configured if c in installed]
    have = "+".join(sorted(installed - {"osd"})) or "none"
    it = "it" if len(missing) == 1 else "them"
    if usable:
        logger.error(
            f"OCR_LANGUAGES names {'+'.join(missing)}, but Tesseract has no language data "
            f"for {it}, so scanned books are read with {'+'.join(usable)} only. Installed: "
            f"{have}. Add the missing traineddata, or take it out of OCR_LANGUAGES."
        )
    else:
        logger.error(
            f"Tesseract has no language data for any of OCR_LANGUAGES ({config.OCR_LANGUAGES}), "
            f"so scanned books can't be read. Installed: {have}. Codes are joined with +, "
            f"e.g. eng+deu."
        )


def languages_usable(languages: str) -> bool:
    """Whether Tesseract can load at least one of the ``+``-joined ``languages``.

    It reads with whichever of them it can load and fails outright only when
    there are none. True when the installed list can't be had: Tesseract is
    left to try, as it always was.
    """
    installed = installed_languages()
    return not installed or any(c in installed for c in languages.split("+") if c)


def reset_availability_cache() -> None:
    """Clear the cached tesseract probe and language list (used by tests)."""
    global _available, _installed
    _available = None
    _installed = None


def effective_languages() -> str:
    """The Tesseract language string to OCR with (mirrors ``config.OCR_LANGUAGES``)."""
    return config.OCR_LANGUAGES


def installed_languages() -> frozenset[str]:
    """The Tesseract languages whose traineddata is installed; empty when unknown.

    Listed once and cached: the set only changes when tessdata is remounted,
    which means a restart. A failure is cached too, as an empty set, so a
    broken install is asked once rather than for every book.
    """
    global _installed
    if _installed is None:
        try:
            import pytesseract

            _installed = frozenset(pytesseract.get_languages(config=""))
        except Exception as exc:  # ImportError, TesseractNotFoundError, etc.
            logger.debug(f"Could not list Tesseract languages: {exc}")
            _installed = frozenset()
    return _installed


def requeue_image_only_books(session: Session) -> int:
    """Queue books previously marked ``image-only`` for deferred OCR.

    Called on startup: when OCR has become available (e.g. after upgrading from
    the slim image or enabling OCR), previously-skipped image-only PDFs are moved
    into the deferred-OCR queue (``ocr_pending=1``) with their page checkpoint
    reset, rather than OCR'd inline during the next scan. Only PDFs: an
    image-only EPUB or DjVu can't be OCR'd, and queuing one would leave it
    pending for good. No-op — returning 0 —
    when OCR is unavailable, so slim installs never churn. Returns the number
    queued.
    """
    if not ocr_available():
        return 0

    from sqlalchemy import text as _sql_text

    # A DML statement's result is a CursorResult; Session.execute is typed as the base Result.
    result = cast(CursorResult[Any], session.execute(
        _sql_text(
            "UPDATE books SET ocr_pending = TRUE, ocr_pages_done = 0, ocr_pages_skipped = 0, "
            "indexed = FALSE, index_failed = FALSE, index_error = '' "
            "WHERE index_error = 'image-only' AND mime_type = 'application/pdf'"
        )
    ))
    count = result.rowcount or 0
    if count:
        session.commit()
        logger.info(f"Queued {count} scanned book(s) to read text from on the next scan.")
    return count


def requeue_failed_books(session: Session) -> int:
    """Put back in the OCR queue books given up on under different languages.

    A book is taken out of the queue (``index_error = 'ocr-failed'``) after
    several runs in a row in which every page sampled from it failed, and
    records the languages those runs used. Called on startup: when the
    languages it would be read with now differ - ``OCR_LANGUAGES`` changed, or
    the book's own language did - it is a new attempt, so it is queued again
    with its count cleared. Returns the number queued; 0 when OCR is unavailable.
    """
    if not ocr_available():
        return 0

    from sqlalchemy import text as _sql_text

    from .indexer import OCR_FAILED, clear_ocr_failures, ocr_language
    from .models import Book

    count = 0
    for book in session.query(Book).filter(
        Book.index_error == OCR_FAILED, Book.mime_type == "application/pdf"
    ):
        if ocr_language.book_languages(book) == book.ocr_failed_languages:
            continue
        # The text layer it kept goes: the OCR pass reads every page again,
        # keeping a page's own text wherever it has some.
        session.execute(_sql_text("DELETE FROM book_pages WHERE book_id = :bid"), {"bid": book.id})
        book.ocr_pending = True
        book.ocr_pages_done = 0
        book.ocr_pages_skipped = 0
        book.indexed = False
        book.index_error = ""
        clear_ocr_failures(book)
        count += 1
    if count:
        session.commit()
        logger.info(
            f"Queued {count} scanned book(s) OCR had given up on to read again with the "
            f"new languages."
        )
    return count


def _ocr_task(image: Image.Image, result: list, exc: list) -> None:
    """Worker executed in a daemon thread by ocr_image."""
    try:
        import pytesseract

        result[0] = pytesseract.image_to_string(image, lang=effective_languages())
    except Exception as e:
        exc[0] = e


def ocr_image(image: Image.Image, should_stop: Optional[Callable[[], bool]] = None) -> str:
    """Run OCR on a PIL image, returning the recognised text (stripped).

    Runs in a daemon thread with a timeout so a wedged OCR call can't hang the
    scan. Returns "" on timeout, error, or empty result — never raises.
    """
    budget = config.OCR_PAGE_TIMEOUT
    result = [None]
    exc = [None]
    t = threading.Thread(target=_ocr_task, args=(image, result, exc), daemon=True)
    t.start()
    poll_interval = 0.5
    elapsed = 0.0
    # budget <= 0 means "no limit": keep polling so ``should_stop`` is still
    # honoured, but never give up on the page.
    while t.is_alive() and (budget <= 0 or elapsed < budget):
        t.join(poll_interval)
        elapsed += poll_interval
        if should_stop and should_stop():
            logger.debug("OCR aborted by stop request")
            return ""
    if t.is_alive():
        logger.warning(f"Gave up reading a page after {budget:g}s - skipping it.")
        return ""
    if exc[0] is not None:
        logger.warning(f"Couldn't read text from a page: {exc[0]}")
        return ""
    return (result[0] or "").strip()


def ocr_pixmap(pixmap: "pymupdf.Pixmap", should_stop: Optional[Callable[[], bool]] = None) -> str:
    """Run OCR on a PyMuPDF pixmap by converting it to a PIL image first."""
    try:
        image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
    except Exception as exc:
        logger.error(f"Could not convert page pixmap for OCR: {exc}")
        return ""
    return ocr_image(image, should_stop=should_stop)
