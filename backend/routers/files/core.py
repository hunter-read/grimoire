"""Admin-only structural file management for the library (issue #302).

Handlers stay thin: every filesystem decision, path guard, and DB relink lives in
the ``services/library_fs`` package, so the same primitive can back the bulk browser, the
per-item affordances, and (later) the automated reorganisation of issue #53
without three implementations drifting apart.

The one thing handled here rather than there is the error mapping — the service
raises ``LibraryFSError`` carrying a code, and this module turns it into the
right HTTP status so the UI can distinguish "already exists" from "read-only
mount" without parsing prose.
"""
import os
from pathlib import Path
from typing import Any, Optional

from fastapi import BackgroundTasks, Depends, File, Form, HTTPException, Query, UploadFile
from sqlalchemy.orm import Session

from ... import library_links
from ...auth import CurrentUser, require_admin
from ...config import get_db, logger
from ...filenames import display_name, is_undecodable
from ...indexer.constants import SINGLETON_CONTAINER_KINDS
from ...services import library_fs as fs
from .._browse import MAX_OFFSET
from .replace import replace_file
from ._schemas import (
    BrowseEntry,
    BrowseResponse,
    CreateFolderRequest,
    DeleteFolderRequest,
    DeleteRequest,
    MarkersRequest,
    MoveRequest,
    MoveResponse,
    RenameRequest,
    ScaffoldRequest,
)

# Hard ceiling on entries returned for one folder. Well past any hand-curated
# shelf, but small enough that the response stays a few hundred KB and the
# client stays responsive on a folder holding tens of thousands of files.
MAX_ENTRIES = 2000

# Ceiling on a single uploaded file. Generous enough for a scanned rulebook or a
# map pack, low enough that a runaway or malicious upload cannot fill the volume
# in one request.
MAX_UPLOAD_BYTES = 8 * 1024 * 1024 * 1024

# Counting a folder's children is capped: the row only needs to convey scale, and
# an exact count of a 40,000-file folder costs a full directory walk per row.
CHILD_COUNT_CAP = 1000

# LibraryFSError codes → HTTP status. Anything unmapped is a 400.
_STATUS = {
    "forbidden": 403,
    "not_found": 404,
    "conflict": 409,
    "read_only": 409,
    "too_large": 413,
    "io_error": 500,
    "noop": 400,
    "invalid": 400,
    # The folder still holds content and the typed-name confirmation was absent
    # or wrong. 428 rather than 400: the request is well-formed, it is the
    # precondition that is unmet, and the UI keys its confirm prompt off this.
    "confirm_required": 428,
}


def _http(e: fs.LibraryFSError) -> HTTPException:
    return HTTPException(status_code=_STATUS.get(e.code, 400), detail=e.message)


