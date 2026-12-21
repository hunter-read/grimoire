"""Deleting files and folders, and purging what they left behind.

Deletion has to clear more than the file: the indexed row, its sidecars, and the
derived artefacts keyed by its path (thumbnails, cached content) all go too, or
the library accumulates orphans that the scanner will never revisit. Folder
deletion is deliberately two-tier — an empty folder is a cheap, unconfirmed
operation, while a folder with content requires the caller to echo its name back
as confirmation.
"""
import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from sqlalchemy.orm import Session

from ...config import logger
from ...indexer.constants import CONTAINER_MARKERS, NSFW_MARKER
from ...models.campaigns import Campaign
from ...models.library import Book, GameSystem
from ...models.media import AudioFolder, GenericMap, MapFolder, TokenFolder
from ..campaigns.map_copies import PlannedCopy, plan_map_copies
from ...sql_paths import path_at_or_under
from ..filename_rules.folders import purge_rules
from .. import book_links, folder_access
from . import folders
from .constants import FOLDER_MODELS, _THUMB_SECTIONS, LibraryFSError
from .moves import _SHELF_GALLERY_MODELS, _folder_rel, _records_under
from .paths import (
    assert_holds_no_link,
    assert_not_linked,
    assert_writable,
    collection_of,
    in_book_section,
    is_sidecar,
    library_root,
    os_reason,
    safe_join,
    sidecars_for,
    to_relative,
)
from .references import purge_references, purge_system_references
from .set_aside import SetAside, commit_or_restore, held_for_good, is_aside_name
from .thumbnails import _section_for_model, _thumb_files_for


def _thumbnails_of(model: Any, record: Any) -> list[Path]:
    """Every cached thumbnail file belonging to ``record``.

    Every thumbnail matching the path hash, not just the one the current title
    composes (issue #421). A book whose title was edited after indexing still has
    its cover under the old slug, and the composed name would miss it - silently,
    since the ENOENT that follows is the same errno as an already-deleted file.
    The row is about to go, so anything left behind is unreachable for good.
    """
    section = _THUMB_SECTIONS.get(_section_for_model(model))
    if not (section and getattr(record, "has_thumbnail", False)):
        return []
    return _thumb_files_for(record, section, record.filepath, every=True)


def _unlink_thumbnails(thumbs: list[Path]) -> None:
    for thumb in thumbs:
        try:
            thumb.unlink()
        except OSError as e:
            if getattr(e, "errno", None) != 2:  # ENOENT - already gone
                logger.warning("Could not delete thumbnail %s: %s", thumb, e)


def _delete_records(db: Session, affected: list[tuple[Any, Any, str]]) -> int:
    """Remove indexed rows for deleted files, with everything keyed to their ids.

    Deleting the row is what distinguishes this from a move: there is no file to
    point at any more, so keeping the record would leave a permanently missing
    entry in every view.

    Everything hanging off the id — bookmarks, favorites, tags, campaign links —
    is removed first by :func:`purge_references`. Nothing in the schema does that
    for us: the polymorphic references carry no foreign key, and ``bookmarks``
    has one with no ``ondelete``, so deleting a bookmarked book used to fail
    outright with an IntegrityError instead of cascading.

    The derived artifacts (thumbnails, rendered pages, a custom cover) are not
    touched here. Dropping them is not transactional - a rollback cannot bring
    them back - so callers read them with :func:`_derived_of` first and drop them
    with :func:`_purge_derived_files` once the deletion has committed.
    """
    for model, record, _old in affected:
        purge_references(db, model, record.id)
        db.delete(record)
    return len(affected)


def _shelf_twins(db: Session, model: Any, record: Any) -> list[tuple[Any, Any]]:
    """The gallery rows read from a book folder for the same file as a book.

    A map, token or track in a book folder is a gallery row and a book row for
    one file (issue #1008), and the gallery row answers to the book. Deleting
    the book's file must take them too, as deleting it in the file manager does;
    left behind with no book at their path, they would answer to their shelf's
    cascade instead.
    """
    if model is not Book:
        return []
    return [
        (gallery, row)
        for gallery in _SHELF_GALLERY_MODELS
        for row in db.query(gallery).filter(
            gallery.filepath == record.filepath, gallery.source_system_id.isnot(None)
        )
    ]


