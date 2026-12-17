"""Unpacking a wiki import upload into records: sniffing a single file's format,
a zip (bounded as it inflates), or a browser folder pick, with folder
structure turned into page nesting.
"""

import io
import json
import lzma
import re
import zipfile
import zlib
from typing import Any, Optional

from fastapi import HTTPException

from ...services import untrusted_yaml
from ._wiki_legendkeeper import (
    _looks_like_lk_bundle,
    _looks_like_lk_page,
    parse_lk_bundle,
    parse_lk_pages,
)
from ._wiki_records import _record, parse_grimoire_bundle, parse_markdown_file


_MAX_IMPORT_BYTES = 25 * 1024 * 1024  # 25 MB — bounds a single in-memory read.
# A folder pick arrives as loose files, so the count needs its own ceiling:
# 25 MB of markdown is a lot of notes, but a vault can still hold more files
# than we want to open in one request.
_MAX_IMPORT_FILES = 2000


def _records_from_json_obj(obj) -> tuple:
    """Return (records, format_label) for a parsed JSON payload."""
    if isinstance(obj, dict) and "grimoire_wiki_version" in obj:
        return parse_grimoire_bundle(obj), "grimoire-json"
    if _looks_like_lk_bundle(obj):
        return parse_lk_bundle(obj), "legendkeeper"
    if isinstance(obj, list) and obj and all(_looks_like_lk_page(o) for o in obj):
        return parse_lk_pages(obj), "legendkeeper"
    if _looks_like_lk_page(obj):
        return parse_lk_pages([obj]), "legendkeeper"
    raise HTTPException(400, "Unrecognised JSON format")


def _folder_key(path: str) -> str:
    """The source_key of the page standing for the zip folder at `path`.

    The `folder:` prefix keeps it out of the title namespace `_remap_links`
    matches [[wikilinks]] against, so a folder can share a name with a page
    without hijacking links to it.
    """
    return f"folder:{path}"


def _md_folder(filename: str) -> str:
    """The zip-relative folder holding `filename`, without a trailing slash.

    Zip entries always use `/`, but an archive built on Windows by hand can carry
    `\\` separators, so both are normalised. A leading `./` and any `..` segment
    are dropped: folder names only ever become page titles here, never paths, but
    normalising keeps a crafted archive from producing pages titled `..`.
    """
    parts = [
        seg.strip()
        for seg in filename.replace("\\", "/").split("/")[:-1]
        if seg.strip() not in ("", ".", "..")
    ]
    return "/".join(parts)


def _is_folder_index(filename: str, folder: str) -> bool:
    """Whether `filename` is the page that stands for its own folder.

    Two conventions are honoured: Obsidian's folder note (`Places/Places.md`) and
    the web's `index.md` / `_index.md` (Hugo). Such a file becomes the folder page
    itself rather than a child of a near-duplicate.
    """
    if not folder:
        return False
    base = filename.replace("\\", "/").rsplit("/", 1)[-1]
    stem = re.sub(r"\.(md|markdown|txt)$", "", base, flags=re.IGNORECASE)
    return stem.lower() in ("index", "_index", folder.rsplit("/", 1)[-1].lower())


def _folder_records(folders: set, claimed: set) -> list:
    """Placeholder records for the folders that no file already stands for.

    Each is an empty page titled after its folder, parented to the record for its
    own parent folder, so `Places/Cities/Waterdeep.md` nests three deep. Every
    ancestor is included even when the archive has no file directly inside it
    (`Places/Cities/` with nothing in `Places/`), since a missing rung would
    otherwise flatten the branch. Folders in `claimed` already have a real page
    holding their key, so they're skipped - including when they turn up only as
    an ancestor of a deeper folder.
    """
    needed: set = set()
    for folder in folders:
        parts = folder.split("/")
        for i in range(1, len(parts) + 1):
            needed.add("/".join(parts[:i]))
    needed -= claimed
    return [
        _record(
            path.rsplit("/", 1)[-1],
            "",
            source_key=_folder_key(path),
            parent_key=_folder_key(path.rsplit("/", 1)[0]) if "/" in path else None,
        )
        for path in sorted(needed)
    ]


class _Foldered:
    """Collects markdown records that carry a path, deriving nesting from it.

    Shared by the two sources that know where a file sat: a zip's entry names
    and a browser folder upload's `webkitRelativePath`. Both hand paths to `add`
    in whatever order they arrive; `records` then prefixes the folder pages the
    set needs, so nesting comes out the same either way.
    """

    def __init__(self) -> None:
        self.md: list = []
        # Folders a markdown file lives in, and those a file already stands for.
        self.folders: set = set()
        self.claimed: dict = {}

    def add(self, path: str, text: str) -> dict:
        folder = _md_folder(path)
        # A folder note stands in for its own folder, so it hangs off the folder
        # above instead. First one wins if a folder has several.
        is_index = _is_folder_index(path, folder) and folder not in self.claimed
        own = folder.rsplit("/", 1)[0] if is_index and "/" in folder else folder
        if is_index and "/" not in folder:
            own = ""
        rec = parse_markdown_file(
            path,
            text,
            folder_key=_folder_key(own) if own else None,
            folder_title=folder.rsplit("/", 1)[-1] if is_index else None,
        )
        if is_index:
            self.claimed[folder] = rec
        if folder:
            self.folders.add(folder)
        self.md.append(rec)
        return rec

    def records(self) -> list:
        """The collected records, with a folder page ahead of each set needing one."""
        # A folder note answers to its folder's key, so that folder's other files
        # nest under it and no placeholder is synthesized for it.
        for folder, rec in self.claimed.items():
            rec["source_key"] = _folder_key(folder)
        return _folder_records(self.folders, set(self.claimed)) + self.md


