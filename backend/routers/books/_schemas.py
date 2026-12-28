"""Pydantic schemas for the books API."""
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field, field_validator

from ...addons.constants import MAX_IDENTITY_INPUT, MAX_QUERY_LENGTH
from ...models.languages import stored_language
from ...services import tag_service
from ...services.library_fs import is_category_name
from ...services.books.access import ACCESS_INHERIT
from .._book_link_schemas import BookSystemLinkRef
from .._bulk_schemas import BulkItemError, bulk_update_model
from .._codex_schemas import codex_id_validator
from .._json_list_coercion import coerce_link_list, coerce_str_list
from .._link_urls import LinkEntry, LinkRef, http_url_or_none, require_http_url
from .._tag_input import TagList
from .._variant_schemas import VariantEntry


# Accepted ``access_level`` values on the wire (see services.books.access).
_BOOK_ACCESS_VALUES = frozenset({ACCESS_INHERIT, "", "gm", "admin"})

# The width of ``books.category``; PostgreSQL refuses a longer value outright.
CATEGORY_MAX_LENGTH = 100

# The longest ``language`` a book edit takes. Far past any name or code on the
# list, so a scraped value such as "English, French, German" still saves (with
# no language set) rather than failing the edit.
MAX_LANGUAGE_INPUT = 200


# NOTE: the variant_* columns are deliberately absent from BookUpdate and
# BookBulkUpdate. bulk_service.apply_updates does a blind setattr for any field
# present in the schema, which would bypass every guard in services/variants.py
# (two-level rule, self-parenting, cycles). Variant links are set only through
# the /api/duplicates endpoints.


class BookUpdate(BaseModel):
    title: Optional[str] = None
    category: Optional[str] = None
    description: Optional[str] = None
    authors: Optional[list[str]] = None
    artists: Optional[list[str]] = None
    genres: Optional[list[str]] = None
    publisher: Optional[str] = None
    # Legacy single-value URL; still accepted. New clients send ``urls``.
    publisher_url: Optional[str] = None
    urls: Optional[list[LinkEntry]] = None
    isbn: Optional[str] = None
    product_code: Optional[str] = None
    version: Optional[str] = None
    language: Optional[str] = Field(default=None, max_length=MAX_LANGUAGE_INPUT)
    license: Optional[str] = None
    year: Optional[int] = Field(default=None, ge=0, le=9999)
    month: Optional[int] = None
    day: Optional[int] = None
    tags: Optional[TagList] = None
    is_explicit: Optional[bool] = None
    # Who may see this book (issue #258). Three-state, and the states cannot be
    # expressed with a bare Optional[str]: the handlers drop None fields so an
    # omitted key leaves the book alone, which makes None unusable as "set back
    # to inherit". The literal string "inherit" carries that instead and is
    # translated to a NULL column write in the handler.
    #
    # Admin-only on the write path — enforced in the handler, not here.
    access_level: Optional[str] = None
    codex_id: Optional[str] = None

    _http_publisher_url = field_validator("publisher_url")(require_http_url)

    # The Grimoire Codex DB record this one is linked to (issue #35), set when a
    # Grimoire Codex DB lookup is applied. Unlinking goes through DELETE /api/codex/.../link,
    # since a None here means "leave alone".
    @field_validator("codex_id")
    @classmethod
    def check_codex_id(cls, v):
        return codex_id_validator(v)

    # Books took tags without deduping them; validating here also blocks a name
    # the tags API could not address afterwards (issue #430). Input only — the
    # response model below must keep returning a legacy tag rather than 500.
    @field_validator("tags")
    @classmethod
    def dedupe_tags(cls, v):
        return tag_service.dedupe_tags(v, validate=True) if v is not None else v

    # A fixed list (models/languages.py): any case, a code ("en") or the
    # language's own name resolves to the stored lowercase name. Anything else
    # is stored as "not set" rather than refused, so a save carrying scraped or
    # hand-typed metadata does not fail over its language; only a value longer
    # than MAX_LANGUAGE_INPUT is refused.
    @field_validator("language")
    @classmethod
    def check_language(cls, v):
        return v if v is None else stored_language(v)

    @field_validator("access_level")
    @classmethod
    def check_access_level(cls, v):
        if v is None:
            return v
        if v not in _BOOK_ACCESS_VALUES:
            allowed = ", ".join(sorted(_BOOK_ACCESS_VALUES))
            raise ValueError(f"access_level must be one of: {allowed}")
        return v

    @field_validator("genres", mode="before")
    @classmethod
    def strip_genres(cls, v):
        if not isinstance(v, list):
            return v  # None, or left for the type check to refuse
        seen: set[str] = set()
        out: list[str] = []
        for item in v:
            s = str(item).strip()
            key = s.lower()
            if s and key not in seen:
                seen.add(key)
                out.append(s)
        return out

    # Changing the category moves the file into a folder of that name under the
    # book's system, so it has to be one folder name (see is_category_name).
    # Surrounding spaces are trimmed first, so "core " files the book in "core".
    @field_validator("category")
    @classmethod
    def check_category(cls, v):
        if v is None:
            return v
        v = v.strip()
        if not v:
            raise ValueError("category can't be blank")
        if len(v) > CATEGORY_MAX_LENGTH:
            raise ValueError(f"category can be at most {CATEGORY_MAX_LENGTH} characters")
        if not is_category_name(v):
            raise ValueError(
                "category can't contain /, \\, .. or control characters, or start with a dot"
            )
        return v

    @field_validator("month")
    @classmethod
    def check_month(cls, v):
        if v is not None and not (1 <= v <= 12):
            raise ValueError("month must be between 1 and 12")
        return v

    @field_validator("day")
    @classmethod
    def check_day(cls, v):
        if v is not None and not (1 <= v <= 31):
            raise ValueError("day must be between 1 and 31")
        return v


