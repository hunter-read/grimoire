"""Shared constants for the library indexer package.

Timeouts, the spawn multiprocessing context, file-extension sets, the
folder-name category map, archive MIME table, and metadata modes — all the
module-level constants the indexer submodules share.
"""
import multiprocessing
from pathlib import Path
from typing import Optional

_FITZ_TIMEOUT = 30  # seconds — files that can't be opened in 30s are unreadable

# Wall-clock budget for extracting text from a single PDF in the isolated
# worker process.  Generous because OCR of a large scanned book is slow; a file
# that can't finish in this window is treated as unindexable rather than allowed
# to stall the scan forever.
_EXTRACT_TIMEOUT = 1800  # seconds (30 min)

# The per-page OCR budget for the deferred-OCR worker is not a constant: it is
# ``config.OCR_PAGE_TIMEOUT`` (env var ``OCR_PAGE_TIMEOUT``, seconds, 0 = no
# limit), read live at the call site in _subprocess.py so one setting governs
# both the deferred and the inline OCR path (issue #450). OCR is checkpointed
# per page, so the whole-book budget no longer applies to scanned PDFs — only a
# single wedged page is abandoned, and the book continues to the next page.

# Spawn (not fork) a fresh interpreter for the extraction worker.  The app runs
# many threads and holds a SQLite connection; forking that state into a child
# is unsafe, whereas spawn re-imports this module cleanly with no inherited
# locks or file handles.
_MP_CONTEXT = multiprocessing.get_context("spawn")

# A queued scan whose sampled pages all fail OCR (one MuPDF can't rasterise,
# say) is tried again on the next run - but only this many runs in a row. After
# that it leaves the queue marked ``index_error = OCR_FAILED``, rather than
# costing a full sample of page renders on every run for good. A manual Re-OCR
# or a change to the OCR languages puts it back.
MAX_UNREADABLE_RUNS = 3
OCR_FAILED = "ocr-failed"

_THUMBNAIL_TIMEOUT = 30  # seconds

# Cap the archive listing we scan for a cover image so a maliciously large
# central directory can't stall a thumbnail worker.
_ARCHIVE_LIST_CAP = 5000

# Ceiling on the bytes we let py7zr decompress for a single cover image. Covers
# are ordinary page images, so 256 MiB is generous; the cap also doubles as a
# decompression-bomb guard for the in-memory 7z extraction path.
_ARCHIVE_MEMBER_SIZE_CAP = 256 * 1024 * 1024

# Neutral category assigned when folder-name inference is turned off (globally
# or per-system). Matches the fallback already used by ``agnostic_category``.
UNCATEGORIZED = "uncategorized"

# Marker file placed at a system root (``books/<system>/.no-auto-category``) to
# disable folder-name category inference for just that system.
NO_AUTO_CATEGORY_MARKER = ".no-auto-category"

# Marker files declaring a folder to be a *system container* — a folder whose
# immediate children are systems rather than categories (issues #261, #262,
# #301). Each has an equivalent folder-name suffix (see _CONTAINER_SUFFIXES) so
# the convention works for users who can't easily create dotfiles.
PARENT_SYSTEM_MARKER = ".parent-system-container"
ONE_PAGE_MARKER = ".one-page-container"
# The system-agnostic collection: books that belong to no particular system
# (generic dungeon geomorphs, stat-block-free adventures). A sibling of the
# one-page collection — same "immediate subfolder is the category" behaviour,
# and likewise only one folder can be it.
AGNOSTIC_MARKER = ".system-agnostic-container"
# A *family* groups related but distinct systems that share a lineage
# ("d20 System" holding Pathfinder and Mutants & Masterminds) — unlike a parent
# system, whose children are editions of one game (issue #301).
SYSTEM_FAMILY_MARKER = ".system-family-container"
# A *publisher* groups the systems one company puts out ("Paizo" holding
# Pathfinder and Starfinder).
PUBLISHER_MARKER = ".publisher-container"
# A *generic* container is the escape hatch: "these children are systems" and
# nothing more. It claims no relationship between them, so it propagates no
# metadata — for users whose shelf doesn't fit the named kinds.
GENERIC_MARKER = ".container"

# Marker file equivalent to the ``(nsfw)`` folder-name suffix, for parity with
# the other folder-level indicators.
NSFW_MARKER = ".nsfw"

