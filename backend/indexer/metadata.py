"""Sidecar and embedded metadata: audio tags/art, Calibre OPF, and scope resolution."""
import os
import re
import logging
from pathlib import Path
from typing import Any, Optional, Tuple
from xml.etree import ElementTree

import defusedxml.ElementTree as SafeElementTree

from .. import library_links
from ..metadata.formats import COVER_SUFFIX
from ..models import Book
from ..models.collections import SECTIONS
from ..models.game_types import ARMORY_FOLDER_NAMES, ARMORY_SECTION
from ..models.languages import stored_language
from ..text.entities import decode_entities
from .constants import (
    IMAGE_EXTS,
    _AUDIO_COVER_STEMS,
    _OPF_BOOK_FIELDS,
    _OPF_NS,
    PRODUCT_CODE_SCHEMES,
)

logger = logging.getLogger("grimoire.indexer")


# ---------------------------------------------------------------------------
# Audio metadata + cover art
# ---------------------------------------------------------------------------


# Easy-mode tag names and the ID3 frames that hold them.
_ID3_FRAMES = {
    "title": "TIT2",
    "artist": "TPE1",
    "album": "TALB",
    "tracknumber": "TRCK",
    "discnumber": "TPOS",
}


def _read_audio_metadata(filepath: str) -> dict:
    """Read duration and embedded tags from an audio file (best-effort).

    Returns a dict with ``duration`` (float seconds), ``title``, ``artist``,
    ``album`` (strings, blank when absent), ``track_number`` / ``disc_number``
    (ints, 0 when absent) and ``embedded_art`` (bool — whether the file carries
    embedded cover art).  Never raises; on any failure it returns zeroed/empty
    values so scanning continues.

    ``read`` says whether the file's tags were actually parsed. A file that
    could not be opened comes back looking exactly like one with no tags, and a
    caller about to overwrite stored values needs to tell the two apart.
    """
    info = {
        "duration": 0.0,
        "title": "",
        "artist": "",
        "album": "",
        "track_number": 0,
        "disc_number": 0,
        "embedded_art": False,
        "read": False,
    }
    try:
        from mutagen import File as MutagenFile  # local import keeps startup light

        easy = MutagenFile(filepath, easy=True)
        if easy is not None:
            if getattr(easy, "info", None) is not None:
                length = getattr(easy.info, "length", 0) or 0
                info["duration"] = round(float(length), 3)

            # Easy mode wraps ID3 only for MP3: WAV and AIFF hand back the raw
            # ID3 tags, keyed by frame, so read those by frame id instead.
            raw = getattr(easy, "tags", None)
            id3 = raw if hasattr(raw, "getall") else None

            def _first(key: str) -> str:
                if id3 is not None:
                    frames = id3.getall(_ID3_FRAMES[key])
                    val = frames[0].text if frames else None
                else:
                    val = easy.get(key) if hasattr(easy, "get") else None
                if isinstance(val, (list, tuple)) and val:
                    return str(val[0]).strip()
                return str(val).strip() if val else ""

            info["title"] = _first("title")
            info["artist"] = _first("artist")
            info["album"] = _first("album")
            info["track_number"] = _leading_number(_first("tracknumber"))
            info["disc_number"] = _leading_number(_first("discnumber"))
            info["read"] = True

        info["embedded_art"] = _has_embedded_art(filepath)
    except Exception as exc:
        logger.debug(f"Could not read audio metadata for '{filepath}': {exc}")
    return info


def _leading_number(value: str) -> int:
    """The position in a track/disc tag: ``"3/12"`` -> 3, ``"03"`` -> 3.

    ID3 ``TRCK``/``TPOS`` and the Vorbis/MP4 equivalents store "n" or "n/total";
    only the position matters for ordering. Anything unreadable is 0, the same
    as no tag at all.
    """
    match = re.match(r"\s*(\d+)", value or "")
    return int(match.group(1)) if match else 0


def _has_embedded_art(filepath: str) -> bool:
    """Return True if the audio file carries embedded cover art."""
    try:
        return _extract_embedded_art(filepath) is not None
    except Exception:
        return False


