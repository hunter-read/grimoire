"""Core book CRUD and file-serving endpoint handlers."""
import os
from datetime import datetime
from typing import Literal, Optional

from fastapi import BackgroundTasks, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session
from fastapi.responses import Response
from sqlalchemy import text

from .._user_files import serve_user_file
from ...http_headers import content_disposition
from ...auth import CurrentUser, get_current_user, require_gm_or_admin
from ...clock import to_naive_utc
from ...codex import collection as codex_collection
from ...config import _PAGE_CACHE_HEADERS, get_db, logger, release_connection
from ...security import SAME_ORIGIN_FRAME_HEADERS

from ...file_cache import etag_matches
from ...indexer import clear_ocr_failures, reocr_applies
from ...indexer.formats import can_index
from ...metadata import export as sidecar_export
from ...metadata import settings as sidecar_settings
from ...models import Book
from ...models.base import utc_iso
from ...models.game_types import GAME_TYPE_TTRPG
from ...services import (
    access_control,
    book_links,
    bulk_service,
    library_fs,
    tag_service,
    variants,
)
from ...services.content_cache import content_token
from ...services.factions import factions_for_books
from ...services.reader_paths import ReaderPaths
from ...services.systems import (
    book_relative_path,
    visible_book_system,
    visible_systems_by_id,
)
from .._browse import MAX_OFFSET
from .._bulk_schemas import BulkAddTags
from ...services.media.access import guest_visible_variants
from ._helpers import LEVEL_KEPT_DETAIL, get_visible_book, keeps_access_level
from ...services.media.access import allow_explicit
from ...services.books.access import (
    assert_book_access,
    can_read_book,
    enforce_campaign_visibility,
    pop_access_level,
)
from ...services.books import covers as book_covers
from ...services.books.documents import invalidate_book_cache
from ...services.books.explicit import is_explicit_book, not_explicit_clause
from ._schemas import BOOK_CLEARABLE, BookBulkUpdate, BookUpdate

# OCR DPI bounds, mirroring backend.config._read_ocr_dpi clamping.
_OCR_DPI_MIN = 72
_OCR_DPI_MAX = 600


def _refresh_sidecars(db: Session, book_ids: list[str]) -> None:
    """Update sidecars for books whose metadata just changed (issue #300).

    Called after the bulk services have committed. Skips the query entirely when
    export is off, which is the default and the common case.
    """
    if not book_ids or not sidecar_settings.export_enabled(db):
        return
    for book in db.query(Book).filter(Book.id.in_(book_ids)).all():
        sidecar_export.refresh_existing_safe(db, book)


def _list_order(sort: str, order: Optional[str]) -> list:
    """ORDER BY clauses for ``list_books``.

    ``added_at`` defaults to newest first - the order a "what's new" poller
    wants - and ``title`` to A-Z. Books with no recorded ``added_at`` sort last
    in either direction rather than flipping to the top on ascending, and the
    title tie-break keeps pagination stable across books added in one scan.
    """
    if sort == "added_at":
        column = Book.added_at.asc() if order == "asc" else Book.added_at.desc()
        return [Book.added_at.is_(None), column, Book.title, Book.id]
    title = Book.title.desc() if order == "desc" else Book.title
    return [title, Book.id]


