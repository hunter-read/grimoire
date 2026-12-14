"""Registering maps, tokens, and audio.

Maps and tokens differ only in their extension set, model, and thumbnail size,
so both run through ``_scan_media``; audio gets its own walk because it carries
embedded tags and folder artwork rather than a rendered thumbnail. All three are
flat walks — unlike books there is no container or category structure above the
file, so the folder path becomes the collection name and nothing more.

Patch-safety: ``generate_thumbnail`` is stubbed by tests via
``patch("backend.indexer.…")`` and so is called through the package namespace
(``indexer.NAME``).
"""
import logging
import os
import re
from pathlib import Path
from typing import AbstractSet, Any, Callable, Optional

from sqlalchemy.exc import IntegrityError

from backend import indexer  # package namespace, for patch-sensitive calls
from ._context import (
    _ScanContext,
    _prune_dirs,
    _readable_name,
    _title_from_filename,
    list_thumbnail_hashes,
    path_hash,
)
from ._db import DatabaseBusyError, _db_call, lookup_by_path
from .added_dates import added_at_for_insert
from .constants import (
    AUDIO_EXTS,
    IMAGE_EXTS,
    MAP_VIDEO_EXTS,
    MEDIA_ARCHIVE_EXTS,
    PDF_EXTS,
    VTT_DATA_EXTS,
)
from .hashing import apply_signature, file_signature, hash_file, hash_file_signature
from .media_refresh import audio_signature_matches, refresh_media_file, reread_audio
from .metadata import _find_folder_artwork, _read_audio_metadata
from .models3d import THUMBNAILABLE_EXTS as MODEL_THUMBNAIL_EXTS
from .thumbnails import archive_ext
from .. import library_links
from ..library_ignore import IgnoreMatcher
from ..models import Audio

logger = logging.getLogger("grimoire.indexer")

# ``(system id, category)`` of the book shelf a gallery folder was read from.
Source = tuple[str, str]


def _thumbnail_on_disk(ctx: _ScanContext, section: str, title: str, filepath: str) -> bool:
    """Whether any cached thumbnail exists for ``filepath``.

    Matched on the path hash rather than the composed name, the same way the
    serving routes do: the name also embeds the filename stem as it was at index
    time, so a renamed file's thumbnail is on disk under a name this scan would
    not compose. Checking only the composed name would therefore re-render a
    file that is sitting right there.

    Answered from the scan's one listing of the section (see
    ``_ScanContext.thumbnail_hashes``). Anything else carrying a ``thumb_dir``
    lists the directory afresh.
    """
    cached = getattr(ctx, "thumbnail_hashes", None)
    hashes = (
        cached(section)
        if cached is not None
        else list_thumbnail_hashes(os.path.join(ctx.thumb_dir, section))
    )
    return path_hash(filepath) in hashes


def _needs_thumbnail_backfill(existing: Any, ext: str, arc_ext: str) -> bool:
    """True when a registered media row could have a thumbnail but does not.

    Every format the thumbnailer can read answers yes, not just the two that
    were once undecodable. Ordinary images are the common recoverable case: a
    rename leaves the cached file under the old filename stem, and when the move
    path cannot re-home it the flag is cleared — so without this the row stays
    blank through every future rescan. Renaming a folder of token-editor frames
    hit exactly that. Universal VTT maps (battlemap as base64 in the JSON) and
    animated maps (a frame from the bundled decode-only ffmpeg) keep the
    behaviour they were given. Archives stay excluded — they are opaque by
    design, not by a missing decoder.

    Guarded on the flag rather than on file state, so a genuinely un-thumbnailed
    file is retried at most once per scan and a successful row is never redone.
    A format with no decoder at all simply fails again and costs one attempt.
    """
    if arc_ext or getattr(existing, "has_thumbnail", False):
        return False
    return ext in IMAGE_EXTS or ext in PDF_EXTS or ext in VTT_DATA_EXTS or ext in MAP_VIDEO_EXTS