def _extract_embedded_art(filepath: str) -> Optional[Tuple[bytes, str]]:
    """Return ``(image_bytes, mime)`` for embedded cover art, or None.

    Handles ID3 APIC (MP3), FLAC/Opus PICTURE blocks, and MP4/M4A/M4B ``covr`` atoms.
    """
    try:
        from mutagen import File as MutagenFile

        audio = MutagenFile(filepath)
        if audio is None:
            return None

        # FLAC / OggOpus expose .pictures
        pics = getattr(audio, "pictures", None)
        if pics:
            pic = pics[0]
            return (bytes(pic.data), getattr(pic, "mime", "") or "image/jpeg")

        tags = getattr(audio, "tags", None)
        if not tags:
            return None

        # ID3 APIC frames (MP3, sometimes WAV/AIFF)
        if hasattr(tags, "getall"):
            apics = tags.getall("APIC")
            if apics:
                apic = apics[0]
                return (bytes(apic.data), getattr(apic, "mime", "") or "image/jpeg")

        # MP4 / M4A / M4B cover atoms
        covr = tags.get("covr") if hasattr(tags, "get") else None
        if covr:
            cover = covr[0]
            fmt = getattr(cover, "imageformat", None)
            mime = "image/png" if fmt == 14 else "image/jpeg"  # 14 == PNG in MP4Cover
            return (bytes(cover), mime)
    except Exception as exc:
        logger.debug(f"Could not extract embedded art from '{filepath}': {exc}")
    return None


def is_folder_cover_name(filename: str) -> bool:
    """True if ``filename`` is a folder-cover image (``cover.*`` / ``folder.*``).

    The folder-cover convention claims such a file as shelf artwork for the
    folder it sits in, so collection walks skip it rather than registering it as
    an item of its own (issue #372).
    """
    p = Path(filename)
    return p.stem.lower() in _AUDIO_COVER_STEMS and p.suffix.lower() in IMAGE_EXTS


def is_exported_cover_name(filename: str) -> bool:
    """True if ``filename`` is a cover image written by the sidecar exporter.

    Export names a book's cover ``<stem>.cover.jpg`` and writes it beside the
    book. That file is an *export artifact*, not library content, so the books
    walk must skip it — indexing it would create a book whose own exported cover
    is ``<stem>.cover.cover.jpg``, and every rescan would add another level
    without bound.

    Unlike :func:`is_folder_cover_name` this is not anchored to a folder: an
    exported cover is identified by its compound suffix wherever it sits, which
    is exactly what the suffix was chosen to make possible.
    """
    return filename.lower().endswith(COVER_SUFFIX)


def _find_folder_artwork(folder: str) -> Optional[str]:
    """Return the path of a ``cover.*`` / ``folder.*`` image in ``folder``, or None."""
    try:
        for entry in os.scandir(folder):
            if not entry.is_file():
                continue
            if is_folder_cover_name(entry.name):
                return entry.path
    except OSError:
        # Folder unreadable/missing → no artwork; genuinely expected, not an error.
        pass
    return None


# ---------------------------------------------------------------------------
# Calibre / OPF sidecar metadata
# ---------------------------------------------------------------------------


def _valid_isbn(value: str) -> bool:
    """Check the check digit of an already-normalised ISBN-10/13.

    ``value`` must be uppercase with separators removed.  Anything that is not a
    well-formed ISBN-10 or ISBN-13 returns False, so a UUID that somehow carried
    an ``ISBN`` scheme is still rejected rather than stored.
    """
    if len(value) == 10:
        if not (value[:9].isdigit() and (value[9].isdigit() or value[9] == "X")):
            return False
        total = sum((10 - i) * int(d) for i, d in enumerate(value[:9]))
        total += 10 if value[9] == "X" else int(value[9])
        return total % 11 == 0
    if len(value) == 13:
        if not value.isdigit():
            return False
        total = sum(int(d) * (1 if i % 2 == 0 else 3) for i, d in enumerate(value))
        return total % 10 == 0
    return False


def _parse_opf_isbn(root: ElementTree.Element) -> str:
    """Return the first valid ISBN from ``dc:identifier opf:scheme="ISBN"``.

    Unscoped identifiers stay ignored: Calibre writes its internal UUID as a
    bare identifier, and reading those would fill the ISBN field with noise.
    Only the scheme Grimoire's own exporter writes is read back, which is what
    lets an export survive a rebuild from sidecars (issue #376).
    """
    scheme_attr = f"{{{_OPF_NS['opf']}}}scheme"
    for el in root.findall("opf:metadata/dc:identifier", _OPF_NS):
        if (el.get(scheme_attr) or "").strip().lower() != "isbn":
            continue
        # Strip the separators people actually type; keep the ISBN-10 "X".
        normalised = re.sub(r"[-\s]", "", (el.text or "").strip()).upper()
        if _valid_isbn(normalised):
            return normalised
    return ""