def delete_record(db: Session, model: Any, record: Any, *, delete_file: bool = True) -> dict:
    """Delete one library row by id, with its references, artifacts, and file.

    The id-keyed counterpart to :func:`delete_path`, which resolves what to
    delete from a path and requires that path to still exist on disk. Duplicate
    resolution needs the other direction: the user picked a *record* — the copy
    with worse metadata, or the one whose file a rescan has already lost — and
    the row has to go whether or not the file is still there.

    ``delete_file=False`` drops the row and keeps the file, for "this is indexed
    twice, forget one" rather than "delete this download".

    The order is what keeps a failure harmless. The rows go first, inside the
    transaction, so a file that will not delete rolls them back. The file and
    its sidecars are then set aside under hidden names (see ``set_aside``) and
    deleted only once the commit holds, so a commit that fails puts them back.
    Nothing under DATA_PATH is touched until then either: a custom cover is
    user-authored, and a thumbnail or rendered page dropped for a book that
    survives would leave it blank until a rescan.
    """
    filepath = record.filepath
    record_id = record.id
    target = Path(filepath)
    if delete_file:
        assert_not_linked(target)
    companions = sidecars_for(target) if delete_file else []

    doomed = [(model, record)] + (_shelf_twins(db, model, record) if delete_file else [])
    # Read now: once the rows are deleted and committed, they cannot be.
    thumbnails = [thumb for row_model, row in doomed for thumb in _thumbnails_of(row_model, row)]
    for row_model, row in doomed:
        purge_references(db, row_model, row.id)
        db.delete(row)
    # Sent now, so a delete the database refuses fails before the file goes.
    db.flush()

    held = SetAside(target)
    removed_file = False
    if delete_file:
        try:
            held.hold(target)
            removed_file = True
        except OSError as e:
            # ENOENT means the row outlived its file, which is fine.
            if getattr(e, "errno", None) != 2:
                # Nothing is committed or purged yet, so the row survives with
                # its file, cover and thumbnails.
                db.rollback()
                raise _refused(e) from e
        for sidecar in companions:
            held.hold_quietly(sidecar)

    leftover = bool(commit_or_restore(db, held))
    _purge_derived_files(model, record_id, filepath, thumbnails)
    logger.info("Deleted record %s (%s), file removed: %s", record_id, filepath, removed_file)
    return {
        "id": record_id,
        "path": filepath,
        "file_deleted": removed_file,
        "leftover": leftover,
    }


def _refused(e: OSError, what: str = "delete") -> LibraryFSError:
    """The error for a file or folder the filesystem would not let go."""
    if getattr(e, "errno", None) == 30:  # EROFS
        return LibraryFSError(
            "The library is mounted read-only, so it cannot be modified.", code="read_only"
        )
    return LibraryFSError(f"Could not {what}: {os_reason(e)}", code="io_error")


def _derived_of(affected: list[tuple[Any, Any, str]]) -> list[tuple[Any, str, str, list[Path]]]:
    """What :func:`_purge_derived_files` needs for each row, read while it exists."""
    return [
        (model, record.id, record.filepath, _thumbnails_of(model, record))
        for model, record, _old in affected
    ]


def _purge_derived_files(model: Any, record_id: str, filepath: str, thumbnails: list[Path]) -> None:
    """Drop the derived artifacts of a row whose deletion has committed.

    Search rows went with the references inside the transaction, which is why
    the content cache is invalidated here without a session. Never raises: the
    delete has already happened, and a leftover file is not worth reporting it
    as failed.
    """
    from ..books.covers import remove_cover_files
    from ..content_cache import invalidate_book_content

    try:
        _unlink_thumbnails(thumbnails)
        if model is Book:
            invalidate_book_content(record_id, filepath)
            # A custom cover is user-authored, but it belongs to this row alone.
            remove_cover_files(record_id)
    except Exception as e:  # noqa: BLE001 - see the docstring
        logger.warning("Could not drop the derived files of %s: %s", filepath, e)


def assert_records_deletable(records: list[Any]) -> None:
    """Refuse up front when any of ``records``' files sits on a read-only mount.

    Checked before anything is deleted so a multi-record delete either removes
    every file it was asked to or none of them. A file that is already gone
    needs no write access and passes.
    """
    for record in records:
        target = Path(record.filepath)
        assert_not_linked(target)
        if target.exists():
            assert_writable(target)