def _needs_model_thumbnail_requeue(existing: Any, ext: str) -> bool:
    """True when a registered model has no preview and nothing pending to make one.

    Separate from ``_needs_thumbnail_backfill`` because the remedy differs: a map
    is rasterised inline, while a mesh belongs on the deferred queue. Re-flagging
    is all that is needed — the queue does the work once the walk is done.

    This is what lets an existing library recover. Models registered while the
    renderer refused them (a triangle count over the old cap, or a scan whose
    queue never ran) sit at has_thumbnail=0 *and* thumbnail_pending=0, which no
    code path revisits, so they would stay preview-less through every future
    rescan.
    """
    if ext not in MODEL_THUMBNAIL_EXTS:
        return False
    if getattr(existing, "has_thumbnail", False):
        return False
    return not getattr(existing, "thumbnail_pending", False)


def _candidates(
    root: str, files: list[str], exts: AbstractSet[str], ignore: IgnoreMatcher
) -> list[tuple[str, str, str, str]]:
    """The files in one walked directory that belong to the collection.

    ``(filename, filepath, ext, arc_ext)`` for each, in name order: not hidden,
    a readable name, a collection extension or a media archive, and not
    excluded by ``.grimoireignore``.
    """
    kept = []
    for filename in sorted(files):
        if filename.startswith(".") or not _readable_name(root, filename):
            continue
        filepath = os.path.join(root, filename)
        ext = Path(filename).suffix.lower()
        # archive_ext handles two-part suffixes (.tar.gz) that Path.suffix
        # cannot, so match on it rather than on `ext`.
        arc_ext = archive_ext(filename)
        if ext not in exts and arc_ext not in MEDIA_ARCHIVE_EXTS:
            continue
        if ignore.is_ignored(filepath, is_dir=False):
            logger.debug("Ignored by .grimoireignore: %s", filepath)
            continue
        kept.append((filename, filepath, ext, arc_ext))
    return kept


def _replaced_on_disk(row: Any, filepath: str) -> bool:
    """Whether a registered file's size or mtime moved since it was read.

    The file was overwritten outside Grimoire, so its hash, size and thumbnail
    all describe the old bytes. Asked of the looked-up columns, at the cost of
    one ``stat``. A row with no stored mtime predates the column: hashing and
    re-rendering every such file on one rescan would cost far more than the
    rare replaced file it could find, so ``_backfill_signature`` only records
    its stat, and a later change is caught from then on.
    """
    if row.file_mtime is None:
        return False
    signature = file_signature(filepath)
    return signature is not None and not audio_signature_matches(row, signature)


def _backfill_signature(ctx: _ScanContext, model: Any, row: Any, filepath: str) -> None:
    """Record the stat of a row stored before ``file_mtime`` was, without loading it.

    One UPDATE of two columns, as ``_sync_source`` does, so the next rescan can
    tell when the file changes.
    """
    if row.file_mtime is not None:
        return
    signature = file_signature(filepath)
    if signature is None:
        return
    try:
        _db_call(
            lambda: ctx.session.query(model)
            .filter(model.id == row.id)
            .update(
                {model.file_mtime: signature[0], model.file_size: signature[1]},
                synchronize_session=False,
            ),
            f"record the stat of '{filepath}'",
            ctx.session,
        )
        _db_call(ctx.session.commit, f"commit the stat of '{filepath}'", ctx.session)
    except DatabaseBusyError as e:
        logger.error(f"DB error: {e} - rolling back '{filepath}'")
        ctx.session.rollback()


def _existing_needs_work(
    ctx: _ScanContext, section: str, title: str, filepath: str, row: Any, ext: str, arc_ext: str
) -> bool:
    """Whether a registered media row needs anything from this scan.

    The same questions the existing-row branch of ``_scan_media`` asks, put to
    the looked-up columns, so the usual answer - nothing - costs no load.
    """
    if _replaced_on_disk(row, filepath):
        return True
    if _needs_model_thumbnail_requeue(row, ext):
        return True
    if getattr(row, "has_thumbnail", False) and not arc_ext:
        return not _thumbnail_on_disk(ctx, section, title, filepath)
    return _needs_thumbnail_backfill(row, ext, arc_ext)


