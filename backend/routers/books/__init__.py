"""Books package — registers all book routes on a single router."""
from fastapi import APIRouter, Depends

from ... import api_keys
from ...auth import require_not_guest
from .core import (
    list_books,
    get_book,
    update_book,
    bulk_update_books,
    bulk_add_book_tags,
    reindex_book,
    rescan_book,
    serve_book_file,
    serve_book_thumbnail,
)
from .covers import delete_book_cover, set_book_cover_from_source, upload_book_cover
from .links import add_book_system, list_book_systems, remove_book_system, update_book_system
from .metadata import (
    fetch_metadata,
    list_metadata_sources,
    search_metadata,
)
from .pages import get_book_toc, serve_book_page, get_page_text, get_page_words
from .tiles import serve_book_page_tile
from .export import detect_book_page_shapes, export_book, get_book_page_size, save_book_export
from .._book_link_schemas import BookSystemLinkRef
from .._bulk_schemas import BulkTagResult
from .._page_export import DetectShapesResponse, PageSizeResponse, SaveExportResponse
from .._metadata_lookup import (
    MetadataFetchResponse,
    MetadataSearchResponse,
    MetadataSourcesResponse,
)
from ._schemas import (
    BookBulkResult,
    BookCoverResponse,
    BookDetail,
    BookListResponse,
    PageTextResponse,
    PageWordsResponse,
    ReindexResponse,
    StatusResponse,
    BookUpdateResponse,
    TocResponse,
)

router = APIRouter(prefix="/books", tags=["books"])

__all__ = ["router"]