@dataclass
class StagedDelete:
    """A row :func:`delete_records` removed, whose file has not followed it yet.

    Holds plain values rather than the record: once the deletion commits, the
    row is gone and the ORM object is detached, so nothing here may need a
    session to read.
    """

    model: Any
    id: str
    filepath: str
    delete_file: bool
    thumbnails: list[Path] = field(default_factory=list)


def delete_records(
    db: Session, model: Any, records: list[Any], *, delete_files: bool
) -> list[StagedDelete]:
    """Delete several rows inside the caller's transaction, leaving their files.

    :func:`delete_record` commits per record, which is right for one dropped
    duplicate but wrong for a merge: three copies merged into one must not end
    with the first deleted and the third still there. This flushes the row
    deletions and leaves the commit to the caller.

    Nothing on disk is touched here (issue #703). A commit can still fail after
    the flush - the database busy past its timeout, a full disk - and the
    rollback brings the rows back but cannot bring back a file. So the caller
    commits first and then hands the result to :func:`finish_deletes`. A file
    that fails to go after a successful commit is an orphan the next scan picks
    up again, which is a far better failure than a row pointing at nothing.

    Call :func:`assert_records_deletable` first when ``delete_files`` is set.
    """
    staged: list[StagedDelete] = []
    for record in records:
        thumbnails = _thumbnails_of(model, record)
        # The file's gallery twins go with it (see ``_shelf_twins``); their
        # thumbnails are dropped with the book's once the commit holds.
        for twin_model, twin in _shelf_twins(db, model, record) if delete_files else []:
            thumbnails += _thumbnails_of(twin_model, twin)
            purge_references(db, twin_model, twin.id)
            db.delete(twin)
        staged.append(
            StagedDelete(
                model=model,
                id=record.id,
                filepath=record.filepath,
                delete_file=delete_files,
                thumbnails=thumbnails,
            )
        )
        purge_references(db, model, record.id)
        db.delete(record)
    db.flush()
    return staged


def finish_deletes(staged: list[StagedDelete]) -> list[dict]:
    """Delete the files, sidecars and derived artifacts of committed row deletes.

    Never raises: the rows are already gone, so a file that will not delete (a
    permissions change mid-merge) is reported in its result instead.
    """
    results: list[dict] = []
    for item in staged:
        removed, error = False, None
        if item.delete_file:
            target = Path(item.filepath)
            companions = sidecars_for(target)
            try:
                target.unlink()
                removed = True
            except OSError as e:
                if getattr(e, "errno", None) != 2:  # ENOENT - already gone
                    error = f"Could not delete: {os_reason(e)}"
                    logger.warning("Could not delete %s: %s", target, e)
            for sidecar in companions:
                try:
                    sidecar.unlink()
                except OSError as e:
                    logger.warning("Could not delete sidecar %s: %s", sidecar, e)
        _purge_derived_files(item.model, item.id, item.filepath, item.thumbnails)
        results.append(
            {"id": item.id, "path": item.filepath, "file_deleted": removed, "error": error}
        )
    return results


def delete_path(db: Session, path: str, *, confirm_name: Optional[str] = None) -> dict:
    """Delete a file, or a folder and everything under it, from the library.

    Irreversible, so the guard scales with the blast radius rather than being
    uniform. A file (and its sidecars) goes on request; a folder holding nothing
    but empty descendants and markers goes on request too, since sweeping up the
    shells a reorganisation leaves behind is routine. A folder that still holds
    *content* requires ``confirm_name`` to match its name exactly — the one case
    where a mis-click could destroy a collection, and where making the user type
    the name proves they read which folder they were about to lose.

    "Empty" is deliberately recursive: a folder of empty folders holds nothing a
    user would miss, and forcing them to delete a nested shell one level at a
    time would be busywork that teaches them to click through the guard.
    """
    target = safe_join(path, must_exist=True)
    if target == library_root():
        raise LibraryFSError("The library root cannot be deleted", code="forbidden")
    if collection_of(target) is None:
        raise LibraryFSError("That path cannot be deleted", code="forbidden")
    assert_not_linked(target)
    assert_holds_no_link(target)
    assert_writable(target.parent)

    if not target.is_dir():
        return _delete_file(db, target)

    # Collection folders (`books/`, `maps/`…) are structural: the scanner expects
    # them and removing one would take the whole collection with it.
    if to_relative(target).count("/") == 0:
        raise LibraryFSError("Collection folders cannot be deleted", code="forbidden")

    if folder_has_content(target):
        expected = target.name
        if (confirm_name or "").strip() != expected:
            raise LibraryFSError(
                f"This folder is not empty. Type its name ({expected}) to confirm deletion.",
                code="confirm_required",
            )
    return _delete_folder_tree(db, target)