def _scan_media(
    ctx: _ScanContext,
    walk_dir: Path,
    section: str,
    exts: AbstractSet[str],
    model: Any,
    thumb_size: tuple,
    enrich: Optional[Callable[[Any, str], None]] = None,
) -> None:
    """Shared walk for maps and tokens (image files → thumbnailed records).

    Archives (zip/rar/7z/tar) are registered too (issue #250) — map packs and art
    collections are often distributed zipped alongside supplementary files. They
    are opaque: no thumbnail is generated, since there is no image to render.

    ``enrich`` is called with a freshly built record and its path before the
    insert, for collections carrying columns the shared walk knows nothing about
    (a 3D model's triangle count and presupported flag). It is deliberately a
    hook rather than a fourth branch here: audio has its own walk only because
    its metadata read is heavyweight, and reading an STL header is not.

    Returns early if a stop is requested mid-walk.
    """
    for root, dirs, files in library_links.walk(walk_dir):
        dirs[:] = _prune_dirs(root, dirs, ctx.ignore)
        if "tags.json" in files:
            ctx.tags_json_dirs.setdefault(section, []).append(root)
        if _scan_media_dir(ctx, root, files, section, exts, model, thumb_size, enrich):
            return


def _sync_source(ctx: _ScanContext, model: Any, row: Any, source: Optional[Source]) -> None:
    """Bring a registered row's book-shelf source in line with this scan's.

    A shelf renamed to another system, or a folder re-read under another
    category, moves the file's access with it, so this is rewritten in place
    whenever it differs - one UPDATE, the row is not loaded.
    """
    # A row from the gallery's own folder has no source; one that moved there
    # from a book folder sheds the one it had.
    if not hasattr(model, "source_system_id"):
        return
    wanted = source or (None, None)
    if (row.source_system_id, row.source_category) == wanted:
        return
    try:
        _db_call(
            lambda: ctx.session.query(model)
            .filter(model.id == row.id)
            .update(
                {model.source_system_id: wanted[0], model.source_category: wanted[1]},
                synchronize_session=False,
            ),
            f"update source of '{row.filepath}'",
            ctx.session,
        )
        _db_call(ctx.session.commit, f"commit source of '{row.filepath}'", ctx.session)
    except DatabaseBusyError as e:
        logger.error(f"DB error: {e} - rolling back '{row.filepath}'")
        ctx.session.rollback()


