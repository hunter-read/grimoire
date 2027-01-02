"""Opening fitz-backed documents with the app-wide reflow layout.

EPUB is reflowable: ``len(doc)`` depends on the layout box passed to
``Document.layout()``. If the indexer and the reader laid out differently, a
search hit on "page 12" would point at different text than the reader shows on
page 12. ``EPUB_LAYOUT_WIDTH``, ``_HEIGHT`` and ``_FONTSIZE`` pin one layout
app-wide so page numbers mean the same thing everywhere; ``open_document``
applies it (``apply_reflow_layout``) on every open.

A leaf module, importing only PyMuPDF and the standard library, so a render worker can open documents
without loading the indexer package (and SQLAlchemy with it).
``backend.indexer.formats`` re-exports everything here.
"""
import zipfile
from pathlib import PurePosixPath

import pymupdf

# --- EPUB / reflowable layout --------------------------------------------------
# A fixed A4-ish box at a fixed font size. The exact numbers matter far less than
# that they never change: page counts, FTS page anchors, cached page renders, and
# stored reading positions are all derived from this layout. Changing it
# re-paginates every reflowable book in the library and invalidates their search
# anchors, so treat it as a stored-data format constant, not a display tweak.
EPUB_LAYOUT_WIDTH = 600
EPUB_LAYOUT_HEIGHT = 800
EPUB_LAYOUT_FONTSIZE = 11


def apply_reflow_layout(doc: "pymupdf.Document") -> None:
    """Pin a reflowable document to the app-wide layout box.

    Safe to call on any document: fixed-layout formats ignore it. Keeping this
    in one function is what guarantees the indexer and the reader agree on what
    "page 12" means.
    """
    if getattr(doc, "is_reflowable", False):
        doc.layout(
            width=EPUB_LAYOUT_WIDTH,
            height=EPUB_LAYOUT_HEIGHT,
            fontsize=EPUB_LAYOUT_FONTSIZE,
        )


# --- Zipped documents ------------------------------------------------------------
# MuPDF lays out a whole EPUB before it can say how many pages it has, holding
# every chapter's markup parsed: about 33 MB of memory for each megabyte. Markup
# is text and compresses many times over, so a file of a few kilobytes can ask for
# gigabytes. The longest books are a few megabytes of it.
MAX_MARKUP_BYTES = 32 * 1024 * 1024
# Pictures, fonts and media are not laid out, so they are not counted - unless one
# compresses as only markup does, whatever its name says.
_MEDIA_EXTS = frozenset(
    ".jpg .jpeg .png .gif .webp .bmp .tif .tiff .jxl .avif .ttf .otf .ttc .woff .woff2 "
    ".eot .svgz .mp3 .m4a .mp4 .m4v .mov .aac .flac .ogg .opus .webm .wav".split()
)
_MEDIA_RATIO = 50


class DocumentTooLarge(RuntimeError):
    """A document that would take far more memory to lay out than a book does."""


def check_document(filepath: str) -> None:
    """Refuse a zipped document (an EPUB) with more markup than a book holds.

    And a gzipped one: no kind of book is, but MuPDF would unpack and lay it out.
    Goes by what the file is rather than what it is called, as MuPDF does. One
    that can't be read is left for MuPDF to refuse.
    """
    try:
        with open(filepath, "rb") as handle:
            magic = handle.read(4)
        if magic.startswith(b"\x1f\x8b"):
            raise DocumentTooLarge("It is a gzip file, not a document")
        if magic != b"PK\x03\x04":
            return
        with zipfile.ZipFile(filepath) as archive:
            markup = sum(
                member.file_size
                for member in archive.infolist()
                if PurePosixPath(member.filename).suffix.lower() not in _MEDIA_EXTS
                or member.file_size > _MEDIA_RATIO * max(member.compress_size, 1)
            )
    except (OSError, ValueError, zipfile.BadZipFile, NotImplementedError):
        return
    if markup > MAX_MARKUP_BYTES:
        raise DocumentTooLarge(
            f"It holds {markup // 1_048_576} MB of text and markup, more than the "
            f"{MAX_MARKUP_BYTES // 1_048_576} MB a document may"
        )


def open_document(filepath: str) -> "pymupdf.Document":
    """Open a fitz-backed document with the shared reflow layout applied.

    Every read path (page count, text extraction, thumbnail, page render) goes
    through here so no caller can accidentally paginate an EPUB differently.
    """
    check_document(filepath)
    doc = pymupdf.open(filepath)
    apply_reflow_layout(doc)
    return doc