def _delete_file(db: Session, target: Path) -> dict:
    """Delete one file, its sidecars, and the record that indexed it.

    The rows go first, while the file is still there to read: a campaign using
    a map takes its own copy as the map's references are purged. The file is
    then set aside and deleted only once the commit holds (see ``set_aside``),
    and its thumbnails and rendered pages only after that.
    """
    affected = _records_under(db, target)
    companions = sidecars_for(target)
    derived = _derived_of(affected)
    records = _delete_records(db, affected)
    db.flush()

    held = SetAside(target)
    try:
        held.hold(target)
    except OSError as e:
        # Takes back the rows, and the campaign copies just made with theirs.
        db.rollback()
        raise _refused(e) from e
    # Sidecars only describe the file, so they follow it, logged on failure.
    for sidecar in companions:
        held.hold_quietly(sidecar)

    leftover = bool(commit_or_restore(db, held))
    for model, record_id, filepath, thumbnails in derived:
        _purge_derived_files(model, record_id, filepath, thumbnails)
    logger.info("Library delete: %s (%d record(s))", to_relative(target), records)
    return {"path": to_relative(target), "records": records, "files": 1, "leftover": leftover}


def _purge_folders(db: Session, target: Path) -> int:
    """Remove folder-tag rows for ``target`` and everything beneath it.

    ``_records_under`` only knows about path-keyed *file* rows, so deleting a
    directory used to leave its folder row behind — a folder the tags view still
    listed, and still offered as a group, for a directory that no longer existed
    (issue #445). Book folders are keyed by ``{system_id}/{category}/…`` rather
    than a disk path and are collected by the orphan sweep instead.
    """
    purge_rules(db, to_relative(target))
    folder_access.purge_rules(db, to_relative(target))

    section, rel = _folder_rel(target)
    purged = 0
    if in_book_section(target):
        # A shelf folder read into a gallery is tagged there under its whole
        # path (issue #1008); those tag rows go with it.
        for gallery_folder_model in (MapFolder, TokenFolder, AudioFolder):
            purged += (
                db.query(gallery_folder_model)
                .filter(path_at_or_under(gallery_folder_model.path, to_relative(target)))
                .delete(synchronize_session=False)
            )
    folder_model = FOLDER_MODELS.get(section)
    if folder_model is None or not rel:
        return purged
    return purged + (
        db.query(folder_model)
        .filter(path_at_or_under(folder_model.path, rel))
        .delete(synchronize_session=False)
    )


def _delete_folder_tree(db: Session, target: Path) -> dict:
    """Delete a folder and everything beneath it, with its records.

    The rows go before the tree does, but the tree is not deleted until the
    commit holds: it is renamed aside in one step (see ``set_aside``), the rows
    are committed, and only then is it removed - so a commit that fails puts it
    back whole. Every folder in it is checked for access first, since a locked
    subfolder would otherwise stop the removal half-way after the rows were
    gone. Should it stop anyway, what is left stays hidden, the result says so
    (``leftover``), and the next scan tries again.
    """
    affected = _records_under(db, target)
    files = _count_deletable_files(target)
    # Rows now, derived artifacts after the tree is actually gone. Purging first
    # would destroy thumbnails and rendered pages that a rollback cannot
    # restore, leaving books that still exist with no cover until a rescan.
    derived = _derived_of(affected)
    records = _delete_records(db, affected)
    _purge_folders(db, target)
    # A system folder takes its system with it. Left behind, the row showed as an
    # empty "0 books" shelf that no rescan cleared (issue #670). Before the
    # folder goes, so a failed delete rolls the row back along with the books.
    records += _unindex_system_row(db, target, keep_adapted=False)
    db.flush()

    held = SetAside(target)
    try:
        held.hold(target)
    except OSError as e:
        db.rollback()
        raise _refused(e, "delete folder") from e

    leftover = bool(commit_or_restore(db, held))
    for model, record_id, filepath, thumbnails in derived:
        _purge_derived_files(model, record_id, filepath, thumbnails)
    logger.info(
        "Library delete: %s and %d file(s) (%d record(s))", to_relative(target), files, records
    )
    return {"path": to_relative(target), "records": records, "files": files, "leftover": leftover}


