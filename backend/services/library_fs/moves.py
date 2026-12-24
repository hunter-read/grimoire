"""Moving and renaming, with the indexed rows carried along.

This is the heart of the feature. ``filepath`` is the identity of every indexed
row, so a bare ``os.rename`` orphans the record and the next scan re-inserts it
without its tags, favorites, bookmarks, progress, or campaign links. Here the
move and the relink happen together: the file lands first (a failed rename must
not leave the DB pointing at a path that was never created), then the row is
updated in place — id preserved — and a DB failure rolls the file back, so disk
and database never disagree.

Sidecars travel with their content file, and derived state keyed by the old
path (thumbnails, cached content) is re-homed rather than regenerated.
"""
import errno
import os
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

from sqlalchemy import or_
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from ... import library_links
from ...config import begin_write, logger
from ...services import library_fs  # package namespace, for patch-sensitive calls
from ...indexer.categories import UNCATEGORIZED
from ...indexer.factions import link_folder_factions
from ...models.game_types import GAME_TYPE_WARGAME
from ...models.library import Book
from ...models.media import Audio, AudioFolder, GenericMap, MapFolder, Token, TokenFolder
from ...sql_paths import path_at_or_under, path_under
from ..browse.paths import own_gallery_key
from ..filename_rules.folders import relink_rules
from .. import folder_access
from .constants import COLLECTIONS, FOLDER_MODELS, _THUMB_SECTIONS, LibraryFSError
from .paths import (
    assert_name_usable,
    MAX_SEGMENT_BYTES,
    assert_holds_no_link,
    assert_not_linked,
    assert_writable,
    collection_of,
    in_book_section,
    is_armory,
    library_root,
    not_writable,
    os_reason,
    safe_destination,
    safe_join,
    sidecars_for,
    to_relative,
)
from .placement import (
    BookPlacement,
    category_folder_for,
    folder_categories_off,
    read_book_placement,
)
from .thumbnails import _put_thumbnails_back, _rehome_thumbnail, _section_for_model
from .wargame_placement import wargame_category_folder_for

# Gallery rows, and their folder-tag tables, that can be read from a book
# folder (issue #1008) - moved along with the books when that folder moves.
_SHELF_GALLERY_MODELS: tuple[Any, ...] = (GenericMap, Token, Audio)
_SHELF_GALLERY_FOLDERS = (MapFolder, TokenFolder, AudioFolder)

# A move batch holding SQLite's write lock longer than this is logged: every
# other write waited for it (see ``move_paths``).
_SLOW_LOCK_SECONDS = 5.0

# A rename the filesystem refused for want of write access: a read-only mount,
# or (when the up-front ``os.access`` check was fooled, as by some NAS ACLs) a
# permission the container's user doesn't have.
_CANNOT_WRITE = (errno.EROFS, errno.EACCES, errno.EPERM)

def _under_link(path: Path) -> bool:
    return library_links.first_link(path, library_root()) is not None


def _relocation_target(db: Session, src: Path, category: str) -> Optional[Path]:
    """Where ``src`` goes for ``category``, or None when it stays where it is."""
    if not src.is_file() or not in_book_section(src):
        return None
    # A read-only library must degrade silently: this is the documented
    # behaviour, not a failure to report. A book in a linked folder is in the
    # same position (issue #978): Grimoire reads through links, never writes.
    if not os.access(src.parent, os.W_OK | os.X_OK) or _under_link(src):
        return None
    # With folder-name inference off, no rescan reads the category from the
    # folders, so there is nothing to make it stick against: it stays metadata,
    # and the file stays where its owner put it (issue #1112).
    if folder_categories_off(db, src):
        return None
    # A wargame book's folders name its factions too, so it moves within its
    # innermost faction rather than to the system's folder for the category.
    if is_armory(src):
        dest_dir = wargame_category_folder_for(db, src, category)
    elif read_book_placement(db, src).category == category:
        # Already somewhere the scanner reads as ``category``: a book in
        # ``Maps/Some Series/`` is a map where it stands. Moving it to the
        # category folder itself would only flatten it out of its series
        # folder (issue #1013).
        return None
    else:
        dest_dir = category_folder_for(db, src, category)
    if dest_dir is None or dest_dir == src.parent:
        return None
    if not os.access(dest_dir, os.W_OK | os.X_OK) or _under_link(dest_dir):
        return None
    try:
        return _dest_for(dest_dir, src.name, on_conflict="rename")
    except LibraryFSError:
        return None


def relocate_book_for_category(db: Session, book: Any, category: str) -> Optional[str]:
    """Move a book into the folder matching its new category, best-effort.

    The new library-relative path when the file moved, else None. See
    :func:`relocate_book_undoable`, which this wraps.
    """
    moved = relocate_book_undoable(db, book, category)
    return moved[0] if moved else None