def _scan_media_dir(
    ctx: _ScanContext,
    root: str,
    files: list[str],
    section: str,
    exts: AbstractSet[str],
    model: Any,
    thumb_size: tuple,
    enrich: Optional[Callable[[Any, str], None]] = None,
    source: Optional[Source] = None,
) -> bool:
    """Register the collection's files directly in ``root``. True when a stop was requested.

    ``source`` is ``(system id, category)`` for a folder read from a book shelf
    (issue #1008, see ``book_media``): stored on every row it registers, and
    kept current on the ones already there. None for the collection's own tree.
    """
    session = ctx.session
    ignore = ctx.ignore
    stats = ctx.stats
    singular = section[:-1]
    columns = [model.id, model.filepath, model.has_thumbnail, model.file_mtime, model.file_size]
    if hasattr(model, "thumbnail_pending"):
        columns.append(model.thumbnail_pending)
    # Read for the own tree too: a row that moved there from a book folder
    # sheds its shelf (``_sync_source``). 3D models are never read from one.
    if hasattr(model, "source_system_id"):
        columns += [model.source_system_id, model.source_category]
    # Checked once: the per-file debug lines are otherwise formatted for every
    # file of every rescan, with nobody reading them.
    debug = logger.isEnabledFor(logging.DEBUG)
    candidates = _candidates(root, files, exts, ignore)
    if not candidates:
        return False

    # The directory's registered rows in one query, as the few columns the
    # skip decision reads. A whole row is loaded only for the rare file
    # that needs a write, so a rescan of an unchanged folder hydrates none.
    known: Optional[dict[str, Any]]
    try:
        known = lookup_by_path(
            _db_call, session, columns, [c[1] for c in candidates], f"query {singular}"
        )
    except DatabaseBusyError:
        logger.error(
            "The database stayed locked looking up %d %s in '%s' - skipping them",
            len(candidates),
            section,
            root,
        )
        known = None

    for filename, filepath, ext, arc_ext in candidates:
        ctx.scanned[section] += 1
        ctx.saw(section, filepath)
        ctx.emit_progress()
        if ctx.stop_requested():
            logger.debug("scan_library: stop requested during %s scan.", section)
            return True
        if known is None:
            stats["errors"] += 1
            continue

        relative_path = os.path.relpath(filepath, ctx.library_path)
        if debug:
            logger.debug(
                "Scanning %s (%d/%d): %s",
                singular,
                ctx.scanned[section],
                ctx.totals[section],
                filepath,
            )
        title = _title_from_filename(filename)

        row = known.get(filepath)
        existing = None
        if row is not None:
            _sync_source(ctx, model, row, source)
            _backfill_signature(ctx, model, row, filepath)
            if not _existing_needs_work(ctx, section, title, filepath, row, ext, arc_ext):
                if debug:
                    logger.debug("Already registered, skipping: %s", filename)
                continue
            try:
                existing = _db_call(
                    lambda: session.get(model, row.id), f"query {singular} '{filepath}'",
                    session,
                )
            except DatabaseBusyError as e:
                logger.error(f"DB error: {e} - skipping '{filename}'")
                stats["errors"] += 1
                continue
            if existing is None:
                # Deleted since the directory was looked up.
                continue

        if existing and _replaced_on_disk(existing, filepath):
            _refresh_replaced(ctx, section, existing, filepath)
            continue

        if existing:
            # Backfill a thumbnail for a record registered before its format
            # was thumbnailable. A Universal VTT map scanned by an older
            # build sits at has_thumbnail=0 even though the battlemap is
            # embedded in the file, and the walk would otherwise skip it
            # forever — existing rows never re-enter the insert path below.
            # Mirrors the same backfill for books (see books.py).
            # A mesh with no preview goes back on the deferred queue rather
            # than being rasterised here: it is the expensive case, and the
            # queue already exists to keep it out of the walk.
            if _needs_model_thumbnail_requeue(existing, ext):
                existing.thumbnail_pending = True
                try:
                    _db_call(session.commit, f"commit {singular} requeue '{filepath}'", session)
                    logger.debug(f"Requeued model preview: {filepath}")
                except DatabaseBusyError as e:
                    logger.error(f"DB error: {e} - rolling back '{filename}'")
                    session.rollback()
                continue
            # A row can also claim a thumbnail whose file is no longer
            # there — a rename that stranded it under the old stem, or a
            # cache wiped from disk. The flag is what gates the backfill
            # below, so clearing it here is what lets the same scan render
            # the file again rather than skipping the row forever.
            if getattr(existing, "has_thumbnail", False) and not arc_ext:
                if not _thumbnail_on_disk(ctx, section, title, filepath):
                    logger.debug(f"Thumbnail missing on disk, re-rendering: {filepath}")
                    existing.has_thumbnail = False
            if _needs_thumbnail_backfill(existing, ext, arc_ext):
                thumb_path = ctx.thumb_path(section, title, filepath)
                logger.debug(f"Backfilling thumbnail: {filepath}")
                if indexer.generate_thumbnail(
                    filepath, thumb_path, size=thumb_size, should_stop=ctx.should_stop
                ):
                    existing.has_thumbnail = True
                    ctx.note_thumbnail(section, filepath)
                    try:
                        _db_call(
                            session.commit,
                            f"commit {singular} thumbnail '{filepath}'",
                            session,
                        )
                        stats[f"updated_{section}"] += 1
                    except DatabaseBusyError as e:
                        logger.error(f"DB error: {e} - rolling back '{filename}'")
                        session.rollback()
                continue
            logger.debug(f"Already registered, skipping: {filename}")
            continue

        signature = file_signature(filepath)
        if signature is None:
            logger.warning(f"Cannot stat file, skipping: {filepath}")
            continue
        file_mtime, file_size = signature

        record = model(
            filename=filename,
            filepath=filepath,
            relative_path=relative_path,
            file_size=file_size,
            file_mtime=file_mtime,
            # Hashed once on insert so a later move of this file is
            # recognised rather than read as a delete plus an add.
            content_hash=hash_file(filepath, should_stop=ctx.should_stop),
            added_at=added_at_for_insert(ctx.date_inserts),
        )
        if source is not None:
            record.source_system_id, record.source_category = source

        if enrich is not None:
            enrich(record, filepath)

        # Archives are the only opaque case left: there is no single image
        # in a map pack to call the cover. Universal VTT files carry the
        # battlemap as base64 inside the JSON, and animated maps decode to a
        # frame, so both thumbnail like any other image.
        if not arc_ext and not getattr(record, "thumbnail_pending", False):
            thumb_path = ctx.thumb_path(section, title, filepath)
            logger.debug(f"Generating thumbnail: {filepath}")
            if indexer.generate_thumbnail(
                filepath, thumb_path, size=thumb_size, should_stop=ctx.should_stop
            ):
                record.has_thumbnail = True
                ctx.note_thumbnail(section, filepath)
            elif ext in MODEL_THUMBNAIL_EXTS:
                # A mesh judged small enough to rasterise inline still runs
                # against the scan's 30s budget, and that budget is sized for
                # this machine, not the slowest NAS Grimoire runs on. When it
                # is missed there is nothing else to try — an unflagged model
                # with no thumbnail is revisited by no code path — so hand it
                # to the deferred queue, which has minutes rather than
                # seconds. A mesh that is genuinely unreadable fails there
                # too, once, and has its flag cleared for good.
                logger.debug(f"Inline mesh render failed, deferring: {filepath}")
                record.thumbnail_pending = True

        session.add(record)
        logger.debug(f"DB: committing new {singular} '{filename}'")
        try:
            _db_call(session.commit, f"commit {singular} '{filepath}'", session)
            ctx.inserted_ids.add(record.id)
            stats[f"new_{section}"] += 1
            logger.info(f"Added {singular}: {title}")
        except DatabaseBusyError as e:
            logger.error(f"DB error: {e} - rolling back '{filename}'")
            session.rollback()
            stats["errors"] += 1
        except IntegrityError:
            session.rollback()
            logger.debug(f"{singular.capitalize()} already exists, skipping: {filepath}")
    return False