# Marker file declaring that a folder's images are token-editor frames (overlay
# art), read by ``routers/token_frames``. It is deliberately *not* in
# CONTAINER_MARKERS: those describe how a books-tree folder's children relate to
# each other and feed the container precedence chain, whereas this says nothing
# about the folder's children and applies under ``tokens/`` at any depth. It
# lives here so the file manager can badge such a folder without importing a
# router, and so every folder marker is spelled out in one place.
FRAMES_MARKER = ".frames-container"

# Galleries fed from book folders (issue #1008). Adventures and supplements ship
# their maps, tokens and soundtrack beside the book, and a large library is not
# going to be reorganised to move them into maps/, tokens/ or audio/. With the
# ``book_folder_media_in_galleries`` setting on, a folder under books/ or the
# armory that these markers (or its name) declare is also read into that gallery:
# its files stay where they are and stay on the shelf too.
#
# Like FRAMES_MARKER these say what a folder's *files* are, not how its children
# relate, so they are not in CONTAINER_MARKERS. A folder and everything beneath
# it is covered; the innermost declaration wins, so ``Maps/Ambience`` is audio.
MAPS_FOLDER_MARKER = ".maps-container"
TOKENS_FOLDER_MARKER = ".tokens-container"
AUDIO_FOLDER_MARKER = ".audio-container"
BOOK_FOLDER_MEDIA_MARKERS = {
    MAPS_FOLDER_MARKER: "maps",
    TOKENS_FOLDER_MARKER: "tokens",
    AUDIO_FOLDER_MARKER: "audio",
}
# Words that make a folder's *name* declare one, matched as whole words
# (singular or plural) the way CATEGORY_MAP is: "Battle Maps", "Monster Tokens",
# "Soundtrack". Maps reuse CATEGORY_MAP's own map words, so a folder the shelf
# files under the ``map`` category is the same folder the gallery reads.
BOOK_FOLDER_MEDIA_WORDS = {
    "tokens": ["token"],
    "audio": ["audio", "music", "soundtrack", "sound", "ambience", "sfx", "sound effect"],
}

# Container kinds stored in ``GameSystem.container_kind``.
CONTAINER_PARENT = "parent"
CONTAINER_ONE_PAGE = "one-page"
CONTAINER_AGNOSTIC = "agnostic"
CONTAINER_FAMILY = "family"
CONTAINER_PUBLISHER = "publisher"
CONTAINER_GENERIC = "generic"

# Kinds that describe *the* collection of their sort, not a shelf that can be
# repeated. Two "one-page RPGs" folders would each claim to be the home of every
# tiny game, and books in one would be filed under a different system than
# identical books in the other — so the UI offers these only when no folder
# already claims them.
SINGLETON_CONTAINER_KINDS = frozenset({CONTAINER_ONE_PAGE, CONTAINER_AGNOSTIC})

# A container's own shelf (issue #446): ``books/Dungeons & Dragons/shared-library/``
# holds the books that belong to the whole container rather than one of its
# systems - a Forgotten Realms sourcebook beside the 5e and 5.5e editions. The
# name is reserved, never a child system, and its books sit on the container's
# own row, with category folders inside it exactly as under any system.
SHARED_LIBRARY_FOLDER = "shared-library"
# The kinds whose children are systems a book can be shared across. A one-page
# collection's subfolders are each a tiny game of their own, and the agnostic
# collection's are categories, so neither has a shared shelf.
SHARED_LIBRARY_KINDS = frozenset(
    {CONTAINER_PARENT, CONTAINER_FAMILY, CONTAINER_PUBLISHER, CONTAINER_GENERIC}
)

# Precedence when a folder carries more than one container declaration, most
# specific first: a folder claiming both "parent system" and "publisher" is
# read as the parent system, because that makes the stronger claim about how
# its children relate to each other (issue #301). Marker files and folder-name
# suffixes are resolved against this same order, so the two spellings can never
# disagree about which kind wins. The generic kind is last — it claims only
# "these are systems", so any named kind outranks it.
CONTAINER_PRECEDENCE = (
    CONTAINER_PARENT,
    CONTAINER_ONE_PAGE,
    CONTAINER_AGNOSTIC,
    CONTAINER_FAMILY,
    CONTAINER_PUBLISHER,
    CONTAINER_GENERIC,
)

# Marker file for each container kind, keyed by kind.
CONTAINER_MARKERS = {
    CONTAINER_PARENT: PARENT_SYSTEM_MARKER,
    CONTAINER_ONE_PAGE: ONE_PAGE_MARKER,
    CONTAINER_AGNOSTIC: AGNOSTIC_MARKER,
    CONTAINER_FAMILY: SYSTEM_FAMILY_MARKER,
    CONTAINER_PUBLISHER: PUBLISHER_MARKER,
    CONTAINER_GENERIC: GENERIC_MARKER,
}

