"""Library models — game systems, books, and book folders."""
import datetime
from typing import TYPE_CHECKING, Any, Optional

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship, validates

from .base import BYTES_TYPE, Base, _utcnow, _uuid
from .browse import FOLDER_PATH_TYPE, SORT_KEY_TYPE
from .game_types import GAME_TYPE_TTRPG
from .languages import stored_language

if TYPE_CHECKING:
    from .factions import Faction


class GameSystem(Base):
    """A tabletop game system: an RPG (D&D 5e, PbtA, Fate) or a wargame (40k)."""

    __tablename__ = "game_systems"
    # Unique per game type rather than globally: BattleTech is both a
    # role-playing game and a wargame, and each gets its own row under the
    # same name.
    __table_args__ = (
        UniqueConstraint("game_type", "name", name="uq_game_systems_game_type_name"),
        UniqueConstraint("game_type", "slug", name="uq_game_systems_game_type_slug"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    slug: Mapped[str] = mapped_column(String(255), nullable=False)
    # "ttrpg" for a system under books/, "wargame" under armory/
    # (models/game_types.py). Set by the scan from the folder.
    game_type: Mapped[str] = mapped_column(
        String(10), nullable=False, default=GAME_TYPE_TTRPG, server_default=GAME_TYPE_TTRPG
    )
    description: Mapped[Optional[str]] = mapped_column(Text, default="")
    publishers: Mapped[Optional[list[Any]]] = mapped_column(JSON, default=list)
    # Legacy single-value URL column. Kept for backward compatibility; new code
    # reads/writes the multi-value ``character_builder_urls`` list instead.
    character_builder_url: Mapped[Optional[str]] = mapped_column(String(512), default="")
    # Admin-uploaded cover: bare filename stored under DATA_PATH/system_covers/.
    cover_image: Mapped[Optional[str]] = mapped_column(String(512), default="")
    # Library-relative path to a cover.*/folder.* image found at the system's
    # folder root by the scanner. Takes precedence over the uploaded cover_image,
    # which in turn beats the cover_book_id fallback.
    folder_cover_path: Mapped[Optional[str]] = mapped_column(String(1000), default="")
    cover_book_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    # Legacy single-value genre column. Superseded by the ``genres`` JSON list;
    # kept so old databases keep working and the backfill has a source.
    genre: Mapped[Optional[str]] = mapped_column(String(100), default="")
    # Multi-value metadata (issue #202).
    genres: Mapped[Optional[list[Any]]] = mapped_column(JSON, default=list)
    dice_materials: Mapped[Optional[list[Any]]] = mapped_column(JSON, default=list)
    system_family: Mapped[Optional[str]] = mapped_column(String(150), default="")
    # Parent-system / edition hierarchy: a system_family (e.g. "d20 System") may
    # contain several parent_systems (e.g. "Dungeons & Dragons"), each of which
    # has editions (e.g. "5e"). ``parent_system`` + ``edition`` combine for
    # display ("Cyberpunk" + "Red" → "Cyberpunk Red").
    parent_system: Mapped[Optional[str]] = mapped_column(String(150), default="")
    edition: Mapped[Optional[str]] = mapped_column(String(80), default="")
    license: Mapped[Optional[str]] = mapped_column(String(100), default="")
    year: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # Labeled link lists: ``[{"label": str, "url": str}, ...]``.
    urls: Mapped[Optional[list[Any]]] = mapped_column(JSON, default=list)
    character_builder_urls: Mapped[Optional[list[Any]]] = mapped_column(JSON, default=list)
    is_explicit: Mapped[Optional[bool]] = mapped_column(Boolean, default=False)
    is_system_agnostic: Mapped[Optional[bool]] = mapped_column(Boolean, default=False)
    # Special "one-page / small RPG" collection, grouped with system-agnostic
    # in the library view. Set by the indexer from the folder name.
    is_one_page: Mapped[Optional[bool]] = mapped_column(Boolean, default=False)

    # System containers (issues #261, #262, #301). A container is a folder whose
    # immediate children are systems in their own right rather than categories:
    #   ""          - an ordinary system (the default; unchanged behaviour)
    #   "parent"    - a parent system whose subfolders are editions
    #                 (books/Dungeons & Dragons/5e/core/ -> system "D&D 5e")
    #   "one-page"  - the one-page/micro-RPG collection, where each subfolder AND
    #                 each loose file at the root is its own small system
    #   "family"    - related but distinct systems sharing a lineage; the
    #                 container name fills in each child's system_family
    #   "publisher" - one company's systems; fills in each child's publishers
    #   "generic"   - a bare ".container" shelf; groups without claiming any
    #                 relationship, so it propagates no metadata at all
    # Containers may nest (a family holding a parent system, issue #301). Only
    # "parent" sets its children's parent_system; the rest hold independent
    # systems rather than variants of the shelf.
    container_kind: Mapped[Optional[str]] = mapped_column(String(20), default="")
    # Set on the *children* of a container, pointing at the container row. A
    # soft reference, not a foreign key, as migration 0013 created it: adding one
    # means rebuilding game_systems, which books and campaigns reference, and
    # the scanner keeps the link consistent itself - it re-points children
    # before dropping a system, and refuses to prune one that has any.
    parent_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    # True once a user has renamed the system through the UI. The scanner keys
    # systems off their folder-derived slug and only writes ``name`` while this
    # is false, so a rename ("Dungeons & Dragons 2e" -> "Advanced Dungeons &
    # Dragons") survives every subsequent rescan.
    name_is_custom: Mapped[Optional[bool]] = mapped_column(Boolean, default=False)

    # The Grimoire Codex DB record this system is linked to (issue #35): set when
    # metadata is fetched from Grimoire Codex DB or the system is sent to it. A Grimoire Codex DB id,
    # not a foreign key; NULL when the system is not linked.
    codex_id: Mapped[Optional[str]] = mapped_column(String(40), nullable=True, index=True)

    # Minimum role required to see this system and everything under it (issue
    # #258). One of backend.models.access.LEVEL_*; "" (the default) is open to
    # everyone. Acts as the fallback for books that set no level of their own,
    # and hides the system card itself from users below the level.
    access_level: Mapped[Optional[str]] = mapped_column(String(10), default="")

    created_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, default=_utcnow, onupdate=_utcnow)

    books: Mapped[list["Book"]] = relationship("Book", back_populates="game_system", cascade="all, delete-orphan")
    parent: Mapped[Optional["GameSystem"]] = relationship(
        "GameSystem",
        primaryjoin="foreign(GameSystem.parent_id) == remote(GameSystem.id)",
        back_populates="children",
    )
    children: Mapped[list["GameSystem"]] = relationship(
        "GameSystem",
        primaryjoin="GameSystem.id == remote(foreign(GameSystem.parent_id))",
        back_populates="parent",
        cascade="all, delete-orphan",
        single_parent=True,
    )
    # A wargame's armies, read from its armory folders (models/factions.py).
    factions: Mapped[list["Faction"]] = relationship(
        "Faction",
        back_populates="game_system",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class Book(Base):
    """A single PDF/document in the library."""

    __tablename__ = "books"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    game_system_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("game_systems.id"), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    filename: Mapped[str] = mapped_column(String(500), nullable=False)
    filepath: Mapped[str] = mapped_column(String(1000), nullable=False, unique=True)
    relative_path: Mapped[str] = mapped_column(String(1000), nullable=False)

    category: Mapped[Optional[str]] = mapped_column(String(100), default="core", index=True)
    # Copied from the book's system when the scan registers it, so listing one
    # game type's books needs no join.
    game_type: Mapped[str] = mapped_column(
        String(10),
        nullable=False,
        default=GAME_TYPE_TTRPG,
        server_default=GAME_TYPE_TTRPG,
        index=True,
    )
    description: Mapped[Optional[str]] = mapped_column(Text, default="")
    authors: Mapped[Optional[list[Any]]] = mapped_column(JSON, default=list)
    artists: Mapped[Optional[list[Any]]] = mapped_column(JSON, default=list)
    publisher: Mapped[Optional[str]] = mapped_column(String(255), default="")
    # Legacy single-value URL column, superseded by the ``urls`` list. Kept for
    # backward compatibility and as the backfill source.
    publisher_url: Mapped[Optional[str]] = mapped_column(String(512), default="")
    # Labeled link list: ``[{"label": str, "url": str}, ...]``.
    urls: Mapped[Optional[list[Any]]] = mapped_column(JSON, default=list)
    # Genres (issue #202). Independent of the system's genres; a book may carry
    # its own (e.g. a grimdark D&D book tagged Horror as well as Fantasy).
    genres: Mapped[Optional[list[Any]]] = mapped_column(JSON, default=list)
    isbn: Mapped[Optional[str]] = mapped_column(String(20), default="")
    # The publisher's own catalogue number / SKU ("PZO9001", "TSR 9247", issue
    # #479). Most RPG PDFs carry no ISBN, so this is the identifier that tells
    # two printings or editions of one product apart.
    product_code: Mapped[Optional[str]] = mapped_column(String(100), default="")
    version: Mapped[Optional[str]] = mapped_column(String(50), default="")
    language: Mapped[Optional[str]] = mapped_column(String(20), default="")
    # Per-book license override. Empty means "inherit the system's license" — an
    # OGL SRD can sit inside an otherwise-proprietary system (issue: metadata).
    license: Mapped[Optional[str]] = mapped_column(String(100), default="")
    # Publication date with variable precision. ``year`` may stand alone;
    # ``month`` and/or ``day`` refine it. All nullable.
    year: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    month: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    day: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    file_size: Mapped[Optional[int]] = mapped_column(BYTES_TYPE, default=0)
    # Content identity, used for two things the filepath cannot express: telling a
    # replaced file (same path, new bytes) from an untouched one, and recognising a
    # moved file (new path, same bytes) as the same book rather than a new one.
    # ``file_mtime`` + ``file_size`` are the cheap gate — the scan only re-hashes
    # when one of them changes, so an unchanged rescan reads no file content at all.
    # NULL means "not yet hashed" (pre-upgrade row) and is treated as unchanged.
    content_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    file_mtime: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    # Variant grouping (issues #304, #306). A book that is a *variant* of another
    # — a printer-friendly cut, a form-fillable sheet, an older version — points
    # at its parent here and is hidden from browsing, counts, and search, while
    # staying fully reachable by id so it can still be opened and read. The
    # parent keeps its own id, so the tags, favorites, bookmarks, and progress
    # attached to it survive the grouping untouched.
    #
    # Deliberately not a ForeignKey: SQLite cannot add one without a
    # batch_alter_table rebuild of this heavily-indexed table, and with
    # PRAGMA foreign_keys=ON it would make deleting a system (which cascades to
    # its books via GameSystem.books) fail on any book that had variants. The
    # two-level guarantee below is enforced in services/variants.py instead,
    # which an FK could not express anyway.
    #
    # Only two levels are ever allowed: a variant may not itself have variants.
    # That makes cycles impossible by construction and keeps the picker flat.
    variant_parent_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    # One of models.variants.VARIANT_KINDS; drives the badge and picker label.
    variant_kind: Mapped[Optional[str]] = mapped_column(String(30), default="")
    # Free text for the specifics the kind cannot carry ("v1.0.1", "Gridded").
    variant_label: Mapped[Optional[str]] = mapped_column(String(120), default="")
    page_count: Mapped[Optional[int]] = mapped_column(Integer, default=0)
    mime_type: Mapped[Optional[str]] = mapped_column(String(100), default="application/pdf")
    # Whether the scanner generated a cover thumbnail. Scanner state: it decides
    # whether a scan renders one, so a custom cover never sets it.
    has_thumbnail: Mapped[Optional[bool]] = mapped_column(Boolean, default=False)
    # Bare filename of a cover an admin uploaded, under DATA_PATH/book_covers/,
    # or "" for none. Wins over the generated thumbnail everywhere a cover is
    # used. The name carries a digest of the bytes, so it changes with the image
    # and doubles as a cache-busting version (see services/books/covers.py).
    cover_image: Mapped[Optional[str]] = mapped_column(String(255), default="")
    is_explicit: Mapped[Optional[bool]] = mapped_column(Boolean, default=False)
    indexed: Mapped[Optional[bool]] = mapped_column(Boolean, default=False)
    index_failed: Mapped[Optional[bool]] = mapped_column(Boolean, default=False)
    index_error: Mapped[Optional[str]] = mapped_column(String(500), default="")
    scan_failed: Mapped[Optional[bool]] = mapped_column(Boolean, default=False)
    is_missing: Mapped[Optional[bool]] = mapped_column(Boolean, default=False)
    # OCR is deferred to a separate background phase so scanned (image-only) PDFs
    # don't block the fast text-layer indexing of the rest of the library. A book
    # with no embedded text layer is marked ocr_pending here; a dedicated OCR
    # worker drains the queue page-by-page, checkpointing ocr_pages_done so a long
    # book resumes where it left off after a restart or crash instead of losing
    # hours of work. See docs/architecture.md and backend/indexer.ocr_book_page.
    ocr_pending: Mapped[Optional[bool]] = mapped_column(Boolean, default=False, index=True)
    ocr_pages_done: Mapped[Optional[int]] = mapped_column(Integer, default=0)
    # Pages the OCR worker gave up on — exceeded OCR_PAGE_TIMEOUT or crashed the
    # isolated worker. Counted separately from ocr_pages_done (which advances for
    # skipped pages too, so the book never re-loops on one bad page) because a
    # book with skips is indexed but only partly searchable, and nothing else
    # distinguishes it from a clean read. Surfaced via the API so the UI can badge
    # it and the user can raise the timeout and re-read. See issue #450.
    ocr_pages_skipped: Mapped[Optional[int]] = mapped_column(Integer, default=0)
    # OCR runs in a row in which every page sampled from the book failed (a PDF
    # MuPDF can't rasterise, say), and the OCR languages those runs used. After
    # indexer.MAX_UNREADABLE_RUNS of them the book leaves the queue as
    # index_error='ocr-failed' instead of being sampled again on every run. A
    # manual Re-OCR, or a different language list, puts it back.
    ocr_failed_runs: Mapped[Optional[int]] = mapped_column(Integer, default=0)
    ocr_failed_languages: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    # How many pages yielded text from the book's own text layer when it was last
    # indexed. Set by the indexer; NULL when not known (a manual Re-OCR clears
    # it). Lets the UI and the Re-OCR endpoint tell a scan carrying a few text
    # pages from a real text book without counting FTS rows, which is a full
    # scan of the search index per book. See indexer.text_index.reocr_applies.
    text_pages: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # Optional per-book OCR resolution override (DPI). NULL means "use the global
    # OCR_DPI default". Set when a user re-OCRs a specific book at a higher DPI
    # for a sharper read than the library-wide default gives; persisted so the
    # override survives a restart mid-re-OCR. See indexer.ocr_book / the
    # POST /api/books/{id}/reindex endpoint.
    ocr_dpi: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    # The Grimoire Codex DB record this book is linked to (issue #35), set when its
    # metadata is fetched from Grimoire Codex DB or it is sent there. NULL when unlinked.
    codex_id: Mapped[Optional[str]] = mapped_column(String(40), nullable=True, index=True)

    # Minimum role required to see this book (issue #258). One of
    # backend.models.access.LEVEL_*, or NULL for "inherit".
    #
    # The three-state distinction matters: NULL means this book expresses no
    # opinion and the resolver falls through to the system's level and then the
    # category default, while "" is an *explicit* open that overrides both — how
    # a freely-shared player's guide stays visible inside an otherwise
    # admin-only adventure line. The book level always wins when it is set,
    # in either direction.
    access_level: Mapped[Optional[str]] = mapped_column(String(10), nullable=True, index=True)

    created_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, default=_utcnow, onupdate=_utcnow)
    # When the book first appeared in the library (issue #199) - what the "new"
    # badge, the date-added sort and the "recently added" filter read. Set once
    # on insert; a move or an in-place file replacement keeps the original row
    # and so keeps this too. NULL for the library's first import, so a fresh
    # install does not badge everything as new (``indexer.added_dates``), and
    # for a legacy row with no ``created_at`` for migration 0040 to backfill.
    added_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, nullable=True, default=_utcnow, index=True)

    # Natural-order title key and the book's directory, kept in step by
    # models/browse.py for paged browsing (issue #221).
    sort_title: Mapped[Optional[str]] = mapped_column(SORT_KEY_TYPE, nullable=True)
    folder_path: Mapped[Optional[str]] = mapped_column(FOLDER_PATH_TYPE, nullable=True)

    __table_args__ = (
        Index("ix_books_indexer_queue", "indexed", "mime_type"),
        # Paged browsing of one system's shelf (issue #221). ``folder`` serves
        # the category/subfolder grouping and listing one folder; ``title`` the
        # default sort of the flat list. The rarer sorts (year, pages, size)
        # order one system's books in memory, which stays cheap.
        Index(
            "ix_books_browse_folder",
            "game_system_id",
            "variant_parent_id",
            "category",
            "folder_path",
            "sort_title",
        ),
        Index("ix_books_browse_title", "game_system_id", "variant_parent_id", "sort_title"),
        # "Is this id a live parent?" from the index alone (tag_service.live_links).
        Index("ix_books_live", "id", "variant_parent_id"),
    )

    game_system: Mapped[Optional["GameSystem"]] = relationship("GameSystem", back_populates="books")
    # A wargame book's factions: the innermost army folder it sits in.
    factions: Mapped[list["Faction"]] = relationship(
        "Faction",
        secondary="book_factions",
        back_populates="books",
        passive_deletes=True,
    )

    @validates("language")
    def _validate_language(self, _key: str, value: Optional[str]) -> str:
        # Every write path (API, bulk edit, scan, add-ons, Codex) stores one of
        # the fixed languages, lowercase, or '' when the value names none.
        return stored_language(value)