def _count_deletable_files(target: Path) -> int:
    """How many files ``target`` holds, refusing a tree that would not delete whole.

    Deleting an entry takes write access to the folder holding it, and finding
    the entries takes read access, so every folder in the tree must be
    readable, and every one that holds anything writable too. ``target``'s own
    parent was checked by the caller. Checked before anything is deleted: found
    half-way, a locked folder would leave its contents behind after their rows
    were gone. An empty read-only folder is fine - its parent removes it.
    """

    def unreadable(e: OSError) -> None:
        raise _refused(e, "delete folder") from e

    files = 0
    # Links are not followed: one is removed as a link, so where it leads
    # needs no access (and the caller has refused folders holding one anyway).
    for root, dirs, names in os.walk(target, onerror=unreadable):
        if (dirs or names) and not os.access(root, os.W_OK | os.X_OK):
            raise LibraryFSError(
                f"Could not delete folder: {to_relative(Path(root))} cannot be written to",
                code="io_error",
            )
        files += sum(1 for name in names if os.path.isfile(os.path.join(root, name)))
    return files


def campaign_map_copies(db: Session, path: str) -> list[PlannedCopy]:
    """Which campaigns use a map at or under ``path``, and whether each keeps a copy.

    Asked by the delete dialog before anything goes, so the person deleting can
    see which campaigns' map pages will keep their map and which will fall back
    to a placeholder. Read-only. A path that no longer exists has nothing to
    copy, so it answers with an empty list rather than an error.
    """
    target = safe_join(path)
    maps = [record for model, record, _ in _records_under(db, target) if model is GenericMap]
    return plan_map_copies(db, maps)


def folder_has_content(target: Path) -> bool:
    """Whether a folder holds anything a user would miss, at any depth.

    Marker files and sidecars do not count: a marker is Grimoire's own bookkeeping,
    and a sidecar without its content is already an orphan. Nested folders are
    recursed into rather than counted, so a shell of empty shells reads as empty
    and can be swept without the typed-name guard.
    """
    known_markers = set(CONTAINER_MARKERS.values()) | {NSFW_MARKER}
    try:
        children = list(os.scandir(target))
    except OSError:
        # Unreadable is treated as "has content": refusing to sweep a folder we
        # cannot inspect is the safe direction to fail in.
        return True

    names = {c.name for c in children}
    for child in children:
        # Something a committed delete is still removing is on its way out, not
        # content. One whose delete has not committed may yet come back.
        if is_aside_name(child.name):
            if held_for_good(Path(child.path)):
                continue
            return True
        # A link is content: it is the admin's, and following it could lead
        # round a loop (issue #978).
        if child.is_symlink():
            return True
        try:
            is_dir = child.is_dir()
        except OSError:
            return True
        if is_dir:
            if folder_has_content(Path(child.path)):
                return True
            continue
        if child.name in known_markers or child.name.startswith("."):
            continue
        if is_sidecar(Path(child.path), siblings=names):
            continue
        return True
    return False


def delete_empty_folder(path: str) -> dict:
    """Remove a folder that holds nothing but markers and empty descendants.

    Kept as the narrow, DB-free primitive for the sweep-up case. Anything holding
    real content goes through ``delete_path``, which takes a session (records must
    be removed with the files) and demands the typed-name confirmation.
    """
    target = safe_join(path, must_exist=True)
    if not target.is_dir():
        raise LibraryFSError("Not a folder", code="invalid")
    if target == library_root() or collection_of(target) is None:
        raise LibraryFSError("That folder cannot be deleted", code="forbidden")
    if to_relative(target).count("/") == 0:
        raise LibraryFSError("Collection folders cannot be deleted", code="forbidden")
    assert_not_linked(target)
    assert_writable(target.parent)

    if folder_has_content(target):
        raise LibraryFSError("Folder is not empty", code="conflict")

    try:
        shutil.rmtree(target)
    except OSError as e:
        raise LibraryFSError(f"Could not delete folder: {os_reason(e)}", code="io_error") from e
    return {"path": to_relative(target)}