# Fields a null empties, rather than leaving them alone (see bulk_service.update_payload).
BOOK_CLEARABLE = frozenset({"year", "month", "day"})

# Batch form of BookUpdate: {"items": [{"id": ..., ...BookUpdate fields}]}.
BookBulkUpdate = bulk_update_model(BookUpdate, "Book")


class MetadataSearch(BaseModel):
    """Search an installed add-on for candidates matching this book."""

    source_id: str
    # Blank means "use the book's own title", which is the common case.
    query: str = Field(default="", max_length=MAX_QUERY_LENGTH)


class MetadataFetch(BaseModel):
    """Fetch one candidate's fields for review."""

    source_id: str
    # Empty when `paste` is supplied instead.
    identity: str = Field(default="", max_length=MAX_IDENTITY_INPUT)
    # Search-backed sources answer per query rather than serving a whole
    # catalogue, so the client echoes back the query its candidate came from.
    query: str = Field(default="", max_length=MAX_QUERY_LENGTH)
    # A source URL or bare ID pasted by the user, used instead of `identity`
    # when they already know exactly which item they want.
    paste: str = ""


# --- Response models ---------------------------------------------------------
# `title`/`filename` are NOT NULL on the Book model; almost everything else is
# declared `default=...` rather than `nullable=False`, so NULL stays
# representable (the default applies at insert only, and rows predating a column
# migration keep NULL). Those are Optional here — a stricter declaration would
# make response_model validation raise on legacy rows.


class BookListItem(BaseModel):
    """One row of `list_books` — a deliberately smaller shape than `get_book`."""

    id: str
    title: str
    filename: str
    category: Optional[str] = None
    # The category it stands under on the `system_id` shelf being listed: its
    # own, or for a linked book the one its link names (issue #1062).
    shelf_category: Optional[str] = None
    page_count: Optional[int] = None
    file_size: Optional[int] = None
    mime_type: Optional[str] = None
    # Null for a book not attached to any system.
    game_system_id: Optional[str] = None
    has_thumbnail: Optional[bool] = None
    # Null unless a custom cover was uploaded; it changes whenever that cover
    # does. Append it to the thumbnail URL as `v` so a browser holding the old
    # cover (thumbnails are cached immutable) fetches the new one.
    cover_version: Optional[str] = None
    indexed: Optional[bool] = None
    index_failed: Optional[bool] = None
    # Derived comparison, so always a concrete bool.
    ocr_indexed: bool
    # Re-OCR has something to add: see indexer.text_index.reocr_applies.
    can_reocr: bool
    is_explicit: bool
    is_missing: bool
    # The book's own level, raw: null means "inherit from system/category" and
    # must stay distinct from an explicit "" (open) so the editor round-trips it.
    access_level: Optional[str] = None
    # What the cascade resolves to for this book ("" open, "gm", "admin").
    effective_access_level: str = ""
    # How many other versions collapse into this entry; 0 for most books. Drives
    # the "has other versions" badge without a per-row query.
    variant_count: int = 0
    # When the book first appeared in the library (issue #199). Null for a
    # legacy row added before this was tracked.
    added_at: Optional[datetime] = None