def list_books(
    system_id: Optional[str] = None,
    category: Optional[str] = None,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0, le=MAX_OFFSET),
    sort: Literal["title", "added_at"] = "title",
    order: Optional[Literal["asc", "desc"]] = None,
    added_since: Optional[datetime] = None,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    # The categories a link files books under on a shelf (issue #1062) belong to
    # that system, so they apply only when the caller can see it. Otherwise its
    # books are listed under their own, as before links had categories.
    shelf = (
        system_id if system_id and visible_systems_by_id(db, [system_id], current_user) else None
    )
    can_see_explicit = allow_explicit(db, current_user.id)
    # Variants (printer-friendly cuts, older versions) collapse into their parent
    # entry, so the browse list shows one row per book (issues #304, #306). They
    # stay reachable by id, which is what the version picker opens.
    q = variants.parents_only(db.query(Book), Book)
    # Restricted books are hidden outright rather than shown locked (issue #258):
    # a title and cover are themselves the spoiler this feature exists to
    # withhold. Applied before the count, so pagination reflects what the user
    # can actually see.
    q = access_control.visible_books(db, q, access_control.load_user(db, current_user))
    if system_id:
        # Its own books and those linked onto its shelf (issue #446).
        q = q.filter(book_links.on_shelf(system_id))
    if category and shelf:
        # The category as that shelf shows it, a link's own included (issue #1062).
        q = q.filter(book_links.shelf_category(shelf) == category)
    elif category:
        q = q.filter_by(category=category)
    if not can_see_explicit:
        q = q.filter(not_explicit_clause())
    if added_since is not None:
        # Stored datetimes are naive UTC, so compare against the same. A naive
        # query value is taken to be UTC too. Books with no recorded date never
        # match: "added since X" cannot be claimed for them (issue #199).
        q = q.filter(Book.added_at >= to_naive_utc(added_since))
    total = q.count()
    q = q.order_by(*_list_order(sort, order))
    books = q.offset(offset).limit(limit).all()
    # One grouped query for the whole page rather than one per row, so the
    # "has other versions" badge costs nothing per book.
    vcounts = variants.variant_counts(db, Book, [b.id for b in books], current_user)
    # Resolved once for the page with the shared category map and system rows,
    # so the badge costs no extra query per book.
    effective_levels = access_control.effective_levels(db, books)
    # An open book can sit in a system this reader may not see, and its row
    # then names no system. (The row carries no path to name it either.)
    systems = visible_systems_by_id(db, [b.game_system_id for b in books], current_user)
    # Listing one system's shelf, a linked book stands under its link's
    # category there when it names one (issue #1062).
    link_cats = (
        book_links.link_categories(db, shelf, [b.id for b in books if b.game_system_id != shelf])
        if shelf
        else {}
    )
    return {
        "total": total,
        "books": [
            {
                "id": b.id,
                "title": b.title,
                "filename": b.filename,
                "relative_path": b.relative_path,
                "category": b.category,
                "shelf_category": link_cats.get(b.id) or b.category,
                "page_count": b.page_count,
                "file_size": b.file_size,
                "mime_type": b.mime_type,
                "game_system_id": (
                    b.game_system_id
                    if not b.game_system_id or b.game_system_id in systems
                    else ""
                ),
                # A custom cover is a cover too, even where no thumbnail could be made.
                "has_thumbnail": bool(b.has_thumbnail or b.cover_image),
                "cover_version": book_covers.cover_version(b),
                "indexed": b.indexed,
                "index_failed": b.index_failed,
                "ocr_indexed": b.index_error == "ocr",
                "can_reocr": reocr_applies(b),
                "is_explicit": bool(b.is_explicit),
                # NULL ("inherit") is passed through as-is rather than
                # normalised, so the editor can tell "no opinion" from an
                # explicit "open" and round-trip the value unchanged.
                "access_level": b.access_level,
                "effective_access_level": effective_levels.get(b.id, ""),
                "is_missing": bool(b.is_missing),
                "variant_count": vcounts.get(b.id, 0),
                "added_at": utc_iso(b.added_at),
            }
            for b in books
        ],
    }


