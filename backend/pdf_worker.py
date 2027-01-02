"""Standalone PDF text-extraction worker for the isolated extraction subprocess.

This module is the entry point run inside the spawned child process created by
``indexer.extract_text_isolated``.  It imports nothing from the rest of the
``backend`` package except ``config``, for its settings, and
``render.documents``: importing those does no file, database or network I/O and
doesn't load SQLAlchemy (issue #585), so a throwaway extraction process pays for neither.  Everything else here depends only
on ``pymupdf`` (always needed) and, when OCR is configured, ``PIL``/``pytesseract``.

Keep the extraction logic in ``run`` behaviourally identical to
``indexer.extract_text_from_pdf`` (the in-process reference used by tests and the
OCR fallback).  ``tests/test_pdf_worker.py`` guards against drift by asserting
the two produce the same output.
"""

import logging
import os
import pickle

import pymupdf

from . import config
from .render.documents import check_document

logger = logging.getLogger("grimoire.ocr")


class OcrPageFailed(Exception):
    """OCR failed on a page; ``text`` is what the page held before it was read.

    Carried back so a page whose only text is a running header keeps it even
    when Tesseract fails, as it did when a failure read as blank.
    """

    def __init__(self, cause: BaseException, text: str = "") -> None:
        super().__init__(str(cause))
        self.cause = cause
        self.text = text


def _ocr_settings() -> tuple[bool, str]:
    """The OCR settings from ``backend.config``.

    Returns ``(enabled, languages)``.  ``enabled`` also requires the tesseract
    binary to be importable and runnable, probed lazily so the slim image (no
    tesseract) simply skips OCR.
    """
    enabled, languages = config.OCR_ENABLED, config.OCR_LANGUAGES
    if not enabled:
        return False, languages
    try:
        import pytesseract

        pytesseract.get_tesseract_version()
        return True, languages
    except Exception:
        return False, languages


def text_is_thin(page_text: str) -> bool:
    """Whether a page's own text is too little to count as a text layer.

    A page carrying only a running header or a folio is not a text page: taken
    as one it made a scan look fully covered while almost none of it was
    searchable.  ``OCR_MIN_PAGE_CHARS`` is the bar; at 0 only a page with no
    text at all is thin, which is how this behaved before the setting existed.
    """
    stripped = page_text.strip()
    return not stripped or len(stripped) < config.OCR_MIN_PAGE_CHARS


def run(filepath: str, text_only: bool = False) -> tuple[list[dict], bool]:
    """Extract text from every page of ``filepath``.

    Returns ``(pages, used_ocr)`` matching ``indexer.extract_text_from_pdf``:
    pages with an embedded text layer are read directly; text-less pages are
    OCR'd when OCR is available, otherwise skipped.

    When ``text_only`` is True, OCR is skipped entirely — only the embedded text
    layer is read.  The deferred-OCR pipeline uses this for the fast scan phase:
    image-only pages come back missing (empty ``pages``), the caller queues the
    book for OCR, and OCR runs later page-by-page via ``ocr_page`` so a slow
    scanned book never blocks or times out the main scan.
    """
    pages: list[dict] = []
    used_ocr = False
    ocr_on = False if text_only else _ocr_settings()[0]
    languages = _ocr_settings()[1] if ocr_on else "eng"
    check_document(filepath)
    doc = pymupdf.open(filepath)
    try:
        for i, page in enumerate(doc.pages()):
            page_text = page.get_text().strip()
            content = page_text
            # A page with only a header is read by OCR too, not just a blank
            # one - but its own text is kept when OCR manages less, so a page
            # can never come out of this with less text than it went in with.
            if ocr_on and text_is_thin(page_text):
                try:
                    ocr_text = _ocr_page(page, languages)
                except Exception as exc:
                    # As ``ocr.ocr_image`` does in the in-process reference: say
                    # so, and the page keeps its own text.
                    logger.warning(f"Couldn't read text from page {i + 1}: {exc}")
                    ocr_text = ""
                if len(ocr_text) > len(content):
                    content = ocr_text
                    used_ocr = True
            if content:
                pages.append({"page": i + 1, "content": content})
    finally:
        doc.close()
    return pages, used_ocr


def ocr_page(filepath: str, page_index: int, languages: str, dpi: int | None = None) -> str:
    """OCR a single 0-based page of ``filepath``, returning stripped text.

    Used by the deferred-OCR worker's isolated subprocess so a native crash or
    hang while OCRing one page can't take down the server or the whole book —
    the parent checkpoints progress and resumes at the next page.  Returns ""
    for a page holding nothing at all, and raises ``OcrPageFailed`` (carrying
    the page's own text) when it can't be rendered or Tesseract fails on it, so
    the caller can tell a failed page from a blank one (issue #1010).

    Returns the text to index for the page, which is the better of the page's
    own text and what OCR reads from it:

    * a page with a text layer of its own is handed straight back, unread. It
      is not OCR'd — there is nothing to gain and it would cost a render.
    * a page whose text is only a running header, or which has none, is OCR'd,
      and its own text is returned anyway when OCR manages less.

    So a page can never come out of a pass holding less than it went in with.
    The caller indexes whatever comes back and indexes nothing for "", and every
    path that queues a book starts it with no search rows — ``index_book_text``
    drops the pages it extracted, ``requeue_image_only_books`` and Re-OCR clear
    them — so returning a page's own text here is what puts it in the index at
    all, and cannot duplicate anything already there.

    ``dpi`` overrides the resolution the page is rasterized at; None uses the
    global ``OCR_DPI`` default. Used by the per-book re-OCR flow to re-read a
    specific book at a sharper resolution.
    """
    check_document(filepath)
    doc = pymupdf.open(filepath)
    try:
        page = doc[page_index]
        embedded = page.get_text().strip()
        if not text_is_thin(embedded):
            return embedded
        try:
            ocr_text = _ocr_page(page, languages, dpi=dpi)
        except Exception as exc:
            raise OcrPageFailed(exc, embedded) from exc
        return ocr_text if len(ocr_text) > len(embedded) else embedded
    finally:
        doc.close()