def relocate_book_undoable(
    db: Session, book: Any, category: str
) -> Optional[tuple[str, Callable[[], bool]]]:
    """Move a book into the folder matching its new category, best-effort.

    Changing a book's category in the metadata editor previously changed only the
    row, which the next rescan would then overwrite from the unchanged folder —
    the edit silently reverted. Moving the file makes the folder the source of
    truth it already was, so the category sticks.

    **Never raises while the file stays put.** This is a side effect of a
    metadata save that has already succeeded, and a read-only library is a
    supported configuration: a user on a read-only mount should get their
    category change recorded, not an error about a move they never asked for.
    A filesystem failure before the file moves returns None and leaves it where
    it is. Once it has moved, a failure to carry its sidecars or write the row
    (which is flushed here) puts the file back and raises, so the caller rolls
    the row back with it rather than committing a row that names a path the
    file is not at. A database error before the move raises too.

    A book whose folders already read as ``category`` stays put, however deep it
    sits below the category folder.

    Returns the new library-relative path when the file moved, with a callable
    that puts the file, the sidecars carried with it and its re-homed thumbnail
    back, for a caller whose COMMIT then fails, and answers whether the file
    made it. None when the file stayed put.
    """
    filepath = getattr(book, "filepath", "") or ""
    if not filepath or not category:
        return None
    src = Path(filepath)
    try:
        dest = _relocation_target(db, src, category)
    except (OSError, LibraryFSError) as e:
        # Nothing has moved; the edit stands. A database error is not caught:
        # it has spoiled the transaction, so the caller must roll back.
        logger.warning("Could not work out where %s goes for category %s: %s", src, category, e)
        return None
    if dest is None:
        return None
    # The same file may also be a map, token or track in its gallery (issue
    # #1008): those rows move with the book, as they do in a file-manager move,
    # so they keep answering to the book rather than to the folder it left.
    # A leftover row already at the destination (its file long gone, as the
    # destination is free on disk) would trip the unique path: that twin stays
    # where it is, flagged missing, so it is shown to admins only, and the
    # leftover - now beside the moved book - answers to the book instead.
    shelf_rows = []
    for model in _SHELF_GALLERY_MODELS:
        for row in db.query(model).filter(model.relative_path == to_relative(src)):
            taken = db.query(model.id).filter(
                model.id != row.id,
                or_(model.filepath == str(dest), model.relative_path == to_relative(dest)),
            )
            shelf_rows.append((model, row, taken.first() is None))

    try:
        os.replace(src, dest)
    except OSError as e:
        if getattr(e, "errno", None) == 18:  # EXDEV
            try:
                shutil.move(str(src), str(dest))
            except OSError as exc:
                logger.warning("Could not relocate %s for category %s: %s", src, category, exc)
                return None
        else:
            logger.warning("Could not relocate %s for category %s: %s", src, category, e)
            return None

    carried: list[tuple[Path, Path]] = []
    rehomed: list[tuple[Path, Path]] = []
    try:
        carried = _carry_sidecars(src, dest, is_dir=False)
        _keep(rehomed, library_fs._relink(db, Book, book, dest))
        for model, row, free in shelf_rows:
            if free:
                _keep(rehomed, library_fs._relink(db, model, row, dest))
            else:
                row.is_missing = True
        # ``_relink`` re-derives the category from the destination path. That is
        # right for a drag-and-drop move, but here the user's explicit choice is
        # the input: keep it, so a folder whose name infers to something else
        # cannot quietly overrule the edit that caused the move.
        book.category = category
        # Written now, so a database that refuses it does so while the file
        # can still be put back; only the caller's COMMIT is left after this.
        db.flush()
    except Exception:
        _undo_relocation(src, dest, carried, rehomed)
        raise
    logger.info("Recategorised %s -> %s (%s)", to_relative(src), to_relative(dest), category)
    return to_relative(dest), lambda: _undo_relocation(src, dest, carried, rehomed)


def _keep(rehomed: list[tuple[Path, Path]], moved: Optional[tuple[Path, Path]]) -> None:
    """Note a thumbnail ``_relink`` re-homed, so an undo can put it back."""
    if moved is not None:
        rehomed.append(moved)


def _undo_relocation(
    src: Path,
    dest: Path,
    carried: list[tuple[Path, Path]],
    rehomed: Sequence[tuple[Path, Path]] = (),
) -> bool:
    """Put a moved file or folder back where it was, with what went along with it.

    The sidecars carried with it, and the thumbnails re-homed for its rows
    (``rehomed``, each ``(where it was, where it went)``), go back too, so the
    rolled-back rows find their covers where they left them. Answers whether
    the item itself made it back; a failure is logged, never raised, as this
    runs while another failure is already on its way to the caller.
    """
    _restore_sidecars(carried)
    _put_thumbnails_back(rehomed)
    try:
        os.replace(dest, src)
    except OSError as e:
        if getattr(e, "errno", None) != errno.EXDEV:
            logger.error("Could not move %s back to %s: %s", dest, src, e)
            return False
        # It crossed filesystems on the way there, so it has to on the way back.
        try:
            shutil.move(str(dest), str(src))
        except OSError as exc:
            logger.error("Could not move %s back to %s: %s", dest, src, exc)
            return False
    return True