class BookFolder(Base):
    """Tags applied to a book subcategory folder path (e.g. adventure path groupings)."""

    __tablename__ = "book_folders"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    path: Mapped[str] = mapped_column(String(1000), nullable=False, unique=True)
    tags: Mapped[Optional[list[Any]]] = mapped_column(JSON, default=list)


class FolderNamingRule(Base):
    """A filename pattern for the books under one library folder (issues #521/#522).

    ``path`` is the folder's library-relative path on disk (``books/D&D 5e``),
    not a ``BookFolder``-style logical path: the pattern describes how files in
    that folder are *named*, which is a fact about the disk. It applies to every
    book beneath the folder, and the nearest folder with a rule wins. A rename or
    move through the file manager carries the row along - see
    ``library_fs._relink_folders``.

    Stored in the database rather than as a file in the folder so it works on a
    read-only library, which is exactly the library whose filenames cannot be
    tidied any other way.
    """

    __tablename__ = "folder_naming_rules"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    path: Mapped[str] = mapped_column(String(1000), nullable=False, unique=True)
    pattern: Mapped[str] = mapped_column(String(500), nullable=False)
    created_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, default=_utcnow, onupdate=_utcnow)


class Genre(Base):
    """A curated genre value, optionally nested under a parent (tiered).

    Powers the tiered genre picker (e.g. Science Fiction → Cyberpunk). Defaults
    are seeded on migration; users may add their own via settings. ``is_default``
    marks a seeded row so the UI can distinguish it, but defaults are removable.
    """

    __tablename__ = "genres"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    parent_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("genres.id"), nullable=True, index=True)
    is_default: Mapped[Optional[bool]] = mapped_column(Boolean, default=False)
    sort_order: Mapped[Optional[int]] = mapped_column(Integer, default=0)

    parent: Mapped[Optional["Genre"]] = relationship("Genre", remote_side=[id], back_populates="children")
    children: Mapped[list["Genre"]] = relationship(
        "Genre", back_populates="parent", cascade="all, delete-orphan"
    )