# Folder-name suffixes (matched case-insensitively, like ``(nsfw)``) that
# declare a container without needing a marker file.
_CONTAINER_SUFFIXES = {
    "parent-system": CONTAINER_PARENT,
    "one-page": CONTAINER_ONE_PAGE,
    "system-agnostic": CONTAINER_AGNOSTIC,
    "system-family": CONTAINER_FAMILY,
    "publisher": CONTAINER_PUBLISHER,
    "container": CONTAINER_GENERIC,
}

CATEGORY_MAP = {
    "core": ["core", "rulebook", "rules", "phb", "dmg", "mm", "basic"],
    "supplement": ["supplement", "expansion", "sourcebook", "guide", "companion"],
    "adventure": ["adventure", "module", "campaign", "scenario", "quest"],
    "character-sheet": ["character sheet", "charsheet"],
    "map": ["map", "battlemap", "battle map", "dungeon map"],
    "handout": ["handout", "reference", "cheat", "quick ref", "screen"],
    "homebrew": ["homebrew", "custom", "house rules", "unofficial"],
    "starter-set": ["starter set", "starter kit", "beginner box", "boxed set", "essentials"],
    # Last so a more specific word in a longer name still decides ("Zine Maps"
    # stays a map); "zine" matches whole words only, never inside "magazine".
    "magazine": ["magazine", "zine", "fanzine", "periodical"],
}

# Folder names that pick a category only when they are the *whole* folder name
# (singular or plural). These words are too broad for CATEGORY_MAP's any-word
# matching: as part of a longer name they would override a more specific word
# ("Player Handouts", "GM Screens", "Cheat Sheets", "Source Adventures").
CATEGORY_EXACT_NAMES = {
    "player": "core",
    "gm": "core",
    "game master": "core",
    "sheet": "character-sheet",
    "source": "supplement",
    # "Player Journals" and "Open Issues" are not periodicals, so these name the
    # magazine shelf only on their own.
    "journal": "magazine",
    "issue": "magazine",
    "back issue": "magazine",
}

# --- Wargames (the armory) ---------------------------------------------------
#
# A wargame system's books are filed by faction as much as by kind of book
# (``armory/Warhammer 40,000/10th/Factions/Necrons/Codex - Necrons.pdf``), so its
# folders are read with their own vocabulary. It has to be separate rather than
# merged into CATEGORY_MAP: "campaign" there means an adventure, while a
# wargame's campaign book is a category of its own. The slugs match
# GrimoireCodexDB's book categories.

#: A faction's own rules: codexes, battletomes, "Armies of ...". Also the
#: default for a book filed in a faction folder whose name says nothing else.
ARMY_BOOK = "army-book"

# Checked in order, first match wins, so the more specific kinds come first:
# "Codex Supplement" is a supplement before it is a codex, and a points or
# balance update is errata whatever army it names.
WARGAME_CATEGORY_MAP = {
    "errata": [
        "errata",
        "faq",
        "dataslate",
        "balance",
        "rules update",
        "rules commentary",
        "designer commentary",
        "points",
        "munitorum",
        "battle profile",
    ],
    "mission-pack": [
        "mission",
        "chapter approved",
        "tournament",
        "general's handbook",
        "generals handbook",
        "matched play",
    ],
    "campaign": ["campaign", "crusade", "path to glory", "narrative", "turning point", "historical"],
    "unit-reference": [
        "technical readout",
        "record sheet",
        "datacard",
        "datasheet",
        "unit card",
        "unit reference",
    ],
    "painting-guide": ["painting", "paint", "hobby", "eavy metal", "terrain building"],
    "lore": ["lore", "novel", "fiction", "black library", "art book", "artbook"],
    "magazine": ["magazine", "white dwarf", "shrapnel", "zine", "periodical"],
    "starter-set": ["starter set", "starter", "box set", "boxed set", "combat patrol", "spearhead"],
    "supplement": ["supplement", "expansion", "imperial armour", "operations", "sourcebook"],
    "core": ["core", "rulebook", "rules", "total warfare", "basic"],
    ARMY_BOOK: [
        "codex",
        "battletome",
        "army book",
        "armies",
        "army",
        "liber",
        "field manual",
        "index",
        "faction",
    ],
}

