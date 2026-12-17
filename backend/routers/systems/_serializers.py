"""Serialization helpers for game systems and their books (issue #202).

Centralizes the field lists so ``list_systems``, ``get_system``, and any future
endpoint emit the same shape.
"""
from typing import Any, Optional

from ...indexer import reocr_applies
from ...indexer.categories import holds_shared_library
from ...models import Book, GameSystem
from ...models.base import utc_iso
from ...models.game_types import GAME_TYPE_TTRPG
from ...services.books import covers as book_covers
from ...services.reader_paths import ReaderPaths
from .covers import has_cover_file


def serialize_book(
    book: Book,
    tags: list[str] | None = None,
    variant_count: int = 0,
    factions: list[dict[str, Any]] | None = None,
    linked_from: dict[str, Any] | None = None,
    paths: Optional[ReaderPaths] = None,
) -> dict[str, Any]:
    """Serialize a Book to the API shape used by the system detail view.

    ``tags`` are the book's shared tags (display strings) — pass them in from a
    batch ``tag_service`` lookup so serialization stays a pure, per-row mapping.

    ``variant_count`` is how many other versions collapse into this row, and
    comes from one batched ``variants.variant_counts`` lookup for the same
    reason. It drives the "has other versions" badge and every version-aware
    action in the UI, so a row that omits it silently loses all of them.

    ``factions`` are a wargame book's armies (``services.factions``), batched
    the same way; empty for a role-playing book.

    ``linked_from`` is set for a book standing on this shelf through a link
    rather than its folder (issue #446) - ``book_links.homes_for`` - and names
    the system it lives in, when the reader may see that system, and the
    category the link files it under on this shelf (issue #1062).

    ``paths`` is the reader's view of the system tree: the book's path then
    leaves out the folders of containers hidden from them.
    """
    out = {
        "id": book.id,
        "title": book.title,
        "filename": book.filename,
        # The system its folder gives it - another shelf's, for a linked book.
        "game_system_id": book.game_system_id,
        "category": book.category,
        # The category it stands under on this shelf: its own, or the link's
        # for a linked book (issue #1062). ``category`` stays the book's own, as
        # that is what an edit of the book changes (and moves the file by).
        "shelf_category": (linked_from or {}).get("category") or book.category,
        "game_type": book.game_type or GAME_TYPE_TTRPG,
        "factions": factions if factions is not None else [],
        "description": book.description,
        "page_count": book.page_count,
        "file_size": book.file_size,
        "mime_type": book.mime_type,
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
        "indexed": book.indexed,
        "index_failed": book.index_failed,
        "index_error": book.index_error,
        "ocr_indexed": book.index_error == "ocr",
        "can_reocr": reocr_applies(book),
        # >0 means the book is indexed but only partly searchable: these pages
        # exceeded OCR_PAGE_TIMEOUT and their text is missing (issue #450).
        "ocr_pages_skipped": book.ocr_pages_skipped or 0,
        "ocr_dpi": book.ocr_dpi,
        # A custom cover is a cover too, even where no thumbnail could be made.
        "has_thumbnail": bool(book.has_thumbnail or book.cover_image),
        "has_custom_cover": book_covers.has_custom_cover(book),
        "cover_version": book_covers.cover_version(book),
        "tags": tags if tags is not None else [],
        "is_explicit": bool(book.is_explicit),
        # Raw column, not the resolved level: NULL ("inherit") must survive the
        # round trip so the editor can tell it from an explicit "open".
        "access_level": book.access_level,
        "codex_id": book.codex_id,
        "is_missing": bool(book.is_missing),
        "relative_path": (
            paths.cut(book.relative_path, book.game_system_id) if paths else book.relative_path
        ),
        "variant_count": variant_count,
        # When the book first appeared in the library (issue #199); null for a
        # legacy row added before this was tracked.
        "added_at": utc_iso(book.added_at),
        # Shown here through a link, not its folder: its home system (or None
        # when that is hidden from the reader). Absent for the shelf's own books.
        "is_linked": bool(linked_from),
        "linked_from": (linked_from or {}).get("system"),
    }
    if linked_from and linked_from.get("hidden"):
        # Its home is hidden from the reader: neither its id nor its folders
        # may name it, as `/books` and `/books/{id}` already ensure.
        out["game_system_id"] = None
        out["relative_path"] = linked_from["relative_path"]
    return out