def browse(
    path: str = "",
    limit: int = Query(MAX_ENTRIES, le=MAX_OFFSET),
    _: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """List one library folder, merged with what Grimoire knows about its files.

    The listing is deliberately DB-aware rather than a raw directory read: the
    point of managing files *inside* Grimoire is seeing which entries are indexed
    records carrying tags and progress, and which are loose files the scanner
    ignored. A pure filesystem listing would make those indistinguishable.

    Bounded on purpose. A single folder can hold tens of thousands of files, and
    an unbounded listing would serialise all of them, ship them, and hand the
    browser a list it cannot usefully render. ``limit`` caps the entries returned
    and ``total`` reports the true count, so the UI can say what it is hiding
    rather than silently showing a partial folder.
    """
    try:
        target = fs.safe_join(path, must_exist=True) if path else fs.library_root()
    except fs.LibraryFSError as e:
        raise _http(e) from e
    if not target.is_dir():
        raise HTTPException(status_code=400, detail="Not a folder")

    limit = max(1, min(limit, MAX_ENTRIES))
    section = fs.collection_of(target)
    model = fs.COLLECTIONS.get(section) if section else None
    # The collection a record in this folder is reported as. An armory book is a
    # book row like any other, so it is reported (and edited) as one.
    record_collection = "books" if section in fs.BOOK_SECTIONS else section
    # Whether a *child* of this folder could host category folders, resolved once
    # for the whole listing rather than re-walking each row's ancestors: the
    # chain above every child is identical, so the per-row question reduces to
    # "and is this child itself a container?". On a folder holding thousands of
    # entries that is the difference between one ancestor walk and thousands.
    children_may_host = section in fs.BOOK_SECTIONS and fs.holds_system_folders(target)
    # A child may declare a container kind exactly when a *system* folder is
    # what belongs in its place — the same question, so it reuses the same
    # single ancestor walk rather than re-deriving the chain per row. A child of
    # `books/` qualifies; a child of a system folder is a category and does not.
    children_may_contain = children_may_host
    # The frame marker has no depth rule — the token-frame walk finds one at any
    # depth under `tokens/` — so every folder in the token tree qualifies.
    children_may_frame = section == "tokens"

    root = fs.library_root()
    # One lstat per path segment, asked once for the whole listing: everything
    # in a linked folder is linked too.
    folder_linked = target != root and library_links.first_link(target, root) is not None

    entries: list[BrowseEntry] = []
    try:
        children = sorted(os.scandir(target), key=lambda e: (not _is_dir(e), e.name.lower()))
    except OSError as e:
        logger.warning("Could not read library folder %s: %s", target, e)
        raise HTTPException(status_code=500, detail="Could not read that folder") from e

    # Sidecars are metadata *about* content, not content: showing a book's
    # .opf/.nfo/.grimoire.yaml and exported cover would triple the size of a
    # folder listing with files the user never put there and cannot usefully
    # act on. They still move with their book - see ``fs.sidecars_for``.
    names = {c.name for c in children}
    visible = [
        c
        for c in children
        if not c.name.startswith(".")
        and (_is_dir(c) or not fs.is_sidecar(Path(c.path), siblings=names))
    ]
    total = len(visible)
    children = visible[:limit]

    # One query for the whole page rather than one per file. Matched on exact
    # filepaths — the previous prefix match pulled in every *descendant* row too,
    # so opening a system folder loaded records for its entire subtree.
    records: dict = {}
    if model is not None:
        # A path that is not UTF-8 cannot be bound into a query, and the
        # scanner never stores one, so there is no row to find for it anyway.
        wanted = [c.path for c in children if not _is_dir(c) and not is_undecodable(c.path)]
        if wanted:
            for row in db.query(model).filter(model.filepath.in_(wanted)).all():
                records[row.filepath] = row

    for child in children:
        child_path = Path(child.path)
        if is_undecodable(child.name):
            entries.append(_unreadable_entry(child, child_path))
            continue
        link = _link_fields(child, folder_linked)
        if _is_dir(child):
            markers = fs.read_folder_markers(child_path)
            # A books/<system> (or armory/<system>) folder maps to a GameSystem
            # row, which carries editable metadata (description, genres, cover).
            # Surfacing it lets a system folder offer the same "edit metadata"
            # action a file does.
            system = fs.system_for_folder(db, child_path)
            entries.append(
                BrowseEntry(
                    name=child.name,
                    path=fs.to_relative(child_path),
                    is_dir=True,
                    container_kind=markers["container_kind"] or None,
                    nsfw=markers["nsfw"],
                    frames_container=markers["frames_container"],
                    # A container's children are systems, so they host
                    # categories; the container itself does not.
                    category_host=children_may_host and not markers["container_kind"],
                    accepts_container_kind=children_may_contain,
                    accepts_frames_marker=children_may_frame,
                    writable=not link["linked"] and _can_write_in(child_path),
                    child_count=_child_count(child_path),
                    record_id=getattr(system, "id", None),
                    title=getattr(system, "name", None),
                    collection="system" if system is not None else None,
                    **link,
                )
            )
            continue

        record = records.get(child.path)
        try:
            size = child.stat().st_size
        except OSError:
            size = None
        entries.append(
            BrowseEntry(
                name=child.name,
                path=fs.to_relative(child_path),
                is_dir=False,
                size=size,
                record_id=getattr(record, "id", None),
                title=getattr(record, "title", None),
                collection=record_collection if record is not None else None,
                has_thumbnail=bool(getattr(record, "has_thumbnail", False)),
                is_missing=bool(getattr(record, "is_missing", False)),
                **link,
            )
        )

    parent = (
        None if target == root else fs.to_relative(target.parent) if target.parent != root else ""
    )
    # Which one-of-a-kind collections are already claimed, and by whom. The UI
    # uses this to drop those options rather than offering a choice the API
    # would then refuse.
    taken = {
        kind: claimed
        for kind in SINGLETON_CONTAINER_KINDS
        if (claimed := fs.find_singleton_container(kind)) is not None
    }
    return BrowseResponse(
        path="" if target == root else fs.to_relative(target),
        parent=parent,
        writable=not folder_linked and _can_write_in(target),
        linked=folder_linked,
        # Asked about the browsed folder itself, so the UI can offer the
        # scaffold action from a pane already anchored inside a system folder —
        # where there is no row for it to hang off. Only meaningful in the books
        # tree; `is_category_host` returns False everywhere else.
        category_host=fs.is_category_host(target),
        children_accept_container_kind=children_may_contain,
        children_accept_frames_marker=children_may_frame,
        entries=entries,
        total=total,
        truncated=total > len(entries),
        singletons_taken=taken,
    )


def _can_write_in(folder: Path) -> bool:
    return os.access(folder, os.W_OK | os.X_OK)


def _is_dir(child: os.DirEntry) -> bool:
    """Whether ``child`` is a folder, following a link. A link that leads back
    to itself (or can't be followed for any other reason) lists as a file, as a
    broken link does."""
    try:
        return child.is_dir()
    except OSError:
        return False


def _link_fields(child: os.DirEntry, folder_linked: bool) -> dict[str, Any]:
    """A row's link flags (issue #978). Free for an entry that is not a link.

    ``is_symlink`` comes from the directory listing itself; only an actual link
    costs a ``readlink`` and a ``stat``, to say where it points and whether
    anything is there. A broken link to a folder lists as a file - that is what
    a host folder not mounted into the container looks like from inside it.
    """
    if not child.is_symlink():
        return {"linked": folder_linked}
    try:
        target: Optional[str] = os.fsdecode(os.readlink(child.path))
    except OSError:
        target = None
    if target is not None and is_undecodable(target):
        target = display_name(target)
    return {
        "linked": True,
        "link_target": target,
        "broken_link": not os.path.exists(child.path),
    }


def _unreadable_entry(child: os.DirEntry, child_path: Path) -> BrowseEntry:
    """The row for an entry whose name is not valid UTF-8 (issue #547).

    The real name cannot be put in a JSON response, so the name and path show a
    placeholder for each bad byte instead. Nothing is looked up for it: the
    scanner skips such entries, so there is no record, system, or marker to read.
    """
    is_dir = _is_dir(child)
    size = None
    if not is_dir:
        try:
            size = child.stat().st_size
        except OSError:
            size = None
    return BrowseEntry(
        name=display_name(child.name),
        path=display_name(fs.to_relative(child_path)),
        is_dir=is_dir,
        size=size,
        child_count=_child_count(child_path) if is_dir else None,
        unreadable_name=True,
    )


def _child_count(path: Path) -> Optional[int]:
    """Roughly how many children a folder has, for the row's trailing count.

    Stops counting at ``CHILD_COUNT_CAP``. This runs once per folder in a
    listing, so on a network mount the difference between "peek at a few entries"
    and "walk 40,000 of them" is the difference between a listing that returns
    promptly and one that appears to hang. The UI only needs to distinguish
    empty / small / large, and shows a "+" past the cap.

    Returns None when the folder cannot be read, which the UI renders as no count
    rather than a misleading zero.
    """
    try:
        with os.scandir(path) as it:
            n = 0
            for entry in it:
                if entry.name.startswith("."):
                    continue
                n += 1
                if n >= CHILD_COUNT_CAP:
                    break
            return n
    except OSError:
        return None


def move_files(
    req: MoveRequest,
    _: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Move files/folders into a destination folder, relinking their records."""
    try:
        result = fs.move_paths(db, req.sources, req.destination, on_conflict=req.on_conflict)
    except fs.LibraryFSError as e:
        raise _http(e) from e
    logger.info(
        "Library move: %d item(s) -> %s (%d skipped)",
        result.count,
        req.destination,
        len(result.skipped),
    )
    return MoveResponse(moved=result.moved, skipped=result.skipped, count=result.count)


def rename_file(
    req: RenameRequest,
    _: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Rename a file or folder on disk, relinking every record beneath it."""
    try:
        result = fs.rename_path(db, req.path, req.new_name)
    except fs.LibraryFSError as e:
        raise _http(e) from e
    logger.info("Library rename: %s -> %s", result["from"], result["to"])
    return result


def create_folder(
    req: CreateFolderRequest,
    _: CurrentUser = Depends(require_admin),
):
    """Create a folder, writing container/NSFW marker files when asked."""
    try:
        return fs.create_folder(
            req.parent,
            req.name,
            container_kind=req.container_kind,
            nsfw=req.nsfw,
            frames_container=req.frames_container,
        )
    except fs.LibraryFSError as e:
        raise _http(e) from e


def update_markers(
    req: MarkersRequest,
    _: CurrentUser = Depends(require_admin),
):
    """Set or clear a folder's container-kind, NSFW, and frame markers."""
    try:
        return fs.set_folder_markers(
            req.path,
            container_kind=req.container_kind,
            nsfw=req.nsfw,
            frames_container=req.frames_container,
        )
    except fs.LibraryFSError as e:
        raise _http(e) from e


def delete_folder(
    req: DeleteFolderRequest,
    _: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Delete a folder, and everything under it when confirmed by name.

    A folder holding nothing but markers and empty descendants goes on request —
    sweeping up after a reorganisation is routine. One still holding content is
    refused with ``confirm_required`` until ``confirm_name`` matches the folder's
    own name, which is the only guard standing between a mis-click and a
    collection.
    """
    try:
        return fs.delete_path(db, req.path, confirm_name=req.confirm_name)
    except fs.LibraryFSError as e:
        raise _http(e) from e


def delete_entry(
    req: DeleteRequest,
    _: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Remove a file or folder from the library, from the index or from disk.

    Two operations behind one route, chosen by ``delete_files``, because they are
    the same decision made at the same moment: the user wants this gone, and the
    only question is how far "gone" reaches.

    The default, ``delete_files=False``, is a **soft** delete: the indexed rows
    and everything keyed to them go, the files stay, and the next rescan re-adds
    whatever is still on disk and not excluded. That makes it the right tool
    after adding a ``.grimoireignore``, or for clearing one row whose file was
    removed outside Grimoire, without a full cleanup pass. It also works on a
    read-only library, where nothing can be unlinked anyway.

    ``delete_files=True`` is the irreversible one: the file is unlinked, not
    moved to a trash folder, and the row goes with the tags, favorites,
    bookmarks, progress, and campaign links keyed to its id. The UI confirms
    before calling this; the typed-name guard on non-empty folders is enforced
    here regardless of what the UI did.
    """
    try:
        if not req.delete_files:
            return {**fs.unindex_path(db, req.path), "files_deleted": False}
        result = fs.delete_path(db, req.path, confirm_name=req.confirm_name)
        return {**result, "files_deleted": True}
    except fs.LibraryFSError as e:
        raise _http(e) from e


def folder_contents(
    path: str,
    _: CurrentUser = Depends(require_admin),
):
    """Whether a folder holds content, so the UI can pick the right guard.

    Asked before opening the delete dialog: an empty folder gets a plain
    confirmation, a full one gets the type-the-name prompt. Answering this
    server-side keeps one definition of "empty" — the browse listing hides
    sidecars and marker files, so a UI counting rows would disagree with the
    check the delete itself performs.
    """
    try:
        target = fs.safe_join(path, must_exist=True)
    except fs.LibraryFSError as e:
        raise _http(e) from e
    if not target.is_dir():
        raise HTTPException(status_code=400, detail="Not a folder")
    return {
        "path": fs.to_relative(target),
        "name": target.name,
        "has_content": fs.folder_has_content(target),
    }


def campaign_map_copies(
    path: str,
    _: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Campaigns using a map at or under ``path``, and whether each keeps a copy.

    The delete dialog lists these before confirming, since a delete through the
    app copies each such map into the campaigns that use it as far as their
    upload limits allow (issue #578).
    """
    try:
        plan = fs.campaign_map_copies(db, path)
    except fs.LibraryFSError as e:
        raise _http(e) from e
    return {
        "campaigns": [
            {
                "campaign_id": item.campaign_id,
                "campaign_name": item.campaign_name,
                "map_id": item.map_id,
                "map_name": item.map_name,
                "outcome": item.outcome,
            }
            for item in plan
        ]
    }


def scaffold_categories(
    req: ScaffoldRequest,
    _: CurrentUser = Depends(require_admin),
):
    """Create the standard category folders inside a system folder."""
    try:
        return fs.scaffold_categories(req.path)
    except fs.LibraryFSError as e:
        raise _http(e) from e


# How a name clash is resolved on upload. ``replace`` is the only one that
# overwrites, and only a file Grimoire indexes (issues #497, #870).
UPLOAD_CONFLICT_POLICIES = ("rename", "skip", "replace")


def upload_file(
    background_tasks: BackgroundTasks,
    destination: str = Form(...),
    relative_dir: str = Form(""),
    on_conflict: str = Form("rename"),
    file: UploadFile = File(...),
    _: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Upload one file into a library folder.

    Deliberately **one file per request**. A single multi-file request would make
    the whole batch succeed or fail together, and a 200-file import that dies on
    file 40 would leave the user with no idea which 39 landed. Per-file requests
    let the client report progress as each one completes and retry only the ones
    that failed.

    ``relative_dir`` carries the sub-path from a folder upload so the dropped
    structure is recreated; it is validated against the library root like any
    other path. The default conflict policy is ``rename`` rather than ``skip``:
    an upload is an explicit "add this", so landing it under a suffixed name is
    friendlier than discarding it — and it still never overwrites.

    ``replace`` is the exception: it overwrites an indexed file - a book, map,
    token, audio file or 3D model - and keeps its record; see ``replace.py``.
    """
    try:
        if on_conflict not in UPLOAD_CONFLICT_POLICIES:
            raise HTTPException(
                status_code=400,
                detail=f"on_conflict must be one of: {', '.join(UPLOAD_CONFLICT_POLICIES)}",
            )
        if on_conflict == "replace":
            return replace_file(
                db, background_tasks, destination, relative_dir, file, MAX_UPLOAD_BYTES
            )
        return fs.save_upload(
            destination,
            file.filename or "",
            file.file,
            relative_dir=relative_dir,
            on_conflict=on_conflict,
            max_bytes=MAX_UPLOAD_BYTES,
        )
    except fs.LibraryFSError as e:
        raise _http(e) from e
    finally:
        file.file.close()