def _parse_opf_product_code(root: ElementTree.Element) -> str:
    """Return the first ``dc:identifier`` whose scheme names a product code.

    Scoped the same way as the ISBN read and for the same reason: a bare
    identifier is Calibre's UUID, not a code. No format check - product codes
    have no shared shape across publishers ("PZO9001", "TSR 9247") - beyond
    fitting the column (issue #479).
    """
    scheme_attr = f"{{{_OPF_NS['opf']}}}scheme"
    for el in root.findall("opf:metadata/dc:identifier", _OPF_NS):
        if (el.get(scheme_attr) or "").strip().lower() not in PRODUCT_CODE_SCHEMES:
            continue
        code = " ".join((el.text or "").split())
        if code and len(code) <= 100:
            return code
    return ""


def parse_opf_metadata(opf_path: str) -> dict:
    """Parse a Calibre/OPF metadata file and return a dict of book fields.

    Returns a dict containing any of: title, authors, description, publisher,
    year, isbn, product_code, language, tags, cover_image_filename. Only keys
    with actual values are included. cover_image_filename is the bare filename (not a path) of the
    cover image referenced in the OPF <guide>, if present.
    """
    try:
        # OPF sidecars arrive with the library, so parse them with entity
        # declarations and external references refused.
        tree = SafeElementTree.parse(opf_path)
    except Exception as e:
        logger.warning(f"Could not parse OPF file '{opf_path}': {e}")
        return {}
    return opf_fields(tree.getroot())


def opf_fields(root: ElementTree.Element) -> dict:
    """The book fields of an already-parsed OPF package (see ``parse_opf_metadata``).

    Split out so the OPF inside an EPUB, which never exists as a file of its
    own, is read by the same rules as a sidecar.
    """
    meta: dict[str, Any] = {}

    def _find_text(tag: str) -> str:
        el = root.find(f"opf:metadata/dc:{tag}", _OPF_NS)
        return el.text.strip() if el is not None and el.text else ""

    title = _find_text("title")
    if title:
        meta["title"] = title

    # Calibre writes "Unknown" as the creator when no author is set — skip it.
    authors = [
        author
        for el in root.findall("opf:metadata/dc:creator", _OPF_NS)
        if el.text and (author := el.text.strip()) and author.lower() != "unknown"
    ]
    if authors:
        meta["authors"] = authors

    description = _find_text("description")
    if description:
        # Strip any embedded HTML tags from Calibre descriptions. Every tag ends
        # at a `>`, so only the text up to the last one is searched: a `<` after
        # it can start no tag, and searching there would rescan to the end once
        # per `<`.
        end = description.rfind(">") + 1
        description = re.sub(r"<[^>]+>", "", description[:end]) + description[end:]
        # Entities are decoded only once the tags are gone, so an escaped
        # "&lt;b&gt;" stays as text rather than being stripped as a tag.
        description = decode_entities(description).strip()
        if description:
            meta["description"] = description

    publisher = _find_text("publisher")
    if publisher:
        meta["publisher"] = publisher

    date_str = _find_text("date")
    if date_str:
        try:
            year = int(date_str[:4])
            if year > 1000:  # Calibre uses 0101-01-01 as a "no date" sentinel
                meta["year"] = year
        except (ValueError, IndexError):
            # Non-numeric / malformed date string → leave year unset. Expected.
            pass

    isbn = _parse_opf_isbn(root)
    if isbn:
        meta["isbn"] = isbn

    product_code = _parse_opf_product_code(root)
    if product_code:
        meta["product_code"] = product_code

    # ``dc:language`` is a BCP 47 tag ("en", "de-DE") or, from Calibre, an
    # ISO 639-2 code ("eng"). The column holds 20 characters, and a tag longer
    # than that is not a real one.
    language = " ".join(_find_text("language").split())
    if 0 < len(language) <= 20:
        meta["language"] = language

    subjects = [
        el.text.strip().lower()
        for el in root.findall("opf:metadata/dc:subject", _OPF_NS)
        if el.text and el.text.strip()
    ]
    if subjects:
        meta["tags"] = subjects

    cover_ref = root.find("opf:guide/opf:reference[@type='cover']", _OPF_NS)
    if cover_ref is not None:
        href = cover_ref.get("href", "")
        if href:
            meta["cover_image_filename"] = Path(href).name

    return meta


def _find_opf_meta(root: str, filename: str) -> dict:
    """Look up sidecar OPF metadata for a file: sibling <stem>.opf, then metadata.opf."""
    opf_path = os.path.join(root, Path(filename).stem + ".opf")
    if not os.path.isfile(opf_path):
        opf_path = os.path.join(root, "metadata.opf")
    return parse_opf_metadata(opf_path) if os.path.isfile(opf_path) else {}