# ---------------------------------------------------------------------------
# Cache fixups
# ---------------------------------------------------------------------------

def _fix_caches(
    model: Any, record: Any, old_path: str, new_path: str
) -> Optional[tuple[Path, Path]]:
    """Re-point every path-keyed cache after a record's file moved.

    Books carry the most derived state: rendered pages (disk + Valkey) and an
    open document handle, keyed by the old path. Those are dropped outright -
    pages re-render on demand - while the thumbnail is renamed rather than
    discarded, since nothing would regenerate it until a rescan. The FTS rows are
    kept: they are keyed by the record's id, which survives the move, and the
    file's bytes have not changed (issue #503).
    """
    if model is Book:
        from ..content_cache import invalidate_book_content

        # The thumbnail is re-homed under the new key below, so it must not be
        # deleted here — pass no thumb_path and let the rename stand. No ``db``
        # either: that would delete the search rows while the book stays marked
        # indexed, and nothing would ever rebuild them.
        invalidate_book_content(record.id, old_path, thumb_path=None)

    # Last, so nothing after it can fail with the thumbnail moved and its new
    # place unreported: an undo puts back exactly the file this returns.
    section = _THUMB_SECTIONS.get(_section_for_model(model))
    if not section:
        return None
    moved: list[tuple[Path, Path]] = []
    record.has_thumbnail = _rehome_thumbnail(record, section, old_path, new_path, moved)
    return moved[0] if moved else None


# ---------------------------------------------------------------------------
# Operations
# ---------------------------------------------------------------------------


@dataclass
class MoveResult:
    """What a move/rename actually did, for the response and the audit log."""

    moved: list[dict] = field(default_factory=list)
    skipped: list[dict] = field(default_factory=list)

    @property
    def count(self) -> int:
        return len(self.moved)


def _find_record(db: Session, path: Path) -> tuple[Optional[Any], Optional[Any]]:
    """Locate the indexed row for a file path, with its model.

    Returns ``(None, None)`` for an unindexed file — a sidecar, an ``.opf``, a
    cover image. Those are still moved on disk; there is simply no row to relink.
    """
    section = collection_of(path)
    if not section:
        return None, None
    model = COLLECTIONS[section]
    record = db.query(model).filter(model.relative_path == to_relative(path)).first()
    return record, (model if record is not None else None)


def _relink(db: Session, model: Any, record: Any, dest: Path) -> Optional[tuple[Path, Path]]:
    """Carry a new location onto an existing row, preserving its id.

    Called by its siblings as ``library_fs._relink`` rather than directly: tests
    substitute a failing version via the package namespace to exercise the
    rollback paths, and a direct call would bypass the patch.

    This is the heart of the feature. Everything referencing the record — tags,
    favorites, bookmarks, progress, campaign links, FTS rows — is keyed by id, so
    updating the path in place keeps all of it attached. Creating a new row and
    deleting the old one would look equivalent and lose every one of them.
    """
    old_path = record.filepath
    record.filepath = str(dest)
    record.filename = dest.name
    record.relative_path = to_relative(dest)
    # The file demonstrably exists at the destination, so clear any stale
    # missing flag left by an earlier scan.
    record.is_missing = False

    if model is Book:
        placement = read_book_placement(db, dest)
        # Only overwrite the system when the destination resolves to one; a book
        # moved somewhere unrecognised keeps its current system rather than
        # becoming orphaned. Its game type is its system's, so it changes with
        # the system and only then: a book moved from books/ into an armory
        # folder no rescan has registered yet stays a role-playing book on its
        # old shelf until the rescan re-homes it.
        was_wargame = record.game_type == GAME_TYPE_WARGAME
        old_system, old_type = record.game_system_id, record.game_type
        if placement.system is not None:
            record.game_system_id = placement.system.id
            record.game_type = placement.system.game_type or placement.game_type
        if folder_categories_off(db, dest):
            # With folder-name inference off at the destination the folders say
            # nothing about the book, as the scanner reads them, so it keeps the
            # category it has (issue #1112). Not across game types, though: an
            # army book's category means nothing to a role-playing book. And
            # its factions belong to the system it left.
            if record.game_type != old_type:
                record.category = UNCATEGORIZED
            if record.game_system_id != old_system:
                record.factions = []
        else:
            record.category = placement.category
            if was_wargame or placement.game_type == GAME_TYPE_WARGAME:
                _relink_factions(db, record, placement)
    elif model in _SHELF_GALLERY_MODELS:
        _relink_source(db, record, dest)

    return _fix_caches(model, record, old_path, str(dest))