# What opening an uploaded zip, or reading one of its members, can raise:
# RuntimeError for an encrypted member, NotImplementedError for a compression
# method zipfile lacks (Deflate64, ...), UnicodeDecodeError (a ValueError) for
# an entry name flagged UTF-8 that isn't, and the rest for a corrupt archive -
# a bad CRC, a broken compressed stream, a negative or impossible offset, or
# data that ends early.
_ZIP_READ_ERRORS = (
    zipfile.BadZipFile,
    RuntimeError,
    NotImplementedError,
    ValueError,
    OSError,
    EOFError,
    zlib.error,
    lzma.LZMAError,
)
ZIP_MEMBER_UNREADABLE = "A file in that archive is encrypted or damaged"
NOT_UNICODE = "That file holds text that is not valid Unicode"


def _records_from_zip(data: bytes) -> tuple:
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except _ZIP_READ_ERRORS as exc:
        raise HTTPException(400, "File is not a valid zip archive") from exc

    foldered = _Foldered()
    lk_objs: list = []
    bundle = None
    # Only the compressed upload is capped on the way in, and a small zip can
    # inflate to gigabytes. So the same limits a folder import has apply to what
    # comes out: a file count, and a running total of decompressed bytes,
    # checked against each entry's declared size before it is inflated and
    # enforced on the bytes actually read in case the declaration lies.
    entries = 0
    remaining = _MAX_IMPORT_BYTES
    with zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            fn = info.filename
            base = fn.replace("\\", "/").rsplit("/", 1)[-1].lower()
            if base.startswith(".") or base == "index.json":
                continue
            entries += 1
            if entries > _MAX_IMPORT_FILES:
                raise HTTPException(413, f"Too many files (limit {_MAX_IMPORT_FILES})")
            if info.file_size > remaining:
                raise HTTPException(413, "Archive is too large once unpacked")
            try:
                with zf.open(info) as fh:
                    raw = fh.read(remaining + 1)
            except _ZIP_READ_ERRORS as exc:
                raise HTTPException(400, ZIP_MEMBER_UNREADABLE) from exc
            if len(raw) > remaining:
                raise HTTPException(413, "Archive is too large once unpacked")
            remaining -= len(raw)
            if base.endswith((".md", ".markdown", ".txt")):
                foldered.add(fn, raw.decode("utf-8-sig", "replace"))
            elif base.endswith(".json"):
                try:
                    obj = _load_json(raw)
                except ValueError:
                    continue
                if isinstance(obj, dict) and "grimoire_wiki_version" in obj:
                    bundle = obj
                elif _looks_like_lk_bundle(obj):
                    return parse_lk_bundle(obj), "legendkeeper"
                elif _looks_like_lk_page(obj):
                    lk_objs.append(obj)

    if foldered.md:
        return foldered.records(), "markdown"
    if lk_objs:
        return parse_lk_pages(lk_objs), "legendkeeper"
    if bundle is not None:
        return parse_grimoire_bundle(bundle), "grimoire-json"
    raise HTTPException(400, "Zip contains no importable wiki files")


def _parse_upload(filename: Optional[str], data: bytes) -> tuple:
    name = (filename or "").lower()
    if name.endswith(".zip") or data[:2] == b"PK":
        return _records_from_zip(data)
    if name.endswith((".md", ".markdown", ".txt")):
        return [parse_markdown_file(filename or "", data.decode("utf-8-sig", "replace"))], "markdown"
    # Default (incl. .lk, which LegendKeeper exports as a JSON bundle): JSON.
    try:
        obj = _load_json(data)
    except ValueError:
        raise HTTPException(400, "File is not valid JSON, markdown, or a zip archive")
    return _records_from_json_obj(obj)


def _load_json(raw: bytes) -> Any:
    """Parse an uploaded JSON file, or raise ValueError if it can't be read.

    JSON nested too deeply is unreadable too: past the interpreter's recursion
    limit the parser raises RecursionError rather than a decode error, and
    anything nested deeper than ``untrusted_yaml.MAX_DEPTH`` would run the page
    converters, which recurse through the document, out of stack instead.
    """
    try:
        obj = json.loads(raw.decode("utf-8", "replace"))
    except RecursionError:
        raise ValueError("nested too deeply") from None
    if untrusted_yaml.too_deep(obj):
        raise ValueError("nested too deeply")
    return obj


def _parse_folder_upload(uploads: list) -> tuple:
    """Records for a picked folder: `[(path, bytes)]` → the same shape a zip gives.

    A browser folder pick hands us each file separately with its path in
    `webkitRelativePath`, so the archive step a zip would provide is missing but
    the paths are identical in meaning. Only markdown is taken: a folder is a
    vault, and a stray `.json` in one is far more likely to be a settings file
    (`.obsidian/app.json`) than a wiki bundle someone meant to merge in.

    The whole pick lands in one request so links and nesting resolve in a single
    pass, exactly as they do for a zip.
    """
    foldered = _Foldered()
    for path, raw in uploads:
        segments = (path or "").replace("\\", "/").split("/")
        base = segments[-1].lower()
        if not base.endswith((".md", ".markdown", ".txt")):
            continue
        # Any dot segment, not just a dotfile: a picked vault brings its whole
        # `.obsidian/` along, and its templates are markdown too.
        if any(seg.startswith(".") for seg in segments):
            continue
        foldered.add(path, raw.decode("utf-8-sig", "replace"))
    if not foldered.md:
        raise HTTPException(400, "Folder contains no markdown files to import")
    return foldered.records(), "markdown"