def _apply_opf_to_book(book: Book, opf_meta: dict, mode: str) -> bool:
    """Re-apply OPF metadata to an already-indexed book.

    mode="missing": only fill a field whose current DB value is falsy
    (None/""/[]), treating any populated value as user-protected.
    mode="replace": overwrite a field whenever the OPF provides it.
    Fields absent from `opf_meta` are never touched.

    Returns True if any field was changed.
    """
    if not opf_meta or mode not in ("missing", "replace"):
        return False

    changed = False
    for field in _OPF_BOOK_FIELDS:
        if field not in opf_meta:
            continue
        new_value = opf_meta[field]
        if field == "language":
            # Compare in the stored form, or "de" would differ from "german"
            # and rewrite the book on every rescan. One naming no listed
            # language is no value at all.
            new_value = stored_language(new_value)
            if not new_value:
                continue
        if mode == "missing" and getattr(book, field, None):
            continue
        if getattr(book, field, None) != new_value:
            setattr(book, field, new_value)
            changed = True
    return changed


# ---------------------------------------------------------------------------
# Scope resolution
# ---------------------------------------------------------------------------

#: The top-level folders a scan walks, by the section name stats and scan
#: scopes use: every collection in the registry, plus the armory beside
#: ``books/``. The library watcher reads this too, so a change in a folder the
#: scan walks is never dropped as noise.
LIBRARY_SECTIONS: tuple[str, ...] = (*SECTIONS, ARMORY_SECTION)

#: The sections whose immediate subfolders are game systems.
SYSTEM_SECTIONS: tuple[str, ...] = ("books", ARMORY_SECTION)


def library_section(folder: str) -> Optional[str]:
    """The section a top-level library folder is, or None for one a scan skips.

    Matched the way the scan finds the folders: ignoring case (``Books`` is
    ``books``), with either armory spelling read as ``armory``.
    """
    name = folder.lower()
    if name in ARMORY_FOLDER_NAMES:
        return ARMORY_SECTION
    return name if name in LIBRARY_SECTIONS else None


def resolve_collection_dir(library: Path, section: str) -> Path:
    """Resolve a top-level collection folder (``books``/``maps``/etc.) case-insensitively.

    On case-sensitive filesystems the library root may hold ``Books``/``Audio``
    rather than the canonical lowercase names.  Return the first existing child of
    ``library`` whose name matches ``section`` ignoring case, falling back to
    ``library / section`` when none exists (so callers that create or probe the
    path still get a stable, canonical location).
    """
    try:
        for child in library.iterdir():
            if child.name.lower() == section and child.is_dir():
                return child
    except (FileNotFoundError, NotADirectoryError):
        pass
    return library / section


def resolve_armory_dir(library: Path) -> Path:
    """The armory folder (wargame books): ``armory`` or ``armoury``, any case.

    Falls back to ``library / "armory"`` when neither exists, as
    :func:`resolve_collection_dir` does.
    """
    try:
        for child in library.iterdir():
            if child.name.lower() in ARMORY_FOLDER_NAMES and child.is_dir():
                return child
    except (FileNotFoundError, NotADirectoryError):
        pass
    return library / ARMORY_SECTION


def resolve_scope(library_path: str, scope_path: str) -> tuple[str, Path]:
    """Resolve a user-supplied scope path against the library root.

    `scope_path` is a path relative to the library root and must begin with one
    of the known collection folders (``books``/``armory``/``maps``/``tokens``/
    ``audio``/``models``; ``armoury`` is read as ``armory``).  Returns a tuple of
    (section, absolute_dir).  Raises ValueError if the scope escapes the library
    root or names an unknown collection.
    """
    library = Path(library_path)
    cleaned = (scope_path or "").strip().replace("\\", "/").strip("/")
    if not cleaned:
        raise ValueError("scope path is empty")

    head, _, rest = cleaned.partition("/")
    section = library_section(head)
    if section is None:
        raise ValueError(
            "scope must start with books/, armory/, maps/, tokens/, audio/, or models/: "
            f"{scope_path!r}"
        )

    # Build the target without resolving symlinks so the walked paths match the
    # filepaths stored by an unscoped scan (which uses library_path verbatim).
    # Resolve the top-level collection folder case-insensitively so a scope that
    # names "books" still lands on a "Books" folder on a case-sensitive FS.
    collection_dir = (
        resolve_armory_dir(library)
        if section == ARMORY_SECTION
        else resolve_collection_dir(library, section)
    )
    target = collection_dir / rest if rest else collection_dir
    # Guard against path traversal. A link inside the library may lead out of
    # it (issue #978) - that is a folder the library's owner linked in - but a
    # ``..`` may not.
    if not library_links.contained(target, library):
        raise ValueError(f"scope path escapes the library root: {scope_path!r}")

    return section, target
