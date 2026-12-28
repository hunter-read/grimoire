"""Creating and refreshing a single ``Book`` row.

Split out of ``books.py`` (which was 865 lines) so the tree walk there stays
about folder structure and this stays about one file's record.

``_register_book`` is the single insert/update point for a ``Book``. It owns the
change-detection rules — an unchanged signature short-circuits before hashing,
a changed hash under an unchanged path is a *replacement* rather than a new
book — so no caller has to re-derive when a rescan is allowed to skip work.

Patch-safety: ``generate_thumbnail`` and ``document_page_count`` are stubbed
by tests via ``patch("backend.indexer.…")`` and so are called through the
package namespace (``indexer.NAME``).
"""
import logging
from pathlib import Path
from typing import AbstractSet, Any, Optional

from sqlalchemy.exc import IntegrityError

from backend import indexer  # package namespace, for patch-sensitive calls
from . import comics, text_documents
from ..services.filename_rules.folders import read_filename
from ._context import _ScanContext, _title_from_filename, path_hash
from ._db import DatabaseBusyError, _db_call
from .categories import agnostic_category, guess_category
from .factions import link_folder_factions, place_wargame_book
from .constants import (
    IMAGE_EXTS,
    TEXT_DOC_EXTS,
    UNCATEGORIZED,
    _COMIC_ARCHIVE_EXTS,
)
from .formats import can_thumbnail, has_page_count, mime_for_ext
from .hashing import (
    apply_signature,
    changed_content,
    file_signature,
    hash_file,
    signature_matches,
)
from .added_dates import added_at_for_insert
from .metadata import _apply_opf_to_book, _find_opf_meta
from .thumbnails import archive_ext, archive_mime
from ..models import Book, GameSystem
from ..models.game_types import GAME_TYPE_TTRPG, GAME_TYPE_WARGAME
from ..services import tag_service

logger = logging.getLogger("grimoire.indexer")


def _derive_category(
    system_category_off: bool,
    is_special_collection: bool,
    relative_path: str,
    system_depth: int,
    kept: AbstractSet[str] = frozenset(),
) -> str:
    """The category slug for a book, given how its owning system infers them.

    ``kept`` is passed on to ``agnostic_category`` for a special collection.
    """
    if system_category_off:
        return UNCATEGORIZED
    if is_special_collection:
        return agnostic_category(relative_path, system_depth, kept)
    return guess_category(relative_path, system_depth)


def _place_book(
    ctx: _ScanContext,
    system: GameSystem,
    system_category_off: bool,
    is_special_collection: bool,
    relative_path: str,
    system_depth: int,
) -> tuple[str, list[str]]:
    """``(category, faction chain)`` for a book, read from its folders.

    Wargame books are read with the wargame vocabulary, which also finds the
    factions they are filed under (``factions.place_wargame_book``). Everything
    else - role-playing books, and wargame systems that opted out of folder
    inference or are a special collection - has a category and no factions.
    """
    if (
        system.game_type == GAME_TYPE_WARGAME
        and not system_category_off
        and not is_special_collection
    ):
        return place_wargame_book(relative_path, system_depth, ctx.library_path)
    category = _derive_category(
        system_category_off,
        is_special_collection,
        relative_path,
        system_depth,
        ctx.kept_categories() if is_special_collection else frozenset(),
    )
    return category, []


def _refresh_signature(ctx: _ScanContext, record: Any, filepath: str) -> tuple[bool, bool]:
    """Update ``record``'s stat signature/hash. Returns ``(contents_changed, wrote)``.

    The cheap gate that keeps rescans affordable. When ``(mtime, size)`` still
    matches what we stored, this returns immediately having read no file content
    and written nothing — the common case for every file in the library on every
    scan, and the reason a rescan stays as fast as it is today.

    Only a stat mismatch (or a row that has never been hashed) triggers a read, and
    only a *differing digest* counts as a change: a touched-but-identical file, or a
    network mount reporting a coarse mtime, costs one hash and nothing more.

    A first-time backfill reports ``changed=False``. Rows created before content
    hashing existed have no stored digest, and treating that as a change would
    re-render the entire library on the first scan after upgrading.
    """
    signature = file_signature(filepath)
    if signature is None:
        return False, False
    mtime, size = signature
    if signature_matches(record, mtime, size):
        return False, False

    new_hash = hash_file(filepath, should_stop=ctx.should_stop)
    changed = changed_content(record, new_hash)
    apply_signature(record, mtime, size, new_hash)
    return changed, True


