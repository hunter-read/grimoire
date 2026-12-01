"""Plain-text book formats: .txt, .md, .rtf (issue #200).

Lots of homebrew content predates PDF — forum-era ``.rtf`` files, ``.txt`` notes,
``.md`` write-ups. These have no intrinsic pagination, so to reuse the paged
reader, the per-page FTS rows, and page-anchored search results, we impose one:
the decoded text is split into fixed-size pages at paragraph boundaries.

Pagination is deterministic — the same bytes always produce the same pages — so
a search hit on page 4 keeps pointing at page 4 across rescans.
"""
import logging
from pathlib import Path
from typing import Optional

from .constants import _TEXT_FILE_SIZE_CAP
from .formats import TEXT_PAGE_CHARS, TEXT_EXTS

logger = logging.getLogger("grimoire.indexer")


# UTF-32 marks come first: the little-endian one starts with the UTF-16 LE mark.
_BOM_ENCODINGS = (
    (b"\xff\xfe\x00\x00", "utf-32"),
    (b"\x00\x00\xfe\xff", "utf-32"),
    (b"\xff\xfe", "utf-16"),
    (b"\xfe\xff", "utf-16"),
)

# How much of a BOM-less file to sample before deciding it is UTF-16: one byte
# column must be at least this share NUL, and the other at most the second.
_UTF16_SNIFF_BYTES = 4096
_UTF16_NUL_SHARE = 0.6
_UTF16_OTHER_NUL_MAX = 0.05


def _sniff_bomless_utf16(raw: bytes) -> Optional[str]:
    """Name the UTF-16 byte order of a file saved without a BOM, if it is one.

    UTF-16 text in a Latin script has a NUL in every other byte: the odd bytes
    in little-endian, the even ones in big-endian. Curly quotes and dashes
    break the run here and there, so only most of the column need be NUL.
    Text in any 8-bit encoding almost never contains a NUL, so a column that is
    mostly NULs while the other has next to none is a reliable sign. Text in
    other scripts (Cyrillic, Greek, CJK) has no such column and is not
    recognised without a BOM.
    """
    sample = raw[:_UTF16_SNIFF_BYTES]
    sample = sample[: len(sample) - len(sample) % 2]
    if len(sample) < 4:
        return None
    half = len(sample) // 2
    even_nuls = sample[0::2].count(0)
    odd_nuls = sample[1::2].count(0)
    if odd_nuls >= half * _UTF16_NUL_SHARE and even_nuls <= half * _UTF16_OTHER_NUL_MAX:
        return "utf-16-le"
    if even_nuls >= half * _UTF16_NUL_SHARE and odd_nuls <= half * _UTF16_OTHER_NUL_MAX:
        return "utf-16-be"
    return None


def _decode(raw: bytes) -> str:
    """Decode file bytes to text, tolerating the encodings old files show up in.

    A UTF-32 or UTF-16 byte-order mark (Windows Notepad's "Unicode" save) is
    honoured first, then BOM-less UTF-16 is sniffed. Without that, a file with a
    BOM fails UTF-8 and "succeeds" as cp1252, and one without passes as UTF-8
    (NUL is valid there): either way a NUL lands between every letter. Then it
    tries UTF-8 (with BOM detection), the legacy Windows codepage that forum-era
    files were usually saved in, and finally falls back to lossy UTF-8 so a
    single bad byte never costs us the whole document.
    """
    wide = next((enc for bom, enc in _BOM_ENCODINGS if raw.startswith(bom)), None)
    wide = wide or _sniff_bomless_utf16(raw)
    if wide:
        try:
            return raw.decode(wide)
        except UnicodeDecodeError:
            # A truncated or corrupt wide file: keep what decodes rather than
            # dropping to an 8-bit codec that would garble all of it.
            return raw.decode(wide, errors="replace")
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def read_text_document(filepath: str) -> Optional[str]:
    """Read a text-family file and return its plain text, or None on failure.

    ``.rtf`` is unwrapped to plain text via striprtf; ``.txt``/``.md`` are used
    as-is (Markdown keeps its source markers, which are what a user searching
    for a heading would type anyway). Never raises — callers treat None as
    "no text available".
    """
    path = Path(filepath)
    ext = path.suffix.lower()
    if ext not in TEXT_EXTS:
        return None
    try:
        size = path.stat().st_size
    except OSError as exc:
        logger.debug(f"Could not stat text document '{filepath}': {exc}")
        return None
    # Guard against a multi-hundred-MB "text" file stalling the scan or
    # exhausting memory; such a file is not a book anyone reads in a browser.
    if size > _TEXT_FILE_SIZE_CAP:
        logger.warning(
            f"Text document '{filepath}' is {size} bytes, over the "
            f"{_TEXT_FILE_SIZE_CAP}-byte cap - skipping text extraction."
        )
        return None
    try:
        raw = path.read_bytes()
    except OSError as exc:
        logger.debug(f"Could not read text document '{filepath}': {exc}")
        return None

    text = _decode(raw)
    if ext == ".rtf":
        try:
            from striprtf.striprtf import rtf_to_text

            text = rtf_to_text(text, errors="ignore")
        except Exception as exc:
            # A malformed RTF should degrade to "unsearchable", not fail the scan.
            logger.warning(f"Could not parse RTF '{filepath}': {exc}")
            return None
    # Windows files end lines with CRLF (and old Mac ones with CR). Pagination
    # splits paragraphs on a blank "\n\n" line, so without this a Notepad file
    # read as one giant page.
    return text.replace("\r\n", "\n").replace("\r", "\n")


def paginate(text: str, page_chars: int = TEXT_PAGE_CHARS) -> list[str]:
    """Split text into fixed-size pages, breaking at paragraph boundaries.

    Splitting on blank lines keeps paragraphs intact so a page break never lands
    mid-sentence. A single paragraph longer than ``page_chars`` becomes its own
    oversized page rather than being cut arbitrarily.

    Always returns at least one page for non-empty input, so a short file still
    reads as a one-page book.
    """
    if not text.strip():
        return []

    paragraphs = text.split("\n\n")
    pages: list[str] = []
    current: list[str] = []
    length = 0

    for para in paragraphs:
        para_len = len(para) + 2  # the separator we rejoin with
        # Start a new page when this paragraph would overflow the current one,
        # unless the page is still empty (an oversized paragraph must go
        # somewhere, and splitting it would break mid-sentence).
        if current and length + para_len > page_chars:
            pages.append("\n\n".join(current).strip())
            current, length = [], 0
        current.append(para)
        length += para_len

    if current:
        tail = "\n\n".join(current).strip()
        if tail:
            pages.append(tail)
    return pages


def extract_text_pages(filepath: str) -> list[dict]:
    """Return ``[{page, content}, …]`` for a text-family document.

    Mirrors the shape ``extract_text_from_pdf`` returns so ``index_book_text``
    can insert either into the FTS index without caring which produced it.
    """
    text = read_text_document(filepath)
    if not text:
        return []
    return [{"page": i, "content": content} for i, content in enumerate(paginate(text), start=1)]


def text_page_count(filepath: str) -> int:
    """Number of synthetic pages in a text-family document (0 if unreadable)."""
    text = read_text_document(filepath)
    if not text:
        return 0
    return len(paginate(text))