def _relink_source(db: Session, record: Any, dest: Path) -> None:
    """Point a moved gallery row at the shelf it now sits on (issue #1008).

    Its access follows that shelf, so a track moved from an open system into a
    restricted one must answer to the restricted one straight away, not at the
    next scan. Into the gallery's own folder it has no shelf at all. A
    destination no rescan has registered a system for keeps the old system,
    as a moved book does.
    """
    if not in_book_section(dest):
        record.source_system_id = None
        record.source_category = None
        return
    placement = read_book_placement(db, dest)
    if placement.system is not None:
        record.source_system_id = placement.system.id
    record.source_category = placement.category


def _relink_factions(db: Session, book: Any, placement: BookPlacement) -> None:
    """Make a moved book's factions the ones its new folders name.

    A wargame book's factions are read from its folders - nothing else sets
    them - so the ones its old folders named are stale the moment it moves:
    ``Factions/Necrons/`` to ``Factions/Aeldari/`` is a different army. They are
    replaced by the destination's chain, created as the scanner would create
    them (``link_folder_factions``). A book that ends up in books/, or in an
    armory folder with no registered system to hang factions off, has none
    until a rescan says otherwise.
    """
    book.factions = []
    system = placement.system
    if system is not None and system.game_type == GAME_TYPE_WARGAME and placement.factions:
        link_folder_factions(db, book, system, placement.factions)


def _carry_sidecars(src: Path, dest: Path, *, is_dir: bool) -> list[tuple[Path, Path]]:
    """Move ``src``'s sidecars alongside it, re-stemming them onto ``dest``.

    A sidecar is named from its content's stem, so a move that renames the file
    (a conflict-resolving ``ArtifactName (2).pdf``, or a rename outright) has to
    rewrite the sidecar's name too, or the pair silently breaks: the scanner
    looks for ``<stem>.opf`` and would no longer find it.

    Returns the ``(from, to)`` pairs actually moved so the caller can undo them
    if the database work that follows fails. Failures here are logged rather than
    raised - the content file has already moved, and refusing to complete the
    operation over a metadata file would leave the worse mess.

    ``is_dir`` must be captured by the caller *before* the move: this runs after
    the rename, when ``src`` no longer exists and would report False for a folder.
    """
    if is_dir:
        # A folder move carries its contents already; the sidecars inside it
        # keep both their names and their neighbours.
        return []

    moved: list[tuple[Path, Path]] = []
    for sidecar, name in _sidecar_names(src, dest.name):
        target = dest.parent / name
        # ``lexists`` answers False rather than raising for a path the system
        # can't look up; the move below then fails, and is logged.
        if os.path.lexists(target):
            logger.warning("Not moving sidecar %s: %s already exists", sidecar, target)
            continue
        try:
            os.replace(sidecar, target)
        except OSError as e:
            if getattr(e, "errno", None) == 18:  # EXDEV - different filesystems
                try:
                    shutil.move(str(sidecar), str(target))
                except OSError as exc:
                    logger.warning("Could not move sidecar %s: %s", sidecar, exc)
                    continue
            else:
                logger.warning("Could not move sidecar %s: %s", sidecar, e)
                continue
        moved.append((sidecar, target))
    return moved


def _sidecar_names(src: Path, dest_name: str) -> list[tuple[Path, str]]:
    """Each of ``src``'s sidecars with the name it takes beside ``dest_name``."""
    dest_stem = Path(dest_name).stem if Path(dest_name).suffix else dest_name
    return [
        (sidecar, f"{dest_stem}{sidecar.name[len(src.name) - len(src.suffix):]}")
        for sidecar in sidecars_for(src)
    ]


def _check_sidecar_names(src: Path, dest_name: str) -> None:
    """Refuse a new name whose sidecars' names no filesystem holds.

    Checked before anything moves: a book's name may fit while its
    ``.cover.jpg`` beside it does not, and finding out half-way would leave the
    book moved and its sidecar behind.
    """
    for _, name in _sidecar_names(src, dest_name):
        _check_name_length(name)


def _restore_sidecars(moved: list[tuple[Path, Path]]) -> None:
    """Put carried sidecars back, for when the DB work after a move failed."""
    for original, target in moved:
        try:
            os.replace(target, original)
        except OSError as e:
            logger.error("Could not roll back sidecar %s -> %s: %s", target, original, e)


def _check_name_length(name: str) -> None:
    """Refuse a name no filesystem holds; asking one about it raises ENAMETOOLONG."""
    if len(os.fsencode(name)) > MAX_SEGMENT_BYTES:
        raise LibraryFSError(
            f"A file or folder name can be at most {MAX_SEGMENT_BYTES} bytes long", code="invalid"
        )