def _handle_replaced_book(ctx: _ScanContext, book: Book, filepath: str, filename: str) -> None:
    """Reset a book whose file was replaced in place so the scan rebuilds it.

    Everything derived from the old bytes is dropped (page renders, open handle,
    search rows, thumbnail), then the completeness flags the scan keys off are
    cleared so the normal thumbnail / page-count / indexing phases regenerate it.
    Without the reset the file would keep its stale page count and cover, because
    those phases only run when their flag says the work is outstanding.
    """
    from ..services.content_cache import invalidate_book_content

    logger.info(f"Contents changed on disk, re-indexing: {filename}")
    thumb_path = ctx.thumb_path("books", book.title, filepath) if book.has_thumbnail else None
    invalidate_book_content(book.id, filepath, db=ctx.session, thumb_path=thumb_path)

    book.has_thumbnail = False
    book.page_count = 0
    book.indexed = False
    book.index_failed = False
    book.index_error = ""
    book.scan_failed = False
    book.ocr_pending = False
    book.ocr_pages_done = 0
    book.ocr_pages_skipped = 0
    ctx.stats["replaced_books"] = ctx.stats.get("replaced_books", 0) + 1


# The columns ``_registered_and_complete`` reads, which is all a rescan of an
# unchanged book needs from the database.
SKIP_COLUMNS = (
    Book.id,
    Book.filepath,
    Book.game_system_id,
    Book.scan_failed,
    Book.has_thumbnail,
    Book.page_count,
    Book.index_error,
    Book.file_mtime,
    Book.file_size,
    Book.content_hash,
)


def _has_cover(ctx: _ScanContext, book: Any, filepath: str) -> bool:
    """Whether the book's generated cover was made and its file is still there."""
    return bool(book.has_thumbnail) and path_hash(filepath) in ctx.thumbnail_hashes("books")


def _registered_and_complete(
    ctx: _ScanContext, row: Any, system: GameSystem, filepath: str, ext: str, arc_ext: str
) -> bool:
    """Whether ``_register_book`` would leave this registered book exactly as it is.

    Asked of the looked-up columns (``SKIP_COLUMNS``) so the common case - a
    book nothing has happened to - never loads the row. Each test is one
    ``_register_book`` makes before it writes anything; any that might lead to a
    write answers False, and the book goes through ``_register_book`` in full.
    """
    if row.game_system_id != system.id or ctx.metadata_mode in ("missing", "replace"):
        return False
    signature = file_signature(filepath)
    # An unstattable file is not refreshed there either.
    if signature is not None and not signature_matches(row, *signature):
        return False
    if row.scan_failed:
        return True
    thumbnailable = ext in IMAGE_EXTS or can_thumbnail(ext) or arc_ext in _COMIC_ARCHIVE_EXTS
    countable = has_page_count(ext) or arc_ext in _COMIC_ARCHIVE_EXTS
    if thumbnailable and not _has_cover(ctx, row, filepath):
        return False
    if countable and row.page_count == 0 and not row.index_error:
        return False
    # An image book still at page_count 0 is corrected to 1 on its way past.
    return not (ext in IMAGE_EXTS and row.page_count == 0)