# Whole-name-only matches, as CATEGORY_EXACT_NAMES is for role-playing books.
WARGAME_CATEGORY_EXACT_NAMES = {
    "tro": "unit-reference",
    "missions": "mission-pack",
}

# Markers that settle what a folder in a wargame system is when its name would
# be read the other way: "Imperial Armour" is not an army, and a faction named
# after a category word ("Legions of Nagash" contains no keyword, but "The
# Armies of Order" would) is still a faction.
FACTION_MARKER = ".faction"
CATEGORY_MARKER = ".category"

# Normalized folder names (after slugify) that are treated as the system-agnostic
# collection. Books placed in any of these folders use their immediate subfolder
# name as the category label instead of going through the normal CATEGORY_MAP.
_SYSTEM_AGNOSTIC_SLUGS = frozenset(
    {
        "system-agnostic",
        "generic",
        "any",
    }
)

# Normalized folder names treated as the "one-page / small RPG" collection — a
# special sibling of the system-agnostic collection (issue #202). Books here use
# their immediate subfolder name as the category label, exactly like agnostic.
_ONE_PAGE_SLUGS = frozenset(
    {
        "one-page-rpgs",
        "single-page-rpgs",
        "one-shot-rpgs",
        # Not literally one page, but the same organizing problem: a pile of
        # tiny single-book games that each deserve to be their own system
        # without cluttering the main grid (issue #262).
        "micro-rpgs",
    }
)

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tiff", ".svg"}
PDF_EXTS = {".pdf"}
# Plain-text book formats (issue #200). Paginated synthetically and indexed for
# full-text search; see indexer/text_documents.py.
TEXT_DOC_EXTS = {".txt", ".md", ".rtf"}
# Every extension registered as a *book*. ``.epub``/``.djvu`` are opened by
# PyMuPDF exactly like PDFs (issue #373); the text formats are decoded instead.
DOC_EXTS = {".pdf", ".epub", ".djvu"} | TEXT_DOC_EXTS
# Animated battlemaps (issue: CzePeku and similar publishers ship looping video
# variants alongside the stills). Registered and served like any other map, and
# thumbnailed from a decoded frame — the image bundles a purpose-built
# decode-only ffmpeg (~4.7 MB) for exactly this; see indexer/video_frames.py.
MAP_VIDEO_EXTS = {".webm", ".mp4"}
# Universal VTT exports: a JSON envelope carrying the map image as base64 plus
# wall/portal/light data. Registered so the file is visible and downloadable in
# the gallery; its contents are not parsed during the scan.
VTT_DATA_EXTS = {".uvtt", ".dd2vtt"}
# Map-tree extensions with no *still raster to measure or serve as a page*: the
# video viewer plays the original and the VTT viewer parses it client-side.
# Note this is no longer about thumbnails — both formats now produce one — so do
# not reuse it as a "cannot be thumbnailed" test.
MAP_OPAQUE_EXTS = MAP_VIDEO_EXTS | VTT_DATA_EXTS
MAP_IMAGE_EXTS = IMAGE_EXTS | PDF_EXTS | MAP_OPAQUE_EXTS
# Animated tokens (issue #1083). WebM alone: it is what VTT token packs ship,
# because it carries transparency. An .mp4 has none, so one under tokens/ is
# far more likely a misfiled animated map than a token. Thumbnailed from a
# frame through the same decode-only ffmpeg as animated maps.
TOKEN_VIDEO_EXTS = {".webm"}
TOKEN_EXTS = IMAGE_EXTS | TOKEN_VIDEO_EXTS

# Browser-playable MIME types for the animated battlemap formats. Used when
# serving the file so <video> gets a type it will actually decode rather than
# the "image/webm" that a naive f"image/{ext}" would produce.
MAP_VIDEO_MIME = {".webm": "video/webm", ".mp4": "video/mp4"}


def map_video_mime(ext: str) -> Optional[str]:
    """MIME type for an animated map extension, or None if it is not a video."""
    return MAP_VIDEO_MIME.get(ext.lower())


def is_vtt_data(filename: str) -> bool:
    """True for a Universal VTT export (.uvtt/.dd2vtt) — a JSON envelope."""
    return Path(filename).suffix.lower() in VTT_DATA_EXTS
# 3D printable models are declared in indexer/models3d.py — a per-format
# capability table (viewable / thumbnailable / which loader), not just an
# extension set, so it lives beside the code that reads those files.