def _dest_for(dest_dir: Path, name: str, *, on_conflict: str) -> Path:
    """Resolve the final destination path, applying the collision policy.

    ``skip`` and ``rename`` both exist because bulk moves and single moves want
    different things: a bulk reorganisation should step over a collision and
    report it, while a deliberate single move is better served by landing the
    file under a suffixed name than by silently doing nothing. Overwriting is
    never implicit — it would destroy a file and the metadata attached to it.
    """
    _check_name_length(name)
    target = dest_dir / name
    # ``lexists``: a broken link reports that nothing exists, and replacing
    # onto it would destroy the link - the admin's, pointing at a folder not
    # mounted right now (issue #978).
    if not os.path.lexists(target):
        return target
    if on_conflict == "skip":
        raise LibraryFSError(f"A file named '{name}' already exists there", code="conflict")
    stem, suffix = Path(name).stem, Path(name).suffix
    for i in range(2, 1000):
        candidate_name = f"{stem} ({i}){suffix}"
        _check_name_length(candidate_name)
        candidate = dest_dir / candidate_name
        if not os.path.lexists(candidate):
            return candidate
    raise LibraryFSError(f"Could not find a free name for '{name}'", code="conflict")


def move_paths(
    db: Session,
    sources: list[str],
    destination: str,
    *,
    on_conflict: str = "skip",
) -> MoveResult:
    """Move files and folders into ``destination``, relinking every indexed row.

    Accepts a mix of files and folders so the UI can drag a whole category across
    without enumerating its contents. A folder move relinks every record beneath
    it, since each one's path changed.

    Collisions and per-item failures are collected rather than raised: a bulk
    move of forty files should not abort on the one that clashes, and the caller
    needs to know which ones did not make it.
    """
    dest_dir = safe_destination(destination)
    if not dest_dir.is_dir():
        raise LibraryFSError("Destination is not a folder", code="invalid")
    assert_writable(dest_dir)

    result = MoveResult()
    undo: list[Callable[[], bool]] = []
    # Each item's relinks are written in a savepoint (see ``_move_one``). On
    # SQLite, one opened before anything has been written starts a transaction
    # of its own, and releasing it commits that item there and then, where the
    # final commit below could no longer take it back. Opening the transaction
    # first makes every item wait for that commit, as it does on PostgreSQL.
    # Immediate, so SQLite's write lock is taken before the first read: each
    # item reads, moves files, then writes, and a deferred transaction whose
    # snapshot another writer overtook during the move would be refused the
    # lock outright. On SQLite other writers therefore wait for the whole batch.
    try:
        begin_write(db, immediate=True)
    except OperationalError as e:
        # Another writer held the database past the busy timeout. Nothing has
        # moved yet, so this is a plain refusal.
        db.rollback()
        logger.warning("Could not start a move: %s", e)
        raise LibraryFSError(
            "The library database is busy, so nothing was moved; try again in a moment",
            code="io_error",
        ) from e
    started = time.monotonic()
    try:
        _move_batch(db, sources, dest_dir, on_conflict, result, undo)
    finally:
        held = time.monotonic() - started
        if held > _SLOW_LOCK_SECONDS and db.get_bind().dialect.name == "sqlite":
            logger.warning(
                "A move of %d item(s) held the database's write lock for %.1f s; other "
                "writes waited for it",
                len(sources),
                held,
            )
    return result


def _move_batch(
    db: Session,
    sources: list[str],
    dest_dir: Path,
    on_conflict: str,
    result: MoveResult,
    undo: list[Callable[[], bool]],
) -> None:
    """The body of :func:`move_paths`, once its transaction is open."""
    try:
        for raw in sources:
            try:
                src = safe_join(raw, must_exist=True)
                undo.append(_move_one(db, src, dest_dir, on_conflict, result))
            except LibraryFSError as e:
                result.skipped.append({"path": raw, "reason": e.message, "code": e.code})
            except OSError as e:
                logger.warning("Move failed for %s: %s", raw, e)
                result.skipped.append({"path": raw, "reason": os_reason(e), "code": "io_error"})
    except BaseException:
        # Anything else - a database error reading a later item's rows - ends
        # the batch. Its rows are never committed, so every item already moved
        # goes back, or its files would sit at paths no row names.
        try:
            db.rollback()
        finally:
            for put_back in reversed(undo):
                put_back()
        raise

    if result.moved:
        _commit_moves(db, undo)
    else:
        # Nothing moved, so nothing to save - but the transaction opened before
        # the batch holds SQLite's write lock until it ends.
        db.rollback()