def _refresh_replaced(ctx: _ScanContext, section: str, record: Any, filepath: str) -> None:
    """Re-read a map, token or model whose size or mtime moved on disk.

    Hashed first, as books are: a file only touched - copied without its
    times, a restored backup - gets its new mtime and nothing else. One whose
    bytes changed gets the refresh an in-app replace runs: the new hash (which
    the image routes' ETags are built from), size and mtime, a new thumbnail, a
    model's triangle count, and for a map its cached page renders dropped. A
    hash that is cut short or fails leaves the row as it was, so the next scan
    finds the file changed and tries again.
    """
    stopped = False

    def should_stop() -> bool:
        # Remembered rather than asked again after: the scan's own check is
        # throttled, and a hash cut short must never be committed beside the
        # new mtime, or no later scan would see the file as changed.
        nonlocal stopped
        stopped = stopped or ctx.stop_requested()
        return stopped

    hashed = hash_file_signature(filepath, should_stop=should_stop)
    if hashed is None:
        ctx.session.rollback()
        if not stopped:
            logger.warning("Could not read a changed file, leaving it for the next scan: %s", filepath)
            ctx.stats["errors"] += 1
        return
    changed = record.content_hash is None or hashed[0] != record.content_hash
    if changed:
        refresh_media_file(section, record, str(ctx.thumb_dir), should_stop, hashed)
        if stopped:
            ctx.session.rollback()
            return
        if record.has_thumbnail:
            ctx.note_thumbnail(section, filepath)
    else:
        apply_signature(record, hashed[1], hashed[2], hashed[0])
    try:
        _db_call(ctx.session.commit, f"commit replaced '{filepath}'", ctx.session)
        if changed:
            ctx.stats[f"updated_{section}"] = ctx.stats.get(f"updated_{section}", 0) + 1
            logger.info("Contents changed on disk, re-read: %s", filepath)
    except DatabaseBusyError as e:
        logger.error(f"DB error: {e} - rolling back '{filepath}'")
        ctx.session.rollback()
        ctx.stats["errors"] += 1


# Why a registered track is loaded again on a rescan (see ``_audio_work``).
_BACKFILL, _CHANGED = "backfill", "changed"


def _audio_work(ctx: _ScanContext, row: Any, filepath: str, is_archive: bool) -> Optional[str]:
    """What a rescan has to do for a registered track, or None to skip it.

    Asked of the looked-up columns, so a track nothing happened to is never
    loaded. In order: a row from before track numbers were stored is
    backfilled once (issue #494); a file whose size or mtime moved is read
    again (issue #966); and a "missing" or "replace" metadata rescan re-reads
    every track's tags, which is how a file changed before this was noticed
    gets its listing corrected.
    """
    if row.track_number is None:
        return _BACKFILL
    signature = file_signature(filepath)
    if signature is not None and not audio_signature_matches(row, signature):
        return _CHANGED
    if ctx.metadata_mode in ("missing", "replace") and not is_archive:
        return str(ctx.metadata_mode)
    return None


