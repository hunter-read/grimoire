"""Maps, tokens and audio kept in book folders, read into their galleries (issue #1008).

Adventures and supplements ship their maps, tokens and soundtrack beside the
book, so plenty of libraries keep ``books/<System>/Maps/`` rather than a
top-level ``maps/``. With the ``book_folder_media_in_galleries`` setting on,
those folders feed the Maps, Tokens and Audio galleries as well. Nothing moves:
the files keep their place (and their book rows) on the shelf, and the gallery
rows point at the same paths.

Which folders: any folder below a system's root (a category folder or deeper)
whose name says maps, tokens or audio (``categories.book_folder_media_kind``),
or that carries a ``.maps-container`` / ``.tokens-container`` /
``.audio-container`` marker. The innermost declaration wins, and a folder with
none takes its parent's, so ``Maps/Dungeons/`` is maps and ``Maps/Ambience/``
is audio.

The books walk notes each such folder as it passes (it already knows the system
and the category the shelf files it under), and :func:`scan_book_media` reads
them once the books are done. Each row remembers that system and category
(``source_system_id``/``source_category``), which is what carries the shelf's
access restrictions over to the gallery - see ``services/media/book_folders``.

:func:`drop_unclaimed_book_media` runs after the missing-file sweep: a gallery
row under a walked book folder that no folder claimed this time - the setting
was turned off, the folder renamed to something else, its marker removed - is
deleted, file and shelf untouched. One whose file is gone is left to the sweep,
which flags it missing (or pairs it with its moved copy) like any other.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Optional

from sqlalchemy.exc import SQLAlchemyError

from ..models import Audio, GameSystem, GenericMap, Token
from ..sql_paths import path_under
from ._context import _ScanContext
from ._db import _db_call
from .categories import book_folder_media_kind
from .constants import (
    BOOK_FOLDER_MEDIA_MARKERS,
    MAP_IMAGE_EXTS,
    MEDIA_THUMB_SIZES,
    TOKEN_EXTS,
)

logger = logging.getLogger("grimoire.indexer")

# The galleries a book folder can feed, with the row model each registers.
MODELS: dict[str, Any] = {"maps": GenericMap, "tokens": Token, "audio": Audio}


@dataclass(frozen=True)
class BookMediaDir:
    """One book folder to read into a gallery, as the books walk found it."""

    root: str
    files: tuple[str, ...]
    kind: str
    system_id: str
    category: str


def _declared_kind(folder: str, names: Optional[Iterable[str]] = None) -> Optional[str]:
    """What ``folder`` itself declares: a marker file first, then its name.

    ``names`` is the folder's file list when the walk already has it, so a
    walked folder costs no stat; an ancestor the walk never listed (a scoped
    rescan starting below it) is probed on disk.
    """
    present = set(names) if names is not None else None
    for marker, kind in BOOK_FOLDER_MEDIA_MARKERS.items():
        if present is not None:
            if marker in present:
                return kind
        elif os.path.exists(os.path.join(folder, marker)):
            return kind
    return book_folder_media_kind(os.path.basename(folder))


def _system_root(ctx: _ScanContext, root: str, system_depth: int) -> Optional[str]:
    """The folder ``system_depth`` segments below the library: the system's own root.

    None when ``root`` is not below it - the system folder itself, or a
    container's loose files - since only category folders and deeper can feed
    a gallery.
    """
    rel = os.path.relpath(root, ctx.library_path)
    parts = Path(rel).parts
    if len(parts) <= system_depth:
        return None
    return os.path.join(ctx.library_path, *parts[:system_depth])


def media_kind(
    ctx: _ScanContext, root: str, system_depth: int, files: Optional[Iterable[str]] = None
) -> Optional[str]:
    """The gallery ``root`` feeds, or None: its own declaration, else its parent's.

    Remembered per folder for the length of the scan, so a deep tree resolves
    each folder once (the walk is top-down, so a parent is always known first).
    """
    cache = ctx.book_media_kinds
    if root in cache:
        return cache[root]
    system_root = _system_root(ctx, root, system_depth)
    kind: Optional[str] = None
    if system_root is not None:
        kind = _declared_kind(root, files)
        parent = os.path.dirname(root)
        if kind is None and os.path.normpath(parent) != os.path.normpath(system_root):
            kind = media_kind(ctx, parent, system_depth)
    cache[root] = kind
    return kind


def note_book_media_dir(
    ctx: _ScanContext,
    system: GameSystem,
    root: str,
    files: list[str],
    system_depth: int,
    category_of: Any,
) -> None:
    """Called by the books walk for every folder it visits: remember a gallery one.

    ``category_of(relative_path)`` is the walk's own category reading, so the
    gallery row is filed under exactly the category the shelf uses.
    """
    kind = media_kind(ctx, root, system_depth, files)
    if kind is None:
        return
    rel = os.path.relpath(os.path.join(root, "_"), ctx.library_path)
    ctx.book_media_dirs.append(
        BookMediaDir(
            root=root,
            files=tuple(files),
            kind=kind,
            system_id=system.id,
            category=category_of(rel),
        )
    )


def scan_book_media(ctx: _ScanContext) -> bool:
    """Read every folder the books walk noted into its gallery. True when stopped."""
    from .media import _scan_audio_dir, _scan_media_dir

    for found in ctx.book_media_dirs:
        source = (found.system_id, found.category)
        files = list(found.files)
        if found.kind == "audio":
            stopped = _scan_audio_dir(ctx, found.root, files, source)
        else:
            exts = MAP_IMAGE_EXTS if found.kind == "maps" else TOKEN_EXTS
            stopped = _scan_media_dir(
                ctx,
                found.root,
                files,
                found.kind,
                exts,
                MODELS[found.kind],
                MEDIA_THUMB_SIZES[found.kind],
                source=source,
            )
        if stopped:
            return True
    return False


def _present(ctx: _ScanContext, filepath: str) -> bool:
    return os.path.exists(filepath) and not ctx.ignore.is_ignored(filepath, is_dir=False)


def _walked(ctx: _ScanContext, filepath: str) -> bool:
    """Whether a walk of a tree holding ``filepath`` ran to the end this scan.

    A system whose walk failed partway (an unreadable folder, a database
    error) claimed nothing, but its folders still feed the gallery: its rows
    wait for a scan that gets through it, rather than being deleted with their
    tags and favourites and re-created under new ids.
    """
    walked = ctx.book_media_walked
    if not walked:
        return False
    folder = os.path.dirname(os.path.normpath(filepath))
    library = os.path.normpath(ctx.library_path)
    while True:
        if folder in walked:
            return True
        parent = os.path.dirname(folder)
        if parent == folder or folder == library:
            return False
        folder = parent


def drop_unclaimed_book_media(ctx: _ScanContext, roots: Iterable[Path]) -> int:
    """Delete gallery rows under ``roots`` that no book folder claimed this scan.

    ``roots`` are the book trees this scan walked (the scope, when scoped), and
    of the rows under them only those inside a system walked to the end are
    judged, so a row is only judged by a walk that could have claimed it.
    Returns how many rows went.
    """
    from ..services.library_fs.references import purge_many_references

    session = ctx.session
    removed = 0
    for section, model in MODELS.items():
        claimed = ctx.seen_paths.get(section, set())
        doomed: list[str] = []
        for root in roots:
            rows = session.query(model.id, model.filepath).filter(
                path_under(model.filepath, f"{root}{os.sep}")
            )
            for row in rows:
                if row.filepath in claimed or not _walked(ctx, row.filepath):
                    continue
                # With the setting on, a row whose file is gone stays for the
                # missing-file sweep: it is a move or a deletion, not a folder
                # that stopped being a gallery one.
                if ctx.book_media and not _present(ctx, row.filepath):
                    continue
                doomed.append(row.id)
        if not doomed:
            continue
        try:
            purge_many_references(session, model, doomed)
            for i in range(0, len(doomed), 500):
                chunk = doomed[i : i + 500]

                def delete(chunk: list[str] = chunk, model: Any = model) -> int:
                    return int(
                        session.query(model)
                        .filter(model.id.in_(chunk))
                        .delete(synchronize_session=False)
                    )

                _db_call(delete, f"drop {section} no longer read from book folders", session)
            _db_call(session.commit, f"commit dropped {section}", session)
            removed += len(doomed)
            logger.info(
                "Removed %d %s from the gallery: their book folder no longer feeds it",
                len(doomed),
                section,
            )
        except SQLAlchemyError as e:
            logger.error(f"DB error dropping {section} read from book folders: {e}")
            session.rollback()
    return removed