def _commit_moves(db: Session, undo: list[Callable[[], bool]]) -> None:
    """Commit a batch of moves, or put every moved item back if that fails.

    The files are already at their new paths. A COMMIT the database refuses
    (busy past its timeout, a full disk, a lost connection) leaves every row,
    folder tag and folder access rule at the old ones - and an access rule left
    behind would open the moved folder's books to everyone. So the items go
    back, last moved first, and the disk agrees with the database again.
    """
    try:
        db.commit()
    except Exception as e:
        # A COMMIT that raises after the server applied it (a connection lost
        # on the way back) cannot be told apart from one that failed. The items
        # go back either way. If the rows did move, the next scan pairs the
        # books with their files again by content, but folder tags and folder
        # access rules stay at the new paths and need putting right by hand.
        logger.error("Saving a move failed, so it is being undone: %s", e)
        stuck: list[Callable[[], bool]] = []
        try:
            db.rollback()
        finally:
            # Even if the rollback itself fails, the files go back: the rows
            # never moved.
            stuck = [put_back for put_back in reversed(undo) if not put_back()]
        if stuck:
            raise LibraryFSError(
                "The move could not be saved, and some items could not be moved back; "
                "a rescan will reconcile them",
                code="io_error",
            ) from e
        raise LibraryFSError(
            "The move could not be saved, so everything was left where it was", code="io_error"
        ) from e


def _move_one(
    db: Session, src: Path, dest_dir: Path, on_conflict: str, result: MoveResult
) -> Callable[[], bool]:
    """Move one file or folder and relink whatever it contained.

    Returns a callable that puts it back - with its sidecars and re-homed
    thumbnails - for when the batch's COMMIT fails; it answers whether the item
    made it back.
    """
    if src == library_root():
        raise LibraryFSError("The library root cannot be moved", code="forbidden")
    if src.is_dir() and dest_dir.is_relative_to(src):
        # Moving a folder into itself or its own descendant would detach the
        # subtree; the OS error for this is obscure, so name it plainly.
        raise LibraryFSError("A folder cannot be moved inside itself", code="invalid")
    if src.parent == dest_dir:
        raise LibraryFSError("Already in that folder", code="noop")

    assert_not_linked(src)
    assert_holds_no_link(src, pending_deletes=True)
    assert_writable(src.parent)
    dest = _dest_for(dest_dir, src.name, on_conflict=on_conflict)
    if not src.is_dir():
        # A suffixed name ("Book (2).pdf") can fit while a sidecar's does not;
        # refused here, as a skip, before anything moves.
        _check_sidecar_names(src, dest.name)

    # Collect affected rows *before* the move, while their stored paths still
    # match what is on disk. Capture the directory-ness now too: after the
    # rename, ``src`` no longer exists, so a later ``is_dir()`` would report
    # False and collapse every child onto the destination folder itself.
    was_dir = src.is_dir()
    affected = _records_under(db, src)

    try:
        os.replace(src, dest)
    except OSError as e:
        if getattr(e, "errno", None) == 18:  # EXDEV — different filesystems
            shutil.move(str(src), str(dest))
        elif getattr(e, "errno", None) in _CANNOT_WRITE:
            raise not_writable(src.parent) from e
        else:
            raise

    # Sidecars follow their content: they describe this file, and leaving them
    # behind would both orphan them and break the pairing the scanner reads.
    carried = _carry_sidecars(src, dest, is_dir=was_dir)

    # A savepoint per item: the batch commits once at the end, so rolling back
    # the whole session here would also undo the relinks of every item already
    # moved, leaving their files moved on disk with rows at the old paths.
    # ``move_paths`` opened the transaction first, so on SQLite too releasing
    # this savepoint leaves the item for that final commit to decide.
    rehomed: list[tuple[Path, Path]] = []
    savepoint = None
    try:
        # Inside the ``try``: the item has moved, so even a savepoint that
        # cannot be opened has to put it back.
        savepoint = db.begin_nested()
        for model, record, old_path in affected:
            new_path = dest / Path(old_path).relative_to(src) if was_dir else dest
            _keep(rehomed, library_fs._relink(db, model, record, Path(new_path)))
        if was_dir:
            _relink_folders(db, src, dest)
        savepoint.commit()
    except Exception as e:
        # The DB could not be brought in line with the disk. Put the file back so
        # the two agree, rather than leaving rows pointing at a path that moved.
        logger.warning("Relinking %s after a move failed: %s", src, e)
        put_back = False
        try:
            if savepoint is not None:
                savepoint.rollback()
        finally:
            put_back = _undo_relocation(src, dest, carried, rehomed)
        if not put_back:
            logger.error("Could not roll back move %s -> %s; DB and disk disagree", src, dest)
            raise LibraryFSError(
                "Moved, but its records could not be updated and it could not be moved "
                "back; a rescan will reconcile it",
                code="io_error",
            ) from e
        # Reported like any other skipped item, so the rest of the batch goes on.
        raise LibraryFSError(
            "Its records could not be updated, so it was left where it was", code="io_error"
        ) from e

    result.moved.append({"from": to_relative(src), "to": to_relative(dest), "records": len(affected)})
    return lambda: _undo_relocation(src, dest, carried, rehomed)