def _update_existing_audio(
    ctx: _ScanContext, track: Audio, filepath: str, is_archive: bool, work: str
) -> None:
    """Bring a registered track up to date with its file, and commit it.

    A changed file gets its new size, mtime and - when the row has one to keep
    current for move detection - content hash, then its tags read again over
    the stored ones: they come from the file and nothing else. A backfill or a
    "missing" rescan only fills what is blank. Archives carry no tags and get
    track and disc 0 without being opened, as does a file whose tags cannot be
    read, so a backfill is not tried again on every scan.
    """
    if work == _CHANGED:
        signature = file_signature(filepath)
        if signature is not None:
            new_hash = (
                hash_file(filepath, should_stop=ctx.should_stop)
                if track.content_hash is not None
                else None
            )
            apply_signature(track, signature[0], signature[1], new_hash)
            logger.info(f"Contents changed on disk, re-reading tags: {filepath}")
    if not is_archive:
        reread_audio(track, overwrite=work in (_CHANGED, "replace"))
    if track.track_number is None:
        track.track_number, track.disc_number = 0, 0
    try:
        _db_call(ctx.session.commit, f"commit audio '{filepath}'", ctx.session)
        if work != _BACKFILL:
            ctx.stats["updated_audio"] = ctx.stats.get("updated_audio", 0) + 1
    except DatabaseBusyError as e:
        logger.error(f"DB error: {e} - rolling back '{filepath}'")
        ctx.session.rollback()
        ctx.stats["errors"] += 1


def _scan_audio(ctx: _ScanContext, walk_dir: Path) -> None:
    """Walk the audio tree, registering tracks with their metadata and artwork flag."""
    for root, dirs, files in library_links.walk(walk_dir):
        dirs[:] = _prune_dirs(root, dirs, ctx.ignore)
        if "tags.json" in files:
            ctx.tags_json_dirs.setdefault("audio", []).append(root)
        if _scan_audio_dir(ctx, root, files):
            return


def _scan_audio_dir(
    ctx: _ScanContext, root: str, files: list[str], source: Optional[Source] = None
) -> bool:
    """Register the tracks directly in ``root``. True when a stop was requested.

    ``source`` as for ``_scan_media_dir``.
    """
    session = ctx.session
    ignore = ctx.ignore
    stats = ctx.stats
    debug = logger.isEnabledFor(logging.DEBUG)
    columns: list[Any] = [
        Audio.id,
        Audio.filepath,
        Audio.track_number,
        Audio.file_mtime,
        Audio.file_size,
    ]
    columns += [Audio.source_system_id, Audio.source_category]
    candidates = _candidates(root, files, AUDIO_EXTS, ignore)
    if not candidates:
        return False

    # One query for the directory - see the same step in _scan_media_dir.
    known: Optional[dict[str, Any]]
    try:
        known = lookup_by_path(
            _db_call, session, columns, [c[1] for c in candidates], "query audio"
        )
    except DatabaseBusyError:
        logger.error(
            "The database stayed locked looking up %d audio file(s) in '%s' - skipping them",
            len(candidates),
            root,
        )
        known = None

    for filename, filepath, _ext, arc_ext in candidates:
        ctx.scanned["audio"] += 1
        ctx.saw("audio", filepath)
        ctx.emit_progress()
        if ctx.stop_requested():
            logger.debug("scan_library: stop requested during audio scan.")
            return True
        if known is None:
            stats["errors"] += 1
            continue

        relative_path = os.path.relpath(filepath, ctx.library_path)
        if debug:
            logger.debug(
                "Scanning audio (%d/%d): %s",
                ctx.scanned["audio"],
                ctx.totals["audio"],
                filepath,
            )
        row = known.get(filepath)
        if row is not None:
            _sync_source(ctx, Audio, row, source)
            work = _audio_work(ctx, row, filepath, bool(arc_ext))
            if work is None:
                if debug:
                    logger.debug("Already registered, skipping: %s", filename)
                continue
            try:
                existing = _db_call(
                    lambda: session.get(Audio, row.id), f"query audio '{filepath}'",
                    session,
                )
            except DatabaseBusyError as e:
                logger.error(f"DB error: {e} - skipping '{filename}'")
                stats["errors"] += 1
                continue
            if existing is not None:
                _update_existing_audio(ctx, existing, filepath, bool(arc_ext), work)
            continue

        signature = file_signature(filepath)
        if signature is None:
            logger.warning(f"Cannot stat file, skipping: {filepath}")
            continue
        file_mtime, file_size = signature

        # Archives carry no tags/duration and no embedded art (issue #250):
        # register them as opaque, downloadable items with empty metadata.
        if arc_ext:
            meta = {
                "duration": 0.0,
                "title": "",
                "artist": "",
                "album": "",
                "track_number": 0,
                "disc_number": 0,
                "embedded_art": None,
            }
            has_artwork = False
        else:
            meta = _read_audio_metadata(filepath)
            has_artwork = bool(meta["embedded_art"]) or _find_folder_artwork(root) is not None

        track = Audio(
            filename=filename,
            filepath=filepath,
            relative_path=relative_path,
            file_size=file_size,
            file_mtime=file_mtime,
            # Hashed once on insert — see the note in _scan_media.
            content_hash=hash_file(filepath, should_stop=ctx.should_stop),
            duration=meta["duration"],
            title=meta["title"],
            artist=meta["artist"],
            album=meta["album"],
            track_number=meta["track_number"],
            disc_number=meta["disc_number"],
            has_artwork=has_artwork,
            added_at=added_at_for_insert(ctx.date_inserts),
        )
        if source is not None:
            track.source_system_id, track.source_category = source

        session.add(track)
        logger.debug(f"DB: committing new audio '{filename}'")
        try:
            _db_call(session.commit, f"commit audio '{filepath}'", session)
            ctx.inserted_ids.add(track.id)
            stats["new_audio"] += 1
            logger.info(f"Added audio: {meta['title'] or filename}")
        except DatabaseBusyError as e:
            logger.error(f"DB error: {e} - rolling back '{filename}'")
            session.rollback()
            stats["errors"] += 1
        except IntegrityError:
            session.rollback()
            logger.debug(f"Audio already exists, skipping: {filepath}")
    return False