def get_book(
    book_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    book = db.query(Book).filter_by(id=book_id).first()
    if not book:
        raise HTTPException(404, "Book not found")
    if not access_control.can_access_book(
        db, access_control.load_user(db, current_user), book
    ):
        # 404 rather than 403: a restricted book must be indistinguishable from
        # one that does not exist, or probing ids leaks the library's contents.
        raise HTTPException(404, "Book not found")
    if current_user.role == "guest":
        # A guest reads only books shared into their campaign, at a visibility
        # that reaches them — the same narrowing the file and page routes apply
        # (issue #519). 404 for the same reason as above. NSFW isn't filtered
        # for guests, matching `assert_book_access`.
        from ...services.campaigns.access import user_can_access_resource

        if not user_can_access_resource(db, current_user.id, "book", book.id):
            raise HTTPException(404, "Book not found")
    elif is_explicit_book(book) and not allow_explicit(db, current_user.id):
        # 404 like a restricted book: a distinct answer would confirm the book
        # exists. MCP's book tools load through here, so they answer the same.
        raise HTTPException(404, "Book not found")
    system = visible_book_system(db, book, current_user)
    variant_parent, siblings = variants.family_for(db, Book, book)
    siblings = guest_visible_variants(
        db,
        current_user,
        "book",
        book.id,
        siblings,
        can_read=lambda s: can_read_book(db, s, current_user),
    )
    # The main version is named only to someone who could open it. Without it,
    # this book heads its own family, so it is not listed again as a sibling.
    main_readable = variant_parent.id == book.id or can_read_book(
        db, variant_parent, current_user
    )
    if not main_readable:
        siblings = [s for s in siblings if s.id != book.id]
    sibling_systems = visible_systems_by_id(
        db, [s.game_system_id for s in siblings], current_user
    )
    paths = ReaderPaths(db, current_user)
    return {
        "id": book.id,
        "title": book.title,
        "filename": book.filename,
        # Without the folders of a system or container hidden from this reader.
        "relative_path": paths.book_path(book, system),
        "category": book.category,
        "game_type": book.game_type or GAME_TYPE_TTRPG,
        "factions": factions_for_books(db, [book.id]).get(book.id, []),
        "description": book.description,
        "page_count": book.page_count,
        "file_size": book.file_size,
        "authors": book.authors or [],
        "artists": book.artists or [],
        "genres": book.genres or [],
        "publisher": book.publisher,
        "publisher_url": book.publisher_url,
        "urls": book.urls or [],
        "isbn": book.isbn or "",
        "product_code": book.product_code or "",
        "version": book.version or "",
        "language": book.language or "",
        "license": book.license or "",
        "year": book.year,
        "month": book.month,
        "day": book.day,
        "tags": tag_service.display_tags_for_resource(db, "book", book.id),
        "indexed": book.indexed,
        "index_failed": book.index_failed,
        "ocr_indexed": book.index_error == "ocr",
        "can_reocr": reocr_applies(book),
        "ocr_pending": bool(book.ocr_pending),
        "ocr_pages_skipped": book.ocr_pages_skipped or 0,
        "ocr_dpi": book.ocr_dpi,
        "is_missing": bool(book.is_missing),
        "mime_type": book.mime_type,
        "has_thumbnail": bool(book.has_thumbnail or book.cover_image),
        "has_custom_cover": book_covers.has_custom_cover(book),
        "cover_version": book_covers.cover_version(book),
        "is_explicit": bool(book.is_explicit),
        "access_level": book.access_level,
        "effective_access_level": access_control.resolve_level(db, book),
        "codex_id": book.codex_id,
        "content_token": content_token(book.content_hash, book.filepath),
        "added_at": utc_iso(book.added_at),
        # The whole variant family, resolved from whichever end was requested, so
        # the reader's version picker renders without a second round trip. A book
        # with no variants gets its own single-entry family.
        "variant_parent_id": book.variant_parent_id if main_readable else None,
        "variant_kind": book.variant_kind or "",
        "variant_label": book.variant_label or "",
        "variant_main_id": variant_parent.id if main_readable else None,
        **(variants.main_fields(variant_parent) if main_readable else {}),
        "variants": [
            {
                **variants.serialize_variant(v),
                "relative_path": paths.book_path(
                    v, sibling_systems.get(v.game_system_id or "")
                ),
            }
            for v in siblings
        ],
        "game_system": {
            "id": system.id,
            "name": system.name,
            "slug": system.slug,
            "game_type": system.game_type or GAME_TYPE_TTRPG,
            "is_system_agnostic": bool(system.is_system_agnostic),
            "is_one_page": bool(system.is_one_page),
        }
        if system
        else None,
        "linked_systems": book_links.linked_systems(db, book, current_user),
    }


def update_book(
    book_id: str,
    data: BookUpdate,
    current_user: CurrentUser = Depends(require_gm_or_admin),
    db: Session = Depends(get_db),
):
    book = get_visible_book(db, book_id, current_user)
    previous_category = book.category
    payload = bulk_service.update_payload(data, clearable=BOOK_CLEARABLE)
    # Pulled out before apply_updates, which would otherwise setattr it blind —
    # skipping the admin check and the inherit-sentinel translation.
    has_access, access_level = pop_access_level(payload, current_user)
    if not keeps_access_level(db, book, payload, current_user):
        raise HTTPException(403, LEVEL_KEPT_DETAIL)
    links = {book.id: book.codex_id} if "codex_id" in payload else {}
    # Tags live in the shared-tag tables, not a column on the book (issue #235);
    # apply_updates routes them through the tag service for us.
    bulk_service.apply_updates(db, "book", book, payload)
    if has_access:
        book.access_level = access_level
        enforce_campaign_visibility(db, book)
    # A category change moves the file into the matching folder, because the
    # folder is what the next rescan reads: leaving the file put would let the
    # scan overwrite the edit with the old category. Best-effort by design — a
    # read-only library records the change without moving anything — so the
    # edit is committed first and the move is a step of its own.
    db.commit()
    moved_to = None
    if book.category and book.category != previous_category and _relocate(db, book):
        # As the book's own path reads to this editor: a system folder they
        # cannot see stays out of it.
        moved_to = book_relative_path(db, book, visible_book_system(db, book, current_user))
    codex_collection.push_link_changes(db, "book", links)
    # Refresh sidecars this book already has (issue #300). After the commit, so a
    # rollback can never leave a sidecar describing metadata that was not saved,
    # and never creating a file — sidecars appear only from an explicit backfill.
    sidecar_export.refresh_existing_safe(db, book)
    return {"status": "ok", "moved_to": moved_to}


def bulk_update_books(
    data: BookBulkUpdate,  # type: ignore[valid-type]
    current_user: CurrentUser = Depends(require_gm_or_admin),
    db: Session = Depends(get_db),
):
    """Apply per-book edits for a whole selection in one transaction (issue #270)."""
    items = list(data.items)  # type: ignore[attr-defined]
    # Captured before the update, so a category change can be told from a payload
    # that merely restates the category the book already had.
    before = {
        b.id: b.category
        for b in db.query(Book).filter(Book.id.in_([i.id for i in items] or [""])).all()
    }
    links = codex_collection.links_before(db, "book", [i.id for i in items if i.codex_id is not None])

    def _apply_access(db_, obj, payload):
        """Handle access_level per item, inside the bulk transaction.

        Runs as the ``validate`` hook because that is the one place with both the
        resolved row and its still-mutable payload, before apply_updates blindly
        setattrs it. The 403 for a non-admin propagates out of the whole request
        rather than becoming a per-item error: it is a statement about the
        caller, not about one book, so failing the batch is the honest response.
        """
        has_access, level = pop_access_level(payload, current_user)
        if not keeps_access_level(db_, obj, payload, current_user):
            raise bulk_service.BulkItemError(LEVEL_KEPT_DETAIL)
        if has_access:
            obj.access_level = level
            enforce_campaign_visibility(db_, obj)

    access_user = access_control.load_user(db, current_user)
    result = bulk_service.run_bulk_update(
        db,
        "book",
        items,
        payload_for=lambda item: bulk_service.update_payload(
            item, clearable=BOOK_CLEARABLE, exclude={"id"}
        ),
        validate=_apply_access,
        # Edits reach only the books the editor can see; the rest read as unknown ids.
        scope=lambda q: access_control.visible_books(db, q, access_user),
        not_found_detail="Book not found",
    )
    codex_collection.push_link_changes(db, "book", links)
    moved = _relocate_recategorised(db, result["updated"], before, current_user)
    _refresh_sidecars(db, result["updated"])
    return {**result, "moved": moved}


def _relocate(db: Session, book: Book) -> bool:
    """Move ``book`` into the folder for its (committed) category, and commit.

    Whether the file moved. A failure leaves the file and the row agreeing, at
    the book's old place: the relocation puts the file back before it raises,
    and a COMMIT that fails after it is undone here, sidecars included. Either
    way the category edit, committed before this, stands.
    """
    book_id = book.id
    try:
        moved = library_fs.relocate_book_undoable(db, book, book.category or "")
    except Exception:  # noqa: BLE001 - a side effect of a save that succeeded
        db.rollback()
        logger.exception("Could not move book %s for its new category", book_id)
        return False
    if not moved:
        return False
    _, undo = moved
    try:
        db.commit()
    except Exception:  # noqa: BLE001 - put the files back where the row says they are
        db.rollback()
        logger.exception("Could not record the move of book %s", book_id)
        if not undo():
            logger.error(
                "Book %s could not be moved back to where its record says it is; "
                "a rescan will reconcile it",
                book_id,
            )
        return False
    return True


def _relocate_recategorised(
    db: Session, book_ids: list[str], before: dict[str, Optional[str]], user: CurrentUser
) -> list[dict[str, str]]:
    """Move every book whose category actually changed into its new folder.

    Runs after the bulk service has committed, so a relocation failure cannot
    roll back metadata the user successfully saved. Each move commits on its own
    for the same reason: one book in a selection of forty landing in an
    unwritable folder must not undo the other thirty-nine.

    Returns ``{id, relative_path}`` for each file that moved, so the caller can
    tell a category edit that re-filed books from one that left them put. The
    path reads as it does to ``user``: without a system folder they cannot see.
    """
    moved: list[dict[str, str]] = []
    if not book_ids:
        return moved
    relocated: list[Book] = []
    for book in db.query(Book).filter(Book.id.in_(book_ids)).all():
        if book.category and book.category != before.get(book.id) and _relocate(db, book):
            relocated.append(book)
    systems = visible_systems_by_id(db, [b.game_system_id for b in relocated], user)
    for book in relocated:
        system = systems.get(book.game_system_id or "")
        moved.append({"id": book.id, "relative_path": book_relative_path(db, book, system)})
    return moved


def bulk_add_book_tags(
    data: BulkAddTags,
    current_user: CurrentUser = Depends(require_gm_or_admin),
    db: Session = Depends(get_db),
):
    """Additively tag a whole selection of books in one transaction."""
    access_user = access_control.load_user(db, current_user)
    result = bulk_service.run_bulk_add_tags(
        db,
        "book",
        data.ids,
        data.tags,
        scope=lambda q: access_control.visible_books(db, q, access_user),
        not_found_detail="Book not found",
    )
    _refresh_sidecars(db, result["updated"])
    return result


def reindex_book(
    book_id: str,
    background_tasks: BackgroundTasks,
    ocr_dpi: Optional[int] = Query(
        None,
        ge=_OCR_DPI_MIN,
        le=_OCR_DPI_MAX,
        description="Optional OCR resolution override (DPI, 72–600) for this book. "
        "Omit to use the global OCR_DPI default.",
    ),
    current_user: CurrentUser = Depends(require_gm_or_admin),
    db: Session = Depends(get_db),
):
    """Re-run OCR on a single scanned book, optionally at a higher DPI.

    Clears the book's existing search index and re-queues it for OCR from page 1.
    A higher ``ocr_dpi`` re-reads a specific book more sharply than the library
    default, without re-OCRing the whole library. Only applies to OCR-sourced
    (image-only) PDFs; books with a real text layer have nothing to re-OCR.

    The OCR itself runs in the background; poll ``GET /api/scan-status`` (phase
    ``ocr``) for progress.
    """
    from ...services.library_scan.runner import trigger_ocr_queue

    book = get_visible_book(db, book_id, current_user)
    if book.mime_type != "application/pdf":
        raise HTTPException(400, "Only PDF books can be OCR'd")
    if not os.path.exists(book.filepath):
        raise HTTPException(404, "File not found on disk")
    # Re-OCR only makes sense for books that are mostly image. A book indexed
    # from its own text layer would gain nothing and OCRing it would duplicate
    # content - but "has a text layer" is a matter of degree: a scan with a web
    # enhancement bundled into the back reads as a text book while almost none
    # of it is searchable (issue #685). reocr_applies is the same rule the UI
    # uses to offer Re-OCR at all.
    if not reocr_applies(book):
        raise HTTPException(
            400, "This book has an embedded text layer; OCR does not apply to it."
        )

    # Drop the old search rows so the re-OCR starts from a clean index.
    db.execute(text("DELETE FROM book_pages WHERE book_id = :bid"), {"bid": book.id})
    book.ocr_dpi = ocr_dpi  # None => global default
    book.ocr_pending = True
    book.ocr_pages_done = 0
    book.ocr_pages_skipped = 0
    # Asked for by hand: an earlier run of unreadable samples no longer counts.
    clear_ocr_failures(book)
    # Unknown until the OCR pass has read the book. Also what tells the OCR
    # worker this was asked for by hand, so it reads the whole book rather than
    # sampling it first to rule out artwork.
    book.text_pages = None
    book.indexed = False
    book.index_failed = False
    book.index_error = ""
    db.commit()
    invalidate_book_cache()

    background_tasks.add_task(trigger_ocr_queue)
    return {"status": "reindex_queued", "ocr_dpi": ocr_dpi}


def rescan_book(
    book_id: str,
    background_tasks: BackgroundTasks,
    current_user: CurrentUser = Depends(require_gm_or_admin),
    db: Session = Depends(get_db),
):
    """Re-read a single book from disk and rebuild its search index.

    The general per-book re-index: unlike the OCR-only ``/reindex`` path, this
    works for any indexable book a user has edited externally — PDF, EPUB, DjVu,
    or a text document. A text-layer PDF is re-extracted and its FTS rows
    rebuilt; an image-only PDF is re-queued for OCR. The page count and cover
    thumbnail are refreshed if the file changed.

    The work runs in the background on the per-book re-index queue shared with
    replace uploads (issue #657); poll ``GET /api/scan-status`` for progress.
    No-ops (leaving the request for the running scan) if a library scan is
    already in progress.
    """
    from ...services.library_scan.runner import rescan_single_book

    book = get_visible_book(db, book_id, current_user)
    # Any indexable format can be re-read, not just PDF (issues #200/#373).
    if not can_index(book.mime_type):
        raise HTTPException(400, "This book's format cannot be re-indexed")
    if not os.path.exists(book.filepath):
        raise HTTPException(404, "File not found on disk")

    background_tasks.add_task(rescan_single_book, book_id)
    return {"status": "rescan_queued"}


def serve_book_file(
    book_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    book = db.query(Book).filter_by(id=book_id).first()
    if not book:
        raise HTTPException(404, "Book not found")
    assert_book_access(db, book, current_user)
    if not os.path.exists(book.filepath):
        if not book.is_missing:
            book.is_missing = True
            db.commit()
        raise HTTPException(404, "File not found on disk")
    # A large file can take minutes to send; don't hold a pooled connection
    # through it.
    release_connection(db)
    return serve_user_file(
        book.filepath,
        book.mime_type,
        headers={
            "Accept-Ranges": "bytes",
            "Content-Disposition": content_disposition(book.filename, "inline"),
            # The reader embeds this file in a same-origin <iframe> (PDF mode).
            # Override the global frame-ancestors 'none' so Firefox doesn't
            # block the frame, while keeping cross-origin framing denied.
            **SAME_ORIGIN_FRAME_HEADERS,
        },
        same_origin_frame=True,
    )


def serve_book_thumbnail(
    request: Request,
    book_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    book = db.query(Book).filter_by(id=book_id).first()
    if not book:
        raise HTTPException(404)
    assert_book_access(db, book, current_user)
    # Thumbnails are written at index time as "{slugify(title)}_{fhash}.webp"
    # (see indexer.generate_thumbnail call sites). On a large library the
    # per-request glob over tens of thousands of files is costly and this
    # endpoint is hit once per visible cover, so reconstruct the expected
    # filename and serve it directly. Fall back to the glob only when the
    # title has drifted from what it was at index time (renamed book).
    # The thumbnail *filename* stays path-derived (that is what the indexer
    # writes), so it alone cannot tell a replaced cover from the original. The
    # ETag carries the content token instead, which is what lets a client holding
    # the previous cover find out it is stale — the response is marked immutable.
    # A custom cover (which wins over the generated one) adds its own version, so
    # uploading, replacing or removing one changes the ETag too. The UI also puts
    # that version in the URL, since an immutable response is never revalidated.
    token = content_token(book.content_hash, book.filepath)
    version = book_covers.cover_version(book)
    etag = f'"{token}-c{version}"' if version else f'"{token}"'
    if etag_matches(request, etag):
        return Response(status_code=304, headers={"ETag": etag, **_PAGE_CACHE_HEADERS})
    headers = {**_PAGE_CACHE_HEADERS, "ETag": etag}
    path = book_thumbnail_path(book)
    if path:
        return serve_user_file(path, "image/webp", headers=headers)
    raise HTTPException(404, "No thumbnail available")


def book_thumbnail_path(book: Book) -> Optional[str]:
    """The book's cover image on disk, or None. Shared with the OPDS and Codex covers.

    A custom cover uploaded for the book wins over the generated thumbnail.
    """
    return book_covers.book_cover_path(book)
