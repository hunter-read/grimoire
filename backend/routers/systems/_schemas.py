"""Pydantic schemas for the systems API."""
from datetime import datetime
from typing import Annotated, Optional, Union

from pydantic import BaseModel, Field, field_validator

from ...addons.constants import MAX_IDENTITY_INPUT, MAX_QUERY_LENGTH
from ...services import tag_service
from .._book_link_schemas import LinkedSystemRef
from .._bulk_schemas import bulk_update_model
from .._codex_schemas import codex_id_validator
from .._json_list_coercion import (
    PublisherRef,
    coerce_link_list,
    coerce_publisher_list,
    coerce_str_list,
)
from .._link_urls import LinkEntry, LinkRef, http_url_or_none, require_http_url
from .._variant_schemas import VariantCountMixin
from .._tag_input import TagList


class PublisherEntry(BaseModel):
    name: str
    url: str = ""

    @field_validator("url")
    @classmethod
    def _http_only(cls, v: str) -> str:
        return require_http_url(v) or ""


class BookFolderUpdate(BaseModel):
    path: str
    tags: TagList

    @field_validator("tags", mode="before")
    @classmethod
    def dedupe_tags(cls, v):
        # Keep the entered casing (dedupe by key); the book-folder handler
        # registers catalog rows with this casing and stores internal keys.
        return tag_service.dedupe_tags(v, validate=True)


class MetadataSearch(BaseModel):
    """Search an installed add-on for candidates matching this system."""

    source_id: str
    # Blank means "use the system's own name", which is the common case.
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


class GameSystemUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    publishers: Optional[list[PublisherEntry]] = None
    # Legacy single-value URL; still accepted for backward compatibility.
    character_builder_url: Optional[str] = None
    character_builder_urls: Optional[list[LinkEntry]] = None
    urls: Optional[list[LinkEntry]] = None

    _http_builder_url = field_validator("character_builder_url")(require_http_url)
    tags: Optional[TagList] = None
    # Legacy single-value genre; still accepted. New clients send ``genres``.
    genre: Optional[str] = None
    genres: Optional[list[str]] = None
    dice_materials: Optional[list[str]] = None
    system_family: Optional[str] = None
    parent_system: Optional[str] = None
    edition: Optional[str] = None
    license: Optional[str] = None
    year: Optional[int] = Field(default=None, ge=0, le=9999)
    cover_book_id: Optional[str] = None
    is_explicit: Optional[bool] = None
    # Minimum role required to see this system and, by inheritance, the books in
    # it that express no level of their own (issue #258). Admin-only on the write
    # path — enforced in the handler. Unlike a book there is no "inherit": a
    # system sits at the top of the cascade, so "" is simply open.
    access_level: Optional[str] = None
    codex_id: Optional[str] = None

    # The Grimoire Codex DB record this one is linked to (issue #35), set when a
    # Grimoire Codex DB lookup is applied. Unlinking goes through DELETE /api/codex/.../link,
    # since a None here means "leave alone".
    @field_validator("codex_id")
    @classmethod
    def check_codex_id(cls, v):
        return codex_id_validator(v)

    @field_validator("access_level")
    @classmethod
    def check_access_level(cls, v):
        if v is None:
            return v
        if v not in ("", "gm", "admin"):
            raise ValueError("access_level must be one of: '', gm, admin")
        return v

    @field_validator("tags", mode="before")
    @classmethod
    def dedupe_tags(cls, v):
        return tag_service.dedupe_tags(v, validate=True) if v is not None else v

    @field_validator("name")
    @classmethod
    def name_not_blank(cls, v):
        """``name`` is NOT NULL and is the system's identity — reject a blank rename."""
        if v is None:
            return v
        trimmed = v.strip()
        if not trimmed:
            raise ValueError("Name cannot be empty")
        return trimmed

    @field_validator("genres", "dice_materials", mode="before")
    @classmethod
    def strip_list(cls, v):
        """Trim and drop empties, preserving case (genres are display values)."""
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


# Fields a null empties, rather than leaving them alone (see bulk_service.update_payload).
SYSTEM_CLEARABLE = frozenset({"year", "cover_book_id"})

# Batch form of GameSystemUpdate: {"items": [{"id": ..., ...GameSystemUpdate fields}]}.
GameSystemBulkUpdate = bulk_update_model(GameSystemUpdate, "GameSystem")


# --- Response models ---------------------------------------------------------
# Almost every column below is declared `default=...` rather than `nullable=False`,
# so NULL stays representable (the default applies at insert only, and rows
# predating a column migration keep NULL). Those are Optional here — declaring
# them strictly would make response_model validation raise on legacy rows.