def _ocr_scale(dpi: int | None = None) -> float:
    """Rasterization scale for OCR (72 DPI × scale). Mirrors backend.config default.

    Rendering is the CPU/memory-heavy half of OCR: a page's bitmap is
    ``(scale·width_pt) × (scale·height_pt) × 3`` bytes in memory. The default
    ``OCR_DPI=150`` (scale ≈ 2.08) is a good accuracy/cost balance for Tesseract;
    lower it (e.g. 100) to cut render time and per-process memory on small hosts,
    raise it (e.g. 300) for cleaner OCR on faint scans at higher cost.

    An explicit ``dpi`` (per-book override) wins over the ``OCR_DPI`` env default.
    """
    if dpi is not None:
        try:
            value = float(dpi)
        except (TypeError, ValueError):
            value = 150.0
    else:
        value = config.OCR_DPI
    value = max(72.0, min(value, 600.0))  # clamp to a sane range
    return value / 72.0


def _ocr_page(page: "pymupdf.Page", languages: str, dpi: int | None = None) -> str:
    """Render a page to an image and OCR it, returning stripped text.

    Raises when rendering or Tesseract fails - a language it can't load, say.
    Swallowing that made a failed page look exactly like a blank one.
    """
    from PIL import Image
    import pytesseract

    scale = _ocr_scale(dpi)
    pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
    image = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    return pytesseract.image_to_string(image, lang=languages).strip()


def ocr_failure(exc: BaseException) -> dict[str, str]:
    """What ``ocr_page_main`` pickles in place of text for a page that failed.

    ``error`` is the message: Tesseract's runs over several lines (which file it
    couldn't open, which language that was), so it is folded onto one and
    capped, to read as one log line in the parent. ``text`` is the page's own
    text, from an ``OcrPageFailed``.
    """
    cause = exc.cause if isinstance(exc, OcrPageFailed) else exc
    message = " ".join(str(cause).split()) or type(cause).__name__
    return {"error": message[:500], "text": getattr(exc, "text", "")}


def _prepare_worker() -> None:
    """Prepare a freshly spawned worker before it does any OCR.

    Both settings concern the ``tesseract`` binary this process goes on to run
    via pytesseract, which is a *grandchild* of the indexer and therefore
    invisible to it.

    * ``setsid`` makes this process a process-group leader, so the parent can
      signal the whole group when a page overruns its budget.
      ``Process.terminate()`` signals only this process; the tesseract
      grandchild survives it, is reparented to init, and keeps consuming CPU
      long after the page was abandoned.
    * ``OMP_THREAD_LIMIT`` caps Tesseract's OpenMP pool at one thread.  Its
      internal threading scales badly here: with several pages in flight each
      process claims every core, and measured on a 4-core host that turned a
      4.3s job into a 155s one which then timed out on 20 of 24 pages and
      indexed 426 characters instead of 18,249.  One thread per process;
      parallelism belongs at the page level, where the queue already has it.

    ``setdefault`` so an operator can still override the limit from the
    environment.
    """
    os.environ.setdefault("OMP_THREAD_LIMIT", "1")
    if hasattr(os, "setsid"):
        try:
            os.setsid()
        except OSError:
            # Already a group leader, or the platform declined. The parent
            # falls back to terminate(), i.e. today's behaviour.
            pass


def main(filepath: str, result_path: str, text_only: bool = False) -> None:
    """Subprocess entry point: extract and pickle ``(pages, used_ocr)`` to disk.

    Writing to a file rather than a pipe/queue avoids the deadlock where a child
    blocks writing a large payload the parent hasn't drained.  Any exception
    propagates and the process exits nonzero, which the parent treats as a
    crash — the result file is left empty so the parent can tell.
    """
    _prepare_worker()
    result = run(filepath, text_only=text_only)
    with open(result_path, "wb") as fh:
        pickle.dump(result, fh)


def ocr_page_main(
    filepath: str, page_index: int, languages: str, result_path: str, dpi: int | None = None
) -> None:
    """Subprocess entry point for OCRing a single page (deferred-OCR worker).

    Pickles the recognised text to ``result_path``, or ``ocr_failure``'s dict
    when the page couldn't be read, so the parent can log why and count the
    page as skipped.  A crash leaves the file empty, which the parent treats as
    a failed page too. ``dpi`` overrides the rasterization resolution (per-book
    re-OCR); None uses the global default.
    """
    _prepare_worker()
    result: str | dict[str, str]
    try:
        result = ocr_page(filepath, page_index, languages, dpi=dpi)
    except Exception as exc:
        result = ocr_failure(exc)
    with open(result_path, "wb") as fh:
        pickle.dump(result, fh)