# Presupported/unsupported detection. Checked against the filename *and* the
# folder path above it, because the near-universal convention on model sites is
# folder-level — ``Goblins/Presupported/goblin_a.stl`` — rather than per file.
#
# Order matters and is not incidental: "unsupported" contains "supported", so a
# naive supported-first check labels every unsupported file as presupported.
# _UNSUPPORTED is always tried first, and the supported pattern deliberately
# does not match a bare "supported" preceded by "un".
_UNSUPPORTED_RE = re.compile(
    r"(?:^|[\W_])(?:un[\s_-]?supported|unsup|no[\s_-]?supports?|raw)(?:$|[\W_])",
    re.I,
)
_PRESUPPORTED_RE = re.compile(
    r"(?:^|[\W_])(?:pre[\s_-]?supported|presup|supported|supports?|sup)(?:$|[\W_])",
    re.I,
)


def _detect_support(relative_path: str) -> Optional[bool]:
    """True presupported, False unsupported, None when the name says nothing.

    Deliberately tri-state rather than defaulting to False: a library that does
    not use the convention would otherwise have every model asserting it ships
    without supports, which is a claim the scan cannot make.
    """
    text = relative_path.replace("\\", "/")
    if _UNSUPPORTED_RE.search(text):
        return False
    if _PRESUPPORTED_RE.search(text):
        return True
    return None


def _enrich_model(record: Any, filepath: str) -> None:
    """Fill the 3D-specific columns on a freshly built model row.

    All three reads are cheap by construction: the triangle count comes from the
    binary STL's 84-byte header rather than a parse, the support flag is a regex
    over the path we already have, and the deferral decision follows from the
    count.

    A mesh past ``INLINE_TRIANGLE_BUDGET`` is flagged rather than rendered here.
    Rasterising happens in Python, so a 4M-triangle scan costs tens of seconds —
    time the library walk should not spend. The deferred thumbnail queue picks it
    up once the fast phases are done, exactly as image-only PDFs are handed to
    the deferred-OCR queue.
    """
    from .stl_render import INLINE_TRIANGLE_BUDGET, MAX_TRIANGLES, triangle_count

    count = triangle_count(filepath)
    record.triangle_count = count
    record.is_supported = _detect_support(record.relative_path or filepath)
    # 0 means "not a binary STL" (an ASCII mesh, or a format with no parser), so
    # it says nothing about weight and must not be read as "small".
    record.thumbnail_pending = INLINE_TRIANGLE_BUDGET < count <= MAX_TRIANGLES