class FactionRef(BaseModel):
    """A wargame faction a book is filed under (the innermost one)."""

    id: str
    name: str
    # The faction this one sits inside ("Space Marines" for "Blood Angels").
    parent_id: Optional[str] = None


class FactionOut(FactionRef):
    """One faction of a system, from `GET /systems/{id}/factions`."""

    # Nesting depth: 0 for a top-level faction, 1 for a sub-faction, ...
    depth: int
    # Books linked to this faction itself, not counting its sub-factions.
    book_count: int


class SystemFactionsResponse(BaseModel):
    """A system's factions, parents before children, siblings by name."""

    factions: list[FactionOut]


class BookOut(VariantCountMixin, BaseModel):
    """One book, as built by `_serializers.serialize_book`.

    The variant count comes from the mixin, so this row carries the same
    "has other versions" signal as the /books list rows do.
    """

    id: str
    # The Grimoire Codex DB record this one is linked to (issue #35); null when unlinked.
    codex_id: Optional[str] = None
    # `title`/`filename`/`relative_path` are NOT NULL on the model.
    title: str
    filename: str
    # The system the book's folder gives it (issue #446): on a shelf it is only
    # linked onto, another system's id.
    game_system_id: Optional[str] = None
    relative_path: str
    category: Optional[str] = None
    # "ttrpg" for a book under books/, "wargame" under armory/.
    game_type: str = "ttrpg"
    # A wargame book's factions; empty for a role-playing book.
    factions: list[FactionRef] = []
    description: Optional[str] = None
    page_count: Optional[int] = None
    file_size: Optional[int] = None
    mime_type: Optional[str] = None
    # The serializer coalesces every list field to `[]`.
    authors: list[str]
    artists: list[str]
    genres: list[str]
    publisher: Optional[str] = None
    publisher_url: Optional[str] = None
    urls: list[LinkRef]
    # Coalesced with `or ""` by the serializer.
    isbn: str
    product_code: str = ""
    version: str
    language: str
    license: str
    year: Optional[int] = None
    month: Optional[int] = None
    day: Optional[int] = None
    indexed: Optional[bool] = None
    index_failed: Optional[bool] = None
    index_error: Optional[str] = None
    # Derived comparison, so always a concrete bool.
    ocr_indexed: bool
    # Re-OCR has something to add: see indexer.text_index.reocr_applies.
    can_reocr: bool
    # Pages OCR gave up on; 0 for a clean read. Always concrete (serializer
    # coalesces NULL), so the UI can compare it without a null guard.
    ocr_pages_skipped: int = 0
    ocr_dpi: Optional[int] = None
    has_thumbnail: Optional[bool] = None
    # A cover uploaded for the book, replacing its generated thumbnail.
    # `cover_version` changes with it (null without one); the UI appends it to
    # the thumbnail URL as `v` so a cached older cover is not shown.
    has_custom_cover: bool = False
    cover_version: Optional[str] = None
    tags: list[str]
    # Both wrapped in `bool(...)` by the serializer.
    is_explicit: bool
    is_missing: bool
    # The book's own level, raw: null means "inherit from system/category" and
    # must stay distinct from an explicit "" (open) so the editor round-trips it.
    access_level: Optional[str] = None
    # When the book first appeared in the library (issue #199) - drives the
    # "new" badge and the date-added sort. Null for a legacy row.
    added_at: Optional[datetime] = None
    # On this shelf through a link rather than its folder (issue #446).
    # `linked_from` is the system it lives in, null when that is hidden from
    # the reader.
    is_linked: bool = False
    linked_from: Optional[LinkedSystemRef] = None
    # The category it stands under on this shelf: `category`, or for a linked
    # book the one its link names (issue #1062). `category` stays the book's own.
    shelf_category: Optional[str] = None

    # These columns are free-form JSON; normalize legacy shapes rather than
    # failing the response. See `_json_list_coercion`.
    _coerce_names = field_validator("authors", "artists", "genres", mode="before")(
        coerce_str_list
    )
    _coerce_urls = field_validator("urls", mode="before")(coerce_link_list)
    _http_publisher_url = field_validator("publisher_url", mode="before")(http_url_or_none)