# Browsing the whole book library is blocked for guests. Reading an individual
# book by id is allowed, but the file/thumbnail/page/toc/text/words handlers each
# enforce access themselves (via assert_book_access): guests are limited to books
# shared into their campaign, and explicit books are gated on allow_explicit.
router.add_api_route(
    "", list_books, methods=["GET"], summary="List books",
    description=(
        "Pages through the books the caller can see. `sort=added_at` lists newest "
        "first (pass `order=asc` for oldest first) and `added_since` (ISO-8601, "
        "UTC if no offset) keeps only books added at or after that moment - poll "
        "with both to find new additions. Books added before dates were tracked "
        "have a null `added_at`, sort last, and never match `added_since`."
    ),
    dependencies=[Depends(require_not_guest)],
    response_model=BookListResponse,
)
router.add_api_route(
    "/{book_id}", get_book, methods=["GET"], summary="Get a book", response_model=BookDetail
)
router.add_api_route(
    "/{book_id}",
    update_book,
    methods=["PATCH"],
    summary="Update book metadata",
    description=(
        "Changing `category` moves the file into the folder for that category, "
        "so the next scan reads the same category back - unless the book's "
        "folders already read as it (a book in `Maps/Some Series/` stays put "
        "when set to `map`). `moved_to` is the file's new library-relative path, "
        "or null when it did not move. A read-only library saves the category "
        "and moves nothing."
    ),
    response_model=BookUpdateResponse,
)
# A book on more than one system's shelf (issue #446).
router.add_api_route(
    "/{book_id}/systems",
    list_book_systems,
    methods=["GET"],
    summary="List the other systems a book appears in",
    description=(
        "The systems whose shelves this book is linked onto, besides the one its "
        "folder gives it, each with the `category` it stands under there (null for "
        "the book's own). Only systems the caller can see are listed."
    ),
    dependencies=[Depends(require_not_guest)],
    response_model=list[BookSystemLinkRef],
)
router.add_api_route(
    "/{book_id}/systems",
    add_book_system,
    methods=["POST"],
    summary="Show a book on another system's shelf",
    description=(
        "Links the book onto another system's shelf, like a symlink: one file and "
        "one row, listed in both places, with its tags and access level read from "
        "the book itself. Body: {system_id, category?}: `category` files it under "
        "another category on that shelf only (null for its own). Linking twice is a no-op; "
        "the book's own system, a version of a book, and a system across the "
        "library/armory divide are refused with 400. GM or admin role required. "
        "Returns the book's links."
    ),
    response_model=list[BookSystemLinkRef],
)
router.add_api_route(
    "/{book_id}/systems/{system_id}",
    update_book_system,
    methods=["PATCH"],
    summary="Change a linked book's category on that shelf",
    description=(
        "Files the book under another category on the linked system's shelf only. "
        "Body: {category}; null or blank puts it back under the book's own. The "
        "book's own category and file are untouched. 404 when it is not linked "
        "there. GM or admin role required. Returns the book's links."
    ),
    response_model=list[BookSystemLinkRef],
)
router.add_api_route(
    "/{book_id}/systems/{system_id}",
    remove_book_system,
    methods=["DELETE"],
    summary="Take a book off another system's shelf",
    description=(
        "Removes one link. The book stays on its own system's shelf. 404 when it "
        "was not linked there. GM or admin role required. Returns the book's links."
    ),
    response_model=list[BookSystemLinkRef],
)
# Bulk routes (issue #270). Applying a selection one PATCH per item raced on tag
# creation and 500'd; these take the whole batch in one transaction.
router.add_api_route(
    "/bulk",
    bulk_update_books,
    methods=["POST"],
    summary="Bulk update books",
    description=(
        "Applies per-book edits for many books in one transaction. "
        "Body: {items: [{id, ...BookUpdate fields}]}. Unknown ids are reported in "
        "`errors` and skipped. A changed `category` moves each file into the "
        "folder for that category, as `PATCH /books/{id}` does; `moved` lists "
        "`{id, relative_path}` for every file that moved. GM or admin role required."
    ),
    response_model=BookBulkResult,
)
router.add_api_route(
    "/bulk/tags",
    bulk_add_book_tags,
    methods=["POST"],
    summary="Bulk add tags to books",
    description=(
        "Additively applies tags to many books in one transaction. "
        "Body: {ids: [...], tags: [...]}. GM or admin role required."
    ),
    response_model=BulkTagResult,
)
router.add_api_route(
    "/{book_id}/reindex",
    reindex_book,
    methods=["POST"],
    summary="Re-run OCR on a book (optional DPI override)",
    response_model=ReindexResponse,
)
router.add_api_route(
    "/{book_id}/rescan",
    rescan_book,
    methods=["POST"],
    summary="Re-read a book from disk and rebuild its search index",
    response_model=StatusResponse,
)
router.add_api_route(
    "/{book_id}/file", serve_book_file, methods=["GET"], summary="Download book file"
)
router.add_api_route(
    "/{book_id}/thumbnail", serve_book_thumbnail, methods=["GET"], summary="Book cover thumbnail"
)
# A custom cover, replacing the generated first-page thumbnail wherever the
# book's cover is used (grids, OPDS, Grimoire Codex DB). Mirrors the system cover
# routes: same roles, types and size limit.
router.add_api_route(
    "/{book_id}/cover",
    upload_book_cover,
    methods=["POST"],
    summary="Upload a book cover",
    description=(
        "Stores an uploaded image (multipart field `file`; PNG/JPEG/WebP/GIF, max "
        "10 MB) as the book's cover in place of its generated thumbnail. It is "
        "re-encoded as WebP at most 900px wide. A rescan never replaces it. "
        "GM or admin role required."
    ),
    response_model=BookCoverResponse,
)
router.add_api_route(
    "/{book_id}/cover/from-source",
    set_book_cover_from_source,
    methods=["POST"],
    summary="Set a book cover from an existing image",
    description=(
        "Copies an image Grimoire already holds - a library map or token, book "
        "cover, or audio artwork - into the book's cover. Body: {source_type, "
        "source_id}. GM or admin role required."
    ),
    response_model=BookCoverResponse,
)
router.add_api_route(
    "/{book_id}/cover",
    delete_book_cover,
    methods=["DELETE"],
    summary="Remove a book's custom cover",
    description=(
        "Deletes the uploaded cover, so the generated thumbnail is shown again. "
        "GM or admin role required."
    ),
    response_model=BookCoverResponse,
)
router.add_api_route(
    "/{book_id}/toc", get_book_toc, methods=["GET"], summary="PDF table of contents",
    response_model=TocResponse,
)
router.add_api_route(
    "/{book_id}/page/{page_num}",
    serve_book_page,
    methods=["GET"],
    summary="Render a PDF page as WebP",
)
router.add_api_route(
    "/{book_id}/page/{page_num}/tile",
    serve_book_page_tile,
    methods=["GET"],
    summary="Render one zoom tile of a page as WebP",
    description=(
        "One square (at most 1024px) of a page rendered as if the whole page were "
        "`width` pixels wide, for sharp zoom past what a whole-page render allows. "
        "`col`/`row` count tiles from the top left; `width` is a multiple of 256 "
        "up to 16384. Rendered documents only (PDF, EPUB, DjVu)."
    ),
)
router.add_api_route(
    "/{book_id}/page/{page_num}/text", get_page_text, methods=["GET"], summary="Get page text",
    response_model=PageTextResponse,
)
router.add_api_route(
    "/{book_id}/page/{page_num}/words",
    get_page_words,
    methods=["GET"],
    summary="Get page word bounding boxes",
    response_model=PageWordsResponse,
)