class SystemFamily(Base):
    """A curated system-family / engine value (e.g. Powered by the Apocalypse)."""

    __tablename__ = "system_families"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(150), unique=True, nullable=False)
    is_default: Mapped[Optional[bool]] = mapped_column(Boolean, default=False)
    sort_order: Mapped[Optional[int]] = mapped_column(Integer, default=0)


class ParentSystem(Base):
    """A curated parent-system value (e.g. "Dungeons & Dragons").

    The mid tier between a broad system_family ("d20 System") and a concrete
    GameSystem ("D&D 5e"). Users manage the list in settings; systems reference
    it by name via ``GameSystem.parent_system``.
    """

    __tablename__ = "parent_systems"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(150), unique=True, nullable=False)
    is_default: Mapped[Optional[bool]] = mapped_column(Boolean, default=False)
    sort_order: Mapped[Optional[int]] = mapped_column(Integer, default=0)


class License(Base):
    """A curated license value (e.g. OGL 1.0a, ORC, CC-BY 4.0, Proprietary).

    Applied at the system level as a default and optionally overridden per book.
    Seeded with common TTRPG licenses; users may add their own.
    """

    __tablename__ = "licenses"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    # 150, as migration 0006 created it alongside parent_systems.
    name: Mapped[str] = mapped_column(String(150), unique=True, nullable=False)
    is_default: Mapped[Optional[bool]] = mapped_column(Boolean, default=False)
    sort_order: Mapped[Optional[int]] = mapped_column(Integer, default=0)


class DiceMaterial(Base):
    """A curated dice / materials value (e.g. D20, Playing Cards, Tarot Cards).

    Backs the dice/materials picker on systems. Seeded from the built-in default
    groups; users may add their own via settings.
    """

    __tablename__ = "dice_materials"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    # Grouping label for the picker ("Dice", "Cards", "Other", "Custom").
    group: Mapped[Optional[str]] = mapped_column(String(60), default="Custom")
    is_default: Mapped[Optional[bool]] = mapped_column(Boolean, default=False)
    sort_order: Mapped[Optional[int]] = mapped_column(Integer, default=0)