def serialize_system_summary(
    system: GameSystem,
    book_count: int,
    total_page_count: int,
    cover_book_id: str | None,
    tags: list[str] | None = None,
    child_count: int = 0,
    paths: Optional[ReaderPaths] = None,
    collection: Optional[tuple[int, int]] = None,
) -> dict[str, Any]:
    """Serialize a GameSystem for the systems list (no book payload).

    ``tags`` are the system's shared tags (display strings) from a batch lookup.
    ``child_count`` is the number of systems nested inside this one when it is a
    container folder (issues #261/#262); zero for ordinary systems.
    ``collection`` is ``(books, pages)`` for the system and every system nested
    beneath it, as the reader sees them (issue #1079); its own counts when
    omitted, which is right for a system with nothing nested in it.

    ``paths`` is the reader's view of the system tree. A container's access
    level does not apply to its children, so a system can be visible inside a
    container that is not: its parent fields are then left empty, and its
    category depth counts only the containers the reader may see, matching the
    book paths ``paths`` cuts.
    """
    parent_id = system.parent_id
    if parent_id and paths is not None and not paths.parent_shown(system):
        parent_id = None
    parent = system.parent if parent_id and system.parent else None
    depth = _category_depth(system)
    return {
        "id": system.id,
        "name": system.name,
        "slug": system.slug,
        # "ttrpg" (books/) or "wargame" (armory/) - models/game_types.py.
        "game_type": system.game_type or GAME_TYPE_TTRPG,
        "description": system.description,
        "publishers": system.publishers or [],
        "character_builder_url": system.character_builder_url,
        "character_builder_urls": system.character_builder_urls or [],
        "urls": system.urls or [],
        "tags": tags if tags is not None else [],
        "genre": system.genre,
        "genres": system.genres or [],
        "dice_materials": system.dice_materials or [],
        "system_family": system.system_family or "",
        "parent_system": system.parent_system or "",
        "edition": system.edition or "",
        "license": system.license or "",
        "year": system.year,
        "book_count": book_count,
        "total_page_count": total_page_count,
        # A container's totals including its nested systems', for a sort by
        # size. The same as the two above for a system holding no others.
        "collection_book_count": collection[0] if collection else book_count,
        "collection_page_count": collection[1] if collection else total_page_count,
        "cover_image": system.cover_image,
        "cover_book_id": cover_book_id,
        # Whether GET /systems/{id}/cover will serve something — folder art or an
        # upload. Lets the client pick a cover source without a speculative 404.
        "has_cover": has_cover_file(system),
        "is_explicit": bool(system.is_explicit),
        "access_level": system.access_level or "",
        "codex_id": system.codex_id,
        "is_system_agnostic": bool(system.is_system_agnostic),
        "is_one_page": bool(system.is_one_page),
        # System containers (issues #261, #262).
        "container_kind": system.container_kind or "",
        "parent_id": parent_id,
        # The container's name and one-page flag, so a child can offer "back to
        # <container>" without a second request to resolve the id. The flag is
        # needed because one-page collections are stored under a raw folder slug
        # and the client prettifies those for display.
        "parent_name": parent.name if parent is not None else "",
        "parent_is_one_page": bool(parent.is_one_page if parent is not None else False),
        "name_is_custom": bool(system.name_is_custom),
        "child_count": child_count,
        # Index of the category dir in this system's book paths: 2 normally, one
        # deeper per enclosing container. Containers nest, so the client can't
        # derive this from ``parent_id`` alone (issue #357) — it has only the
        # immediate parent, not the chain.
        "category_depth": paths.category_depth(system.id, depth) if paths else depth,
    }


def _category_depth(system: GameSystem) -> int:
    """``2 + <number of enclosing containers>`` — see ``category_depth`` above.

    One more for a container, whose own books sit in its ``shared-library/``
    folder (issue #446).

    Walks ``parent`` rather than querying, since the caller already has the row
    loaded. Guards against a cycle the schema does not prevent.
    """
    depth = 3 if holds_shared_library(system.container_kind) else 2
    seen: set[str] = {system.id}
    current = system.parent if system.parent_id else None
    while current is not None and current.id not in seen:
        seen.add(current.id)
        depth += 1
        current = current.parent if current.parent_id else None
    return depth