# `.m4b` is the audiobook flavour of `.m4a` - the same MP4/AAC container (issue #564).
AUDIO_EXTS = {".mp3", ".ogg", ".opus", ".flac", ".wav", ".m4a", ".m4b", ".aac"}
# Archive files shown alongside books in a category and served/bundled as opaque
# blobs (their contents are not extracted during the scan).  Comic-book variants
# (.cbz/.cbr/.cb7/.cbt) additionally get a first-image thumbnail, see
# generate_thumbnail.  Multi-suffix names (.tar.gz/.tar.bz2) are matched by
# archive_ext() rather than Path.suffix.
ARCHIVE_EXTS = {
    ".zip",
    ".cbz",
    ".rar",
    ".cbr",
    ".7z",
    ".cb7",
    ".tar",
    ".cbt",
    ".tar.gz",
    ".tgz",
    ".tar.bz2",
    ".tbz2",
}
# Comic-book archives whose first image is used as a cover thumbnail.
_COMIC_ARCHIVE_EXTS = {".cbz", ".cbr", ".cb7", ".cbt"}

# Archives recognised in the maps/tokens/audio trees (issue #250).  Map packs and
# art collections ship supplementary files (PSD, STL, …) bundled next to the
# images; the archive is registered as an opaque item so it stays visible and
# downloadable in the gallery.  Comic-book variants are books-only — a .cbz in
# the maps tree is a book that has been misfiled, not a map pack — so this is
# ARCHIVE_EXTS minus the comic extensions.
MEDIA_ARCHIVE_EXTS = ARCHIVE_EXTS - _COMIC_ARCHIVE_EXTS
# Basenames (sans extension) treated as folder cover art for audio tracks.
_AUDIO_COVER_STEMS = {"cover", "folder"}

_ARCHIVE_MIME = {
    ".zip": "application/zip",
    ".cbz": "application/vnd.comicbook+zip",
    ".rar": "application/vnd.rar",
    ".cbr": "application/vnd.comicbook-rar",
    ".7z": "application/x-7z-compressed",
    ".cb7": "application/x-7z-compressed",
    ".tar": "application/x-tar",
    ".cbt": "application/x-tar",
    ".tar.gz": "application/gzip",
    ".tgz": "application/gzip",
    ".tar.bz2": "application/x-bzip2",
    ".tbz2": "application/x-bzip2",
}

_OPF_NS = {
    "dc": "http://purl.org/dc/elements/1.1/",
    "opf": "http://www.idpf.org/2007/opf",
}

# Metadata-refresh modes for scan_library / _apply_opf_to_book.
METADATA_MODES = ("new", "missing", "replace")

# Book fields that can be sourced from an OPF sidecar.
# Note: OPF ``tags`` are applied separately via the shared-tag service (issue
# #235); they are intentionally NOT in this setattr list (no column to set).
_OPF_BOOK_FIELDS = (
    "title",
    "authors",
    "description",
    "publisher",
    "year",
    "isbn",
    "product_code",
    "language",
)

# The ``dc:identifier opf:scheme`` Grimoire writes a product code under (issue
# #479). Reading also accepts the aliases below, compared case-insensitively,
# because an OPF written by hand or by another tool may say "SKU" instead.
PRODUCT_CODE_SCHEME = "PRODUCT_CODE"
PRODUCT_CODE_SCHEMES = frozenset({"product_code", "productcode", "sku"})

# Ceiling on a "text" book we will decode and paginate (.txt/.md/.rtf, issue
# #200). Well above any real homebrew document, but low enough that a stray
# multi-hundred-MB log file can't stall the scan or exhaust memory.
_TEXT_FILE_SIZE_CAP = 32 * 1024 * 1024

# Ceiling on a single page image decompressed out of a comic archive (issue
# #180). Comic pages are ordinary scans; anything past this is a
# decompression-bomb attempt rather than a page.
_COMIC_PAGE_SIZE_CAP = 128 * 1024 * 1024
# ComicInfo.xml is a few kilobytes of XML; one this large is not a real one.
_COMIC_INFO_SIZE_CAP = 1024 * 1024

# Thumbnail box per media collection, shared by the scan and by a file replaced
# through upload (issue #870), so both render the same size. Models are square:
# a miniature is rendered into a fixed box rather than cropped from a source
# image, so there is no aspect to preserve.
MEDIA_THUMB_SIZES: dict[str, tuple[int, int]] = {
    "maps": (300, 400),
    "tokens": (200, 200),
    "models": (300, 300),
}