class BookListResponse(BaseModel):
    total: int
    books: list[BookListItem]


class BookFactionRef(BaseModel):
    """A wargame faction the book is filed under."""

    id: str
    name: str
    parent_id: Optional[str] = None


class BookSystemRef(BaseModel):
    """The book's game system, or null when it belongs to none."""

    id: str
    name: str
    slug: str
    # "ttrpg" (books/) or "wargame" (armory/): which shelf the reader returns to.
    game_type: str = "ttrpg"
    # Special collections keep raw folder names, so the reader's breadcrumb
    # needs these to prettify them the way the library does (issue #641).
    is_system_agnostic: bool = False
    is_one_page: bool = False


class BookDetail(BaseModel):
    """One book, as built by `core.get_book`."""

    id: str
    # The Grimoire Codex DB record this one is linked to (issue #35); null when unlinked.
    codex_id: Optional[str] = None
    title: str
    filename: str
    # Library-relative path. The handler always sent it, but it was missing here,
    # so the response model stripped it - which hid the reader's move/rename/
    # delete actions and the details "Path" row, both keyed on it.
    relative_path: Optional[str] = None
    category: Optional[str] = None
    # "ttrpg" for a book under books/, "wargame" under armory/.
    game_type: str = "ttrpg"
    # A wargame book's factions; empty for a role-playing book.
    factions: list[BookFactionRef] = []
    description: Optional[str] = None
    page_count: Optional[int] = None
    file_size: Optional[int] = None
    # The handler coalesces every list field to `[]`.
    authors: list[str]
    artists: list[str]
    genres: list[str]
    publisher: Optional[str] = None
    publisher_url: Optional[str] = None
    urls: list[LinkRef]
    # Coalesced with `or ""` by the handler.
    isbn: str
    product_code: str = ""
    version: str
    language: str
    license: str
    year: Optional[int] = None
    month: Optional[int] = None
    day: Optional[int] = None
    tags: list[str]
    indexed: Optional[bool] = None
    index_failed: Optional[bool] = None
    ocr_indexed: bool
    # Re-OCR has something to add: see indexer.text_index.reocr_applies.
    can_reocr: bool
    ocr_pending: bool
    # Pages OCR gave up on (exceeded OCR_PAGE_TIMEOUT); 0 for a clean read.
    ocr_pages_skipped: int = 0
    ocr_dpi: Optional[int] = None
    is_missing: bool
    mime_type: Optional[str] = None
    has_thumbnail: Optional[bool] = None
    # Whether an admin uploaded a cover for this book, replacing the generated
    # thumbnail. `cover_version` changes with that cover (null without one);
    # append it to the thumbnail URL as `v` to bypass a cached older cover.
    has_custom_cover: bool = False
    cover_version: Optional[str] = None
    is_explicit: bool
    # The book's own level, raw: null means "inherit from system/category" and
    # must stay distinct from an explicit "" (open) so the editor round-trips it.
    access_level: Optional[str] = None
    # What the cascade resolves to for this book ("" open, "gm", "admin").
    effective_access_level: str = ""
    # Short token identifying the file's contents. The reader appends it to page
    # and thumbnail URLs so replacing the PDF on disk yields new URLs rather than
    # serving what the browser cached under the old ones (those are immutable for
    # a year). Null until the scanner has hashed the book.
    content_token: Optional[str] = None
    # When the book first appeared in the library; null if never recorded.
    added_at: Optional[datetime] = None
    # Variant grouping (issues #304, #306). `variant_main_id` is the entry that
    # represents this family in listings — this book itself unless it is a
    # variant. `variants` is the full sibling list, so the reader's picker needs
    # no second request; it is empty for a book with no other versions.
    variant_parent_id: Optional[str] = None
    variant_kind: str = ""
    variant_label: str = ""
    variant_main_id: Optional[str] = None
    # How the picker names the main entry (issue #556); empty means
    # "Main version". Mirrors `VariantFamilyMixin`.
    variant_main_kind: str = ""
    variant_main_label: str = ""
    variant_main_filename: str = ""
    variants: list[VariantEntry] = []
    game_system: Optional[BookSystemRef] = None
    # The other systems whose shelves this book also stands on (issue #446),
    # as far as the reader can see them, with each link's category there.
    linked_systems: list[BookSystemLinkRef] = []

    # These columns are free-form JSON; normalize legacy shapes rather than
    # failing the response. See `_json_list_coercion`.
    _coerce_names = field_validator("authors", "artists", "genres", mode="before")(
        coerce_str_list
    )
    _coerce_urls = field_validator("urls", mode="before")(coerce_link_list)
    _http_publisher_url = field_validator("publisher_url", mode="before")(http_url_or_none)