def _register_book(
    ctx: _ScanContext,
    existing: Optional[Book],
    system: GameSystem,
    system_name: str,
    system_category_off: bool,
    is_special_collection: bool,
    root: str,
    filename: str,
    filepath: str,
    relative_path: str,
    ext: str,
    arc_ext: str,
    system_depth: int = 2,
) -> tuple[Optional[Book], bool, bool]:
    """Insert or resume a single book row.

    Returns ``(book, needs_thumbnail, needs_page_count)``; ``book`` is None when
    the file should be skipped (already complete, stat failure, or a DB error).
    """
    session = ctx.session
    stats = ctx.stats
    if existing:
        # A book's owning system can change without the file moving: turning a
        # folder into a container (issues #261/#262) re-homes its contents from
        # the container row onto the new per-game child systems. Books are keyed
        # by filepath, so without this they would stay attached to the old system
        # and simply vanish from the UI.
        if existing.game_system_id != system.id:
            logger.info(
                f"Re-homing '{filename}' from its previous system to '{system_name}'"
            )
            existing.game_system_id = system.id
            existing.game_type = system.game_type or GAME_TYPE_TTRPG
            # With folder-name inference off the folders name no category, so
            # the one the book has stands rather than turning Uncategorized
            # (issue #1112).
            if not system_category_off:
                existing.category, chain = _place_book(
                    ctx,
                    system,
                    system_category_off,
                    is_special_collection,
                    relative_path,
                    system_depth,
                )
                if chain:
                    link_folder_factions(session, existing, system, chain)
            try:
                _db_call(session.commit, f"commit re-home '{filepath}'", session)
                stats["updated_books"] += 1
            except (DatabaseBusyError, IntegrityError) as e:
                logger.error(f"DB error re-homing '{filename}': {e}")
                session.rollback()
        # Re-apply sidecar metadata to already-indexed books when
        # requested (modes "missing"/"replace") — see _apply_opf_to_book.
        if ctx.metadata_mode in ("missing", "replace"):
            opf_meta = _find_opf_meta(root, filename)
            changed = _apply_opf_to_book(existing, opf_meta, ctx.metadata_mode)
            # OPF ``tags`` are shared tags (issue #235), applied via the service.
            # In "missing" mode only fill when the book has no tags yet.
            opf_tags = opf_meta.get("tags")
            if opf_tags:
                current = tag_service.display_tags_for_resource(session, "book", existing.id)
                if ctx.metadata_mode == "replace" or not current:
                    tag_service.set_resource_tags(session, "book", existing.id, opf_tags)
                    changed = True
            if changed:
                logger.debug(f"Refreshing metadata for '{filename}' (mode={ctx.metadata_mode})")
                try:
                    _db_call(session.commit, f"commit metadata refresh '{filepath}'", session)
                    stats["updated_books"] += 1
                except (DatabaseBusyError, IntegrityError) as e:
                    logger.error(f"DB error refreshing metadata for '{filename}': {e}")
                    session.rollback()
        # Detect an in-place replacement before the completeness checks below:
        # those only ask whether work is *outstanding*, so a fully-indexed book
        # whose bytes were swapped would otherwise be skipped forever.
        replaced, wrote_signature = _refresh_signature(ctx, existing, filepath)
        if replaced:
            _handle_replaced_book(ctx, existing, filepath, filename)
        if wrote_signature:
            try:
                _db_call(session.commit, f"commit signature '{filepath}'", session)
            except (DatabaseBusyError, IntegrityError) as e:
                logger.error(f"DB error saving file signature for '{filename}': {e}")
                session.rollback()

        if existing.scan_failed and not replaced:
            logger.debug(f"Already registered, skipping: {filename}")
            return None, False, False
        # Non-comic archives stay opaque. Asking the format table here is what
        # backfills books registered before their format was supported: an EPUB
        # scanned by an older build sits at has_thumbnail=0/page_count=0 and
        # picks both up on the next rescan (issues #180/#200/#373).
        thumbnailable = ext in IMAGE_EXTS or can_thumbnail(ext) or arc_ext in _COMIC_ARCHIVE_EXTS
        countable = has_page_count(ext) or arc_ext in _COMIC_ARCHIVE_EXTS
        needs_thumbnail = thumbnailable and not _has_cover(ctx, existing, filepath)
        if needs_thumbnail:
            # A cover whose file has gone: said so until it is made again.
            existing.has_thumbnail = False
        needs_page_count = countable and existing.page_count == 0 and not existing.index_error
        if ext in IMAGE_EXTS and existing.page_count == 0:
            existing.page_count = 1
        if not needs_thumbnail and not needs_page_count:
            logger.debug(f"Already registered, skipping: {filename}")
            return None, False, False
        logger.debug(f"Resuming incomplete scan for: {filename}")
        return existing, needs_thumbnail, needs_page_count

    category, chain = _place_book(
        ctx, system, system_category_off, is_special_collection, relative_path, system_depth
    )
    title = _title_from_filename(filename)
    # What the folder's naming pattern reads out of the filename, if it has one
    # and the name fits it. A sidecar's metadata still wins: it was written
    # about this file on purpose, while a pattern is a rule about many.
    named = read_filename(ctx.naming_rules(), relative_path, filename)

    signature = file_signature(filepath)
    if signature is None:
        logger.warning(f"Cannot stat file, skipping: {filepath}")
        return None, False, False
    file_mtime, file_size = signature
    # Hash new files once, here. This is the only unconditional read, and it pays
    # for both halves of the feature: later scans compare against it to spot an
    # in-place replacement, and _reconcile_missing matches on it to recognise a
    # file that was moved rather than deleted (issue #284).
    content_hash = hash_file(filepath, should_stop=ctx.should_stop)

    # Check sibling <stem>.opf first, then Calibre's metadata.opf in the same dir.
    opf_meta = _find_opf_meta(root, filename)
    if opf_meta:
        logger.debug(f"Applying OPF metadata to '{filename}'")

    book = Book(
        game_system_id=system.id,
        title=opf_meta.get("title") or named.get("title") or title,
        filename=filename,
        filepath=filepath,
        relative_path=relative_path,
        category=category,
        game_type=system.game_type or GAME_TYPE_TTRPG,
        file_size=file_size,
        file_mtime=file_mtime,
        content_hash=content_hash,
        # Extensions with a known book format (PDF/EPUB/DjVu/text/comic) get
        # their canonical MIME from the format table. Before this, only ".pdf"
        # was special-cased and an .epub fell through to the image branch as
        # "image/epub", which is what routed it away from indexing (issue #373).
        mime_type=(
            format_mime
            if (format_mime := mime_for_ext(ext))
            else archive_mime(arc_ext)
            if arc_ext
            else f"image/{ext[1:]}"
        ),
        authors=opf_meta.get("authors") or named.get("authors"),
        description=opf_meta.get("description"),
        publisher=opf_meta.get("publisher") or named.get("publisher"),
        year=opf_meta.get("year") or named.get("year"),
        isbn=opf_meta.get("isbn") or named.get("isbn", ""),
        product_code=opf_meta.get("product_code") or named.get("product_code", ""),
        language=opf_meta.get("language", ""),
        version=named.get("version", ""),
        added_at=added_at_for_insert(ctx.date_inserts),
    )

    # Commit the book record first so that if a subsequent
    # hang kills the worker, the file is already in the DB and
    # won't be re-processed on the next startup scan.
    session.add(book)
    logger.debug(f"DB: committing new book '{filename}'")
    try:
        _db_call(session.commit, f"commit book '{filepath}'", session)
        ctx.inserted_ids.add(book.id)
        # OPF ``subjects`` become shared tags on the book (issue #235).
        opf_tags = opf_meta.get("tags")
        if opf_tags:
            tag_service.set_resource_tags(session, "book", book.id, opf_tags)
            _db_call(session.commit, f"commit tags '{filepath}'", session)
        if chain:
            link_folder_factions(session, book, system, chain)
            _db_call(session.commit, f"commit factions '{filepath}'", session)
        stats["new_books"] += 1
        logger.info(f"Added book: {book.title} ({category}) in {system_name}")
    except DatabaseBusyError as e:
        logger.error(f"DB error: {e} - rolling back '{filename}'")
        session.rollback()
        stats["errors"] += 1
        return None, False, False
    except IntegrityError:
        session.rollback()
        logger.debug(f"Book already exists, skipping: {filepath}")
        return None, False, False
    # Non-comic archives stay opaque: no cover, no page count. Everything else
    # asks the format table rather than testing for ".pdf" (issues #180/#200/#373).
    needs_thumbnail = ext in IMAGE_EXTS or can_thumbnail(ext) or arc_ext in _COMIC_ARCHIVE_EXTS
    needs_page_count = has_page_count(ext) or arc_ext in _COMIC_ARCHIVE_EXTS
    if ext in IMAGE_EXTS:
        book.page_count = 1
    return book, needs_thumbnail, needs_page_count