def _records_under(db: Session, path: Path) -> list[tuple[Any, Any, str]]:
    """Every indexed row at, or beneath, ``path``.

    A file yields at most one row; a folder yields everything under it, matched
    by path prefix. The trailing separator on the prefix keeps ``Core`` from
    also matching a sibling ``Core Rules``.

    Matched on ``relative_path`` rather than the absolute ``filepath``. Both
    describe the same file, but ``filepath`` is stored by joining onto
    ``LIBRARY_PATH`` verbatim, so its spelling follows however that variable
    happens to be written — the default ``./library`` yields
    ``./library/tokens/x.png`` where this module's ``Path`` arithmetic produces
    ``library/tokens/x.png``. An exact string comparison between the two then
    matches nothing, and the caller renames the file on disk while relinking no
    rows at all: the library ends up with a row pointing at a path that no
    longer exists, and the next scan inserts a *second* row under a new id,
    detaching every tag, favourite, and variant link from the file. Since
    ``relative_path`` is stored via ``os.path.relpath`` and read back via
    ``to_relative`` — both of which normalise the root away — it is the same
    string on both sides regardless of how the root is spelled.
    """
    section = collection_of(path)
    if not section:
        return []
    model = COLLECTIONS[section]
    # A book folder's files may also be gallery rows (issue #1008): those are
    # relinked with the books, so the gallery keeps their tags and favourites.
    models = [model, *(_SHELF_GALLERY_MODELS if model is Book else [])]
    found: list[tuple[Any, Any, str]] = []
    for each in models:
        if path.is_dir():
            # Forward-slashed to match how ``to_relative`` stores it, on every OS.
            prefix = to_relative(path) + "/"
            rows = db.query(each).filter(path_under(each.relative_path, prefix)).all()
        else:
            rows = db.query(each).filter(each.relative_path == to_relative(path)).all()
        found += [(each, r, r.filepath) for r in rows]
    return found


def _folder_rel(path: Path) -> tuple[str, str]:
    """``(section, collection-relative path)`` for a library directory.

    Media folder rows store their path relative to the *collection* dir
    (``Battlemaps/Swamps``, not ``maps/Battlemaps/Swamps``), so the section head
    has to come off before the row can be matched - unless the folder is named
    like a book shelf, see ``browse.paths.own_gallery_key``.
    """
    section = collection_of(path) or ""
    rel = to_relative(path)
    rel = rel.split("/", 1)[1] if "/" in rel else ""
    if section and not in_book_section(path):
        # An own gallery folder named like a shelf is keyed with its collection
        # in front (issue #1008, ``browse.paths.own_gallery_key``).
        rel = own_gallery_key(section, rel)
    return section, rel


def _relink_folders(db: Session, src: Path, dest: Path) -> int:
    """Carry folder-tag rows from ``src`` onto ``dest``, including descendants.

    The file rows under a renamed directory are relinked by id, but a folder's
    own row is addressed by path, so nothing carried it and its tags silently
    stopped applying to everything inside — while the row itself lived on as a
    folder the tags view still listed but that no longer existed on disk. That is
    both halves of issue #445's folder symptom.

    Book folders are deliberately untouched: a ``BookFolder.path`` is
    ``{system_id}/{category}/…`` rather than a disk path, so it is unaffected by
    a rename that keeps the book in the same system and category, and a rename
    that does not is resolved by the placement logic on the relinked rows.

    A destination row may already exist (renaming onto a path some earlier scan
    recorded); its tags absorb the source's rather than colliding on the unique
    path, and the now-redundant source row is dropped.
    """
    # Naming patterns and folder access rules are keyed by disk path too, books
    # included, so they travel with the folder whatever its collection. An access
    # rule left behind would open the folder's books up to everyone.
    relink_rules(db, to_relative(src), to_relative(dest))
    folder_access.relink_rules(db, to_relative(src), to_relative(dest))

    section, src_rel = _folder_rel(src)
    _, dest_rel = _folder_rel(dest)
    changed = 0
    if COLLECTIONS.get(section) is Book:
        # A book shelf folder read into a gallery is tagged there under its
        # whole path (issue #1008), so those tag rows travel by that path.
        for gallery_folder_model in _SHELF_GALLERY_FOLDERS:
            changed += _move_folder_rows(
                db, gallery_folder_model, to_relative(src), to_relative(dest)
            )
    folder_model = FOLDER_MODELS.get(section)
    if folder_model is None or not src_rel:
        return changed
    return changed + _move_folder_rows(db, folder_model, src_rel, dest_rel)