# Page export (issue #207): whole pages as a PDF or images, or areas cut out of
# pages, streamed as a download. Saving into the library is the admin-only twin.
router.add_api_route(
    "/{book_id}/page/{page_num}/size",
    get_book_page_size,
    methods=["GET"],
    summary="Get a page's size",
    description="The page's width and height in PDF points (1/72 inch).",
    response_model=PageSizeResponse,
)
router.add_api_route(
    "/{book_id}/page/{page_num}/shapes",
    detect_book_page_shapes,
    methods=["GET"],
    summary="Suggest cut-outs on a page",
    description=(
        "Finds the separate pictures on a page - embedded images and circular "
        "vector frames, as token and card sheets are built - and returns each as "
        "a `rect` or `ellipse` with `x`/`y`/`w`/`h` as fractions of the page. "
        "A page that is one flat picture (a flattened token sheet, a scan) is "
        "read by its pixels instead, against its plain background colour."
    ),
    response_model=DetectShapesResponse,
)
router.add_api_route(
    "/{book_id}/export",
    export_book,
    methods=["POST"],
    summary="Export pages or cut-outs",
    description=(
        "`kind: pages` exports a page list (`pages`, e.g. `\"12-15, 20\"`) as one "
        "PDF or as one image per page (`format` png/jpeg/webp at `dpi` 36-600; "
        "`join_spreads` joins facing pages, paired by `spread_offset`). "
        "`kind: regions` cuts out each of `regions` - `pages` (one page, or two "
        "consecutive pages for an area across a spread), `shape` rect/ellipse and "
        "`x`/`y`/`w`/`h` as fractions of those pages laid side by side - as its "
        "own file; ellipses are transparent outside the circle, so not PDF. One "
        "file is returned as itself, several as a zip. Never writes to the library."
    ),
    # POST only to carry a body; changes nothing, so an API key's Read covers it.
    openapi_extra=api_keys.READ_ONLY,
)
router.add_api_route(
    "/{book_id}/export/save",
    save_book_export,
    methods=["POST"],
    summary="Save an export into the library",
    description=(
        "Runs the same export as `POST /books/{id}/export` and writes each file "
        "(never a zip) into the library folder `destination`, renaming rather than "
        "overwriting. Refused on a read-only library and for file types the "
        "destination does not index. Admin role required."
    ),
    response_model=SaveExportResponse,
)

# Add-on metadata lookup (issue #203).  Read-only — they report what a source
# offers and how it compares to the book's current values, never writing.
# Applying goes through PATCH /books/{id} above.
router.add_api_route(
    "/{book_id}/metadata-sources",
    list_metadata_sources,
    methods=["GET"],
    summary="List metadata sources",
    description=(
        "Returns installed, enabled add-ons that can supply book metadata. "
        "GM or admin role required."
    ),
    response_model=MetadataSourcesResponse,
)
router.add_api_route(
    "/{book_id}/metadata-search",
    search_metadata,
    methods=["POST"],
    summary="Search a metadata source",
    description=(
        "Returns ranked candidate matches for this book from one add-on. An "
        "empty query defaults to the book's title. GM or admin role required."
    ),
    response_model=MetadataSearchResponse,
    # POST only to carry a body; changes nothing, so an API key's Read covers it.
    openapi_extra=api_keys.READ_ONLY,
)
router.add_api_route(
    "/{book_id}/metadata-fetch",
    fetch_metadata,
    methods=["POST"],
    summary="Fetch metadata for review",
    description=(
        "Fetches one candidate's fields and diffs them against the book's "
        "current values. Writes nothing. GM or admin role required."
    ),
    response_model=MetadataFetchResponse,
    # POST only to carry a body; changes nothing, so an API key's Read covers it.
    openapi_extra=api_keys.READ_ONLY,
)