def _unindex_system_row(db: Session, target: Path, *, keep_adapted: bool = True) -> int:
    """Drop the ``GameSystem`` a books folder represents, once nothing is left in it.

    ``_records_under`` only knows about path-keyed *file* rows, so unindexing a
    system folder forgot its books and left the system itself behind — including
    container/special-collection rows, which own no books at all and so lost
    nothing. "Delete this folder from the database" visibly did nothing to the
    shelf the user was trying to remove, which is the reported bug.

    Conservative in the same spirit as the scanner's prune: the row goes only
    when it has no books and no child systems left. ``keep_adapted`` also keeps
    a row the user has adapted (a rename, description, or cover), which is right
    for unindexing - the folder is still there, and a rescan brings the shelf
    back - but not for deleting the folder itself, where keeping it is exactly
    the empty "0 books" shelf the user just asked to be rid of (issue #670).
    """
    system = folders.system_for_folder(db, target)
    if system is None:
        return 0
    if db.query(Book).filter_by(game_system_id=system.id).count():
        return 0
    # Books linked onto the shelf from another system: the links would go with it.
    if db.query(Book.id).filter(book_links.is_linked_here(system.id)).first():
        logger.info("Unindex: keeping system '%s' - books are linked onto it", system.name)
        return 0
    if db.query(GameSystem).filter_by(parent_id=system.id).count():
        return 0
    if keep_adapted and (system.name_is_custom or system.description or system.cover_image):
        logger.info(
            "Unindex: keeping system '%s' - it carries user metadata", system.name
        )
        return 0
    # ``campaigns.system_id`` is a real foreign key with no ``ondelete``, so a
    # campaign still pointing here would either block the delete or strand a
    # dangling reference. A system a campaign is played in is in use regardless
    # of how empty its shelf looks.
    if db.query(Campaign).filter_by(system_id=system.id).count():
        logger.info("Unindex: keeping system '%s' - a campaign references it", system.name)
        return 0
    # No books remain, but the system row itself may still be tagged or
    # favorited, and those references carry no foreign key (issue #445).
    purge_system_references(db, system.id)
    db.delete(system)
    logger.info("Unindex: removed system '%s'", system.name)
    return 1


def unindex_path(db: Session, path: str) -> dict:
    """Forget a file or folder's indexed rows, leaving the files untouched.

    The soft counterpart to :func:`delete_path`. Nothing is unlinked: only the
    rows, and everything keyed to their ids, go. A rescan walks the same library
    it always did, so anything still on disk and not excluded comes straight
    back, which is exactly the point. It exists for the two cases where the file
    is not the problem:

    * A ``.grimoireignore`` was just added and the now-excluded item should stop
      showing up without waiting for a full cleanup pass.
    * Something was deleted from the filesystem outside Grimoire and left a row
      pointing at nothing, and the user wants that one entry gone rather than a
      whole-library cleanup.

    Both of those happen on libraries that may be mounted read-only, and neither
    needs the path to still exist, so this deliberately skips the writability
    probe and the ``must_exist`` resolution that :func:`delete_path` performs.
    The path is still confined to the library root, and the same structural
    guards apply: the root and the collection folders are never unindexable,
    since forgetting one would silently empty a whole collection.
    """
    target = safe_join(path)
    if target == library_root():
        raise LibraryFSError("The library root cannot be deleted", code="forbidden")
    if collection_of(target) is None:
        raise LibraryFSError("That path cannot be deleted", code="forbidden")
    if target.is_dir() and to_relative(target).count("/") == 0:
        raise LibraryFSError("Collection folders cannot be deleted", code="forbidden")

    affected = _records_under(db, target)
    # Read now, dropped once the commit holds: a commit that fails keeps the
    # rows, and they would otherwise be left without their covers.
    derived = _derived_of(affected)
    records = _delete_records(db, affected)
    records += _unindex_system_row(db, target)
    try:
        db.commit()
    except Exception as e:
        db.rollback()
        logger.error("Saving an unindex of %s failed: %s", to_relative(target), e)
        raise LibraryFSError(
            "Removing it from the index could not be saved, so nothing changed", code="io_error"
        ) from e
    for model, record_id, filepath, thumbnails in derived:
        _purge_derived_files(model, record_id, filepath, thumbnails)
    logger.info("Library unindex: %s (%d record(s))", to_relative(target), records)
    return {"path": to_relative(target), "records": records, "files": 0}