def _move_folder_rows(db: Session, folder_model: Any, src_rel: str, dest_rel: str) -> int:
    """Re-path one folder table's rows at or under ``src_rel`` onto ``dest_rel``."""
    # The folder itself plus everything beneath it: a rename moves the whole
    # subtree, so a tagged child folder has to travel too.
    rows = (
        db.query(folder_model)
        .filter(path_at_or_under(folder_model.path, src_rel))
        .all()
    )
    if not rows:
        return 0

    existing = {
        f.path: f
        for f in db.query(folder_model)
        .filter(path_at_or_under(folder_model.path, dest_rel))
        .all()
    }

    changed = 0
    for row in rows:
        suffix = row.path[len(src_rel):]
        new_path = dest_rel + suffix
        clash = existing.get(new_path)
        if clash is not None and clash is not row:
            merged = list(clash.tags or [])
            for tag in row.tags or []:
                if tag not in merged:
                    merged.append(tag)
            clash.tags = merged
            db.delete(row)
        else:
            row.path = new_path
        changed += 1
    return changed


def rename_path(db: Session, target: str, new_name: str) -> dict:
    """Rename a file or folder in place, relinking every record beneath it.

    Distinct from the existing display-name edit, which only changes the DB
    title: this changes the bytes on disk. ``new_name`` is a bare name, never a
    path — accepting a path here would make rename a second, less-guarded move.
    """
    src = safe_join(target, must_exist=True)
    if src == library_root():
        raise LibraryFSError("The library root cannot be renamed", code="forbidden")

    clean = (new_name or "").strip()
    if not clean or clean in (".", ".."):
        raise LibraryFSError("Name is empty", code="invalid")
    if "/" in clean or "\\" in clean or "\x00" in clean:
        raise LibraryFSError("Name cannot contain a path separator", code="invalid")
    assert_name_usable(clean, had=src.name)

    _check_name_length(clean)
    if not src.is_dir():
        _check_sidecar_names(src, clean)
    assert_not_linked(src)
    assert_holds_no_link(src, pending_deletes=True)
    assert_writable(src.parent)
    # Through the guard, which also refuses a path too long as a whole.
    try:
        dest = safe_join(f"{to_relative(src.parent)}/{clean}")
    except LibraryFSError as e:
        # A link leading back to itself is "not found" to the guard, but its
        # name is taken all the same.
        if e.code == "not_found" and (src.parent / clean).is_symlink():
            raise LibraryFSError(f"'{clean}' already exists", code="conflict") from e
        raise
    if dest == src:
        return {"from": to_relative(src), "to": to_relative(src), "records": 0}
    # A case-only rename (``crystallica.pdf`` → ``Crystallica.pdf``) on a
    # case-insensitive filesystem finds the source itself at the destination.
    # That is not a clash, and it is exactly what renaming onto a naming
    # pattern produces.
    # ``lexists`` so a broken link in the way counts as taken (issue #978).
    if os.path.lexists(dest) and not (
        not dest.is_symlink() and dest.exists() and os.path.samefile(src, dest)
    ):
        raise LibraryFSError(f"'{clean}' already exists", code="conflict")

    # Both captured before the rename: afterwards ``src`` is gone, and treating a
    # renamed folder as a file would collapse its children onto the folder path.
    was_dir = src.is_dir()
    affected = _records_under(db, src)
    try:
        os.replace(src, dest)
    except OSError as e:
        if getattr(e, "errno", None) in _CANNOT_WRITE:
            raise not_writable(src.parent) from e
        if getattr(e, "errno", None) == errno.ENAMETOOLONG:
            raise LibraryFSError("The new name or path is too long", code="invalid") from e
        raise LibraryFSError(f"Could not rename: {os_reason(e)}", code="io_error") from e

    # Re-stem the sidecars onto the new name, or the pair breaks: the scanner
    # looks for ``<new stem>.opf`` and the old one would no longer match.
    carried = _carry_sidecars(src, dest, is_dir=was_dir)

    rehomed: list[tuple[Path, Path]] = []
    try:
        for model, record, old_path in affected:
            new_path = dest / Path(old_path).relative_to(src) if was_dir else dest
            _keep(rehomed, library_fs._relink(db, model, record, Path(new_path)))
        if was_dir:
            _relink_folders(db, src, dest)
        db.commit()
    except Exception as e:
        # As in ``_commit_moves``: a COMMIT that raised after it applied cannot
        # be told apart, and only the rows are reconciled by the next scan.
        logger.warning("Saving the rename of %s failed, so it is being undone: %s", src, e)
        put_back = False
        try:
            db.rollback()
        finally:
            put_back = _undo_relocation(src, dest, carried, rehomed)
        if not put_back:
            logger.error("Could not roll back rename %s -> %s; DB and disk disagree", src, dest)
            raise LibraryFSError(
                "Renamed, but its records could not be updated and it could not be renamed "
                "back; a rescan will reconcile it",
                code="io_error",
            ) from e
        raise LibraryFSError(
            "The rename could not be saved, so it was left as it was", code="io_error"
        ) from e

    return {"from": to_relative(src), "to": to_relative(dest), "records": len(affected)}