class StatusResponse(BaseModel):
    status: str


class BookUpdateResponse(BaseModel):
    """``PATCH /books/{id}``: the save, and where the file went if it moved.

    A category change moves the file into the matching folder unless its
    folders already read as that category (issue #1013). ``moved_to`` is the
    new library-relative path, or null when the file stayed where it was.
    """

    status: str
    moved_to: Optional[str] = None


class BookMove(BaseModel):
    """A file a bulk category change moved: the book and its new path."""

    id: str
    relative_path: str


class BookBulkResult(BaseModel):
    """``POST /books/bulk``: the bulk result plus the files it moved.

    ``moved`` lists every book whose file a category change moved to another
    folder, with its new library-relative path; empty when nothing moved.
    """

    updated: list[str]
    errors: list[BulkItemError]
    moved: list[BookMove] = Field(default_factory=list)


class BookCoverResponse(BaseModel):
    """A book's custom cover after it was set or removed."""

    # Bare filename under DATA_PATH/book_covers/, or "" when none is set.
    cover_image: str
    has_custom_cover: bool
    # Changes whenever the cover does; null without a custom cover.
    cover_version: Optional[str] = None
    # Whether the book has any cover to show now - custom or generated. False
    # after removing the custom cover of a book no thumbnail could be made for.
    has_thumbnail: bool


class BookCoverSourceIn(BaseModel):
    """Set a book's cover from an image Grimoire already holds.

    `source_type` is one of `services.image_source.SOURCE_TYPES`, less the
    campaign-scoped `campaign_file`, which a book has no campaign to resolve
    against - the same set a system cover takes.
    """

    source_type: str
    source_id: str

    @field_validator("source_type")
    @classmethod
    def known_source(cls, v: str) -> str:
        from ...services.image_source import SOURCE_TYPES

        allowed = tuple(t for t in SOURCE_TYPES if t != "campaign_file")
        if v not in allowed:
            raise ValueError(f"source_type must be one of {', '.join(allowed)}")
        return v


class ReindexResponse(BaseModel):
    status: str
    # Null when no override was passed (the global OCR_DPI default applies).
    ocr_dpi: Optional[int] = None


class TocEntry(BaseModel):
    """One outline node or Markdown heading; `children` nests the levels below it."""

    title: str
    page: int
    level: int
    # Markdown only: which of its page's headings this is, counted from 0.
    position: Optional[int] = None
    children: list["TocEntry"]


TocEntry.model_rebuild()


class TocResponse(BaseModel):
    toc: list[TocEntry]


class PageTextResponse(BaseModel):
    text: str


class PageWord(BaseModel):
    """One word's bounding box, in PDF points."""

    x0: float
    y0: float
    x1: float
    y1: float
    text: str


class PageWordsResponse(BaseModel):
    width: float
    height: float
    words: list[PageWord]