def _do_book_thumbnail(
    ctx: _ScanContext,
    book: Book,
    filepath: str,
    filename: str,
    thumb_path: str,
    *,
    last_step: bool = False,
) -> None:
    """Make the book's cover. ``last_step`` when no page count is to follow it,
    as for an image: the book's scan then ends here."""
    session = ctx.session
    # Set scan_failed before the potentially-hanging operation.
    # If the worker is killed mid-hang this flag persists, preventing
    # the file from being retried on the next scan. A clean cancel
    # clears it below so the file is resumed normally next time.
    book.scan_failed = True
    try:
        _db_call(session.commit, f"commit scan_failed '{filepath}'", session)
    except (DatabaseBusyError, IntegrityError) as e:
        logger.error(f"DB error writing scan_failed for '{filename}': {e}")
        session.rollback()
    logger.debug(f"Generating thumbnail: {filepath}")
    if indexer.generate_thumbnail(filepath, thumb_path, should_stop=ctx.should_stop):
        book.has_thumbnail = True
        ctx.note_thumbnail("books", filepath)
    if last_step:
        # It came back, whether or not with a cover, so nothing died. Left set,
        # the flag would have every later scan skip the book, and a cover lost
        # since, or not made this time, would never be tried again.
        book.scan_failed = False
    if ctx.stop_requested():
        # Cancelled — clear the flag so the file is resumed next scan.
        book.scan_failed = False
    try:
        _db_call(session.commit, f"commit thumbnail '{filepath}'", session)
    except (DatabaseBusyError, IntegrityError) as e:
        logger.error(f"DB error saving thumbnail for '{filename}': {e}")
        session.rollback()