class SystemSummary(BaseModel):
    """A game system, as built by `_serializers.serialize_system_summary`."""

    id: str
    # The Grimoire Codex DB record this one is linked to (issue #35); null when unlinked.
    codex_id: Optional[str] = None
    # `name`/`slug` are NOT NULL on the model.
    name: str
    slug: str
    # "ttrpg" for a system under books/, "wargame" under armory/. Names and
    # slugs are unique within a game type, not across them.
    game_type: str = "ttrpg"
    description: Optional[str] = None
    # `PublisherRef`, not the stricter request-side `PublisherEntry`: a stored
    # row may predate the current shape, and a response model must not reject it.
    publishers: list[PublisherRef]
    character_builder_url: Optional[str] = None
    character_builder_urls: list[LinkRef]
    urls: list[LinkRef]
    tags: list[str]
    genre: Optional[str] = None
    genres: list[str]
    dice_materials: list[str]
    # Coalesced with `or ""` by the serializer.
    system_family: str
    parent_system: str
    edition: str
    license: str
    year: Optional[int] = None
    book_count: int
    total_page_count: int
    # `book_count` / `total_page_count` plus those of every system nested inside
    # this one that the caller can see (issue #1079); equal to them for a system
    # holding no others. What a sort by book or page count ranks a container by.
    collection_book_count: int
    collection_page_count: int
    cover_image: Optional[str] = None
    # Null for container folders, which own no books.
    cover_book_id: Optional[str] = None
    has_cover: bool
    is_explicit: bool
    # Who may see the system: "" open, "gm", "admin". Coalesced by the serializer.
    access_level: str = ""
    is_system_agnostic: bool
    is_one_page: bool
    container_kind: str
    parent_id: Optional[str] = None
    parent_name: str
    parent_is_one_page: bool
    name_is_custom: bool
    child_count: int
    # Index of the category dir in this system's book paths (issue #357). 2 for a
    # top-level system, one deeper per enclosing container.
    category_depth: int = 2

    # As on `BookOut` — free-form JSON columns, normalized on the way out.
    _coerce_names = field_validator("genres", "dice_materials", mode="before")(
        coerce_str_list
    )
    _coerce_urls = field_validator("urls", "character_builder_urls", mode="before")(
        coerce_link_list
    )
    _http_builder_url = field_validator("character_builder_url", mode="before")(
        http_url_or_none
    )
    _coerce_publishers = field_validator("publishers", mode="before")(
        coerce_publisher_list
    )


class SystemDetail(SystemSummary):
    """`get_system` adds the system's books and, for a container, its children."""

    # Empty when requested with `include_books=false`.
    books: list[BookOut]
    children: list[SystemSummary]
    # The system's own folder, library-relative ("books/{System}"), for a
    # rescan scoped to it; null for a system with no books.
    scope_path: Optional[str] = None
    # How many of `book_count` have no file on disk any more. A system holding
    # only those can be deleted.
    missing_book_count: int = 0


class SystemBooksPage(BaseModel):
    """One page of a system's books matching the shelf filters (issue #221)."""

    total: int
    books: list[BookOut]


class ShelfFolderGroup(BaseModel):
    """One stored directory on the shelf holding matching books."""

    category: str
    # Subfolder below the category directory; "" for books directly in it.
    path: str
    # The directory, library-relative, for rescan scopes.
    dir: str
    count: int
    # The active sort's value for the folder's first book (null for the title
    # sort, where a folder sorts by its own name).
    first: Optional[Union[int, float, str]] = None


class ShelfGroupsResponse(BaseModel):
    total: int
    groups: list[ShelfFolderGroup]


class ShelfFacetsResponse(BaseModel):
    """The values the shelf's filter menus offer, over the whole visible shelf."""

    categories: list[str]
    genres: list[str]
    product_code_prefixes: list[str]
    tags: list[str]


class BookFolderOut(BaseModel):
    path: str
    tags: list[str]


class BookFoldersResponse(BaseModel):
    folders: list[BookFolderOut]


class StatusResponse(BaseModel):
    status: str


class SystemCoverResponse(BaseModel):
    cover_image: str


class SystemCoverSourceIn(BaseModel):
    """Set a system cover from an image Grimoire already holds (issue #286).

    `source_type` is one of `services.image_source.SOURCE_TYPES`; the
    campaign-scoped `campaign_file` kind is not reachable here, since a system
    has no campaign context to resolve it against.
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


# One system id, as the bulk read takes them.
SystemId = Annotated[str, Field(min_length=1, max_length=64)]


class SystemReadRequest(BaseModel):
    """The systems to read whole, for an editor that must not work from excerpts."""

    # A whole library selected at once is a few thousand systems.
    ids: list[SystemId] = Field(max_length=20000)