def _do_book_page_count(ctx: _ScanContext, book: Book, filepath: str, filename: str) -> None:
    session = ctx.session
    stats = ctx.stats
    if not book.scan_failed:
        book.scan_failed = True
        try:
            _db_call(session.commit, f"commit scan_failed '{filepath}'", session)
        except (DatabaseBusyError, IntegrityError) as e:
            logger.error(f"DB error writing scan_failed for '{filename}': {e}")
            session.rollback()
    logger.debug(f"Reading page count: {filepath}")
    ext = Path(filepath).suffix.lower()
    arc_ext = archive_ext(filepath)
    try:
        if arc_ext in _COMIC_ARCHIVE_EXTS:
            # A comic's "pages" are the image members inside the archive.
            book.page_count = comics.page_count(filepath, arc_ext)
        elif ext in TEXT_DOC_EXTS:
            # Text formats have no intrinsic pages; the count is whatever the
            # shared pagination produces, so it matches the reader exactly.
            book.page_count = text_documents.text_page_count(filepath)
        else:
            # Read in the scan's helper process: PyMuPDF holds the GIL while it
            # opens a file, which froze the server on a heavy one. The helper
            # lays EPUB out in the reader's box first (issue #373).
            book.page_count = indexer.document_page_count(filepath, should_stop=ctx.should_stop)
        logger.debug(f"Page count: {book.page_count} pages in '{filename}'")
        book.scan_failed = False
        _db_call(session.commit, f"commit page_count '{filepath}'", session)
    except Exception as e:
        if ctx.stop_requested():
            # Cancelled — clear the flag so the file is resumed next scan.
            book.scan_failed = False
        else:
            logger.error(f"Could not read page count for '{filename}': {e}")
            book.index_error = str(e)[:500]
            stats["errors"] += 1
        try:
            _db_call(session.commit, f"commit scan_failed '{filepath}'", session)
        except (DatabaseBusyError, IntegrityError) as e2:
            logger.error(f"DB error saving index_error for '{filename}': {e2}")
            session.rollback()
