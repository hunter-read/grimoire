"""Request/response models for library file management."""
from typing import Annotated, Optional

from pydantic import AfterValidator, BaseModel, Field


def _encodable(value: str) -> str:
    """Refuse text no file name can be written as: a lone UTF-16 surrogate."""
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("contains an invalid character") from None
    return value


#: A library path or file name in a request.
FsText = Annotated[str, AfterValidator(_encodable)]


class BrowseEntry(BaseModel):
    """One row in a folder listing — a folder or an indexed/unindexed file."""

    name: str
    path: str
    is_dir: bool
    size: Optional[int] = None
    # Populated for indexed files only, so the UI can show what a move carries
    # with it (and warn before moving something that is not indexed).
    record_id: Optional[str] = None
    title: Optional[str] = None
    collection: Optional[str] = None
    has_thumbnail: bool = False
    is_missing: bool = False
    # Folder-only: what the folder declares about itself on disk.
    container_kind: Optional[str] = None
    nsfw: bool = False
    # Folder-only: the folder holds token-editor frames (a `.frames-container`
    # marker). Independent of container_kind — it says nothing about how the
    # children relate, only what the images in here are for.
    frames_container: bool = False
    # Folder-only: whether standard category folders belong inside this one —
    # true for a system folder under books/, false for books/ itself and for
    # containers, whose children are the system folders.
    category_host: bool = False
    # Folder-only: whether each marker would actually mean anything here, so the
    # UI offers a declaration only where the scanner will read it. Container
    # kinds need a books/ folder standing where a game system belongs; the frame
    # marker needs any folder under tokens/. Computed server-side because the
    # rules (container nesting, in particular) live with the scanner, and a
    # second copy in the client would drift from it.
    accepts_container_kind: bool = False
    accepts_frames_marker: bool = False
    # Folder-only: whether anything can be created, moved into or marked in this
    # folder. Reported per folder because a mount can start anywhere in the
    # library, so its parent's answer need not be its own.
    writable: Optional[bool] = None
    # Capped at CHILD_COUNT_CAP; None when the folder could not be read.
    child_count: Optional[int] = None
    # The name on disk is not valid UTF-8 (issue #547), so `name` and `path`
    # carry a U+FFFD placeholder for each bad byte. The placeholder path does
    # not exist, so the UI offers no actions on the entry and explains why.
    unreadable_name: bool = False
    # A symbolic link (issue #978), or anything inside a linked folder. Grimoire
    # reads through links and never writes through one, so the UI offers no
    # move, rename, delete or upload on these.
    linked: bool = False
    # The entry is itself a link: where it points, as the link spells it, and
    # whether that target is missing - most often a host path that is not
    # mounted into the container, which a Docker install cannot see.
    link_target: Optional[str] = None
    broken_link: bool = False


class BrowseResponse(BaseModel):
    path: str
    parent: Optional[str] = None
    writable: bool
    # The folder being browsed is a link, or inside a linked folder: read-only
    # in Grimoire whatever the filesystem allows (see `BrowseEntry.linked`).
    linked: bool = False
    # Whether standard category folders belong directly inside the folder being
    # browsed — the same question `BrowseEntry.category_host` answers about a
    # child row, asked about the folder itself. The UI needs both: the scaffold
    # action is offered on a system folder's row *and* on the empty space of a
    # pane already anchored inside it, which has no row to click.
    category_host: bool = False
    # Whether a folder created *inside* the one being browsed could declare a
    # container kind or a frame marker — the pane toolbar's "new folder" acts on
    # this folder and has no row to read the flags off. Asked about the children
    # rather than the folder itself, which is what a new child would be.
    children_accept_container_kind: bool = False
    children_accept_frames_marker: bool = False
    entries: list[BrowseEntry]
    # How many entries the folder really holds, and whether `entries` is a
    # prefix of them — so the UI can say "showing 2000 of 48,213" rather than
    # quietly presenting a partial folder as complete.
    total: int = 0
    truncated: bool = False
    # {kind: path} for one-of-a-kind collections that already exist, so the UI
    # can offer only the kinds still available.
    singletons_taken: dict[str, str] = Field(default_factory=dict)


class MoveRequest(BaseModel):
    sources: list[FsText] = Field(..., min_length=1)
    destination: FsText
    # "skip" reports the collision and leaves the file; "rename" lands it under a
    # suffixed name. Never overwrites.
    on_conflict: str = Field("skip", pattern="^(skip|rename)$")


class MoveResponse(BaseModel):
    moved: list[dict]
    skipped: list[dict]
    count: int


class RenameRequest(BaseModel):
    path: FsText
    new_name: FsText = Field(..., min_length=1, max_length=255)


class RenameResponse(BaseModel):
    """Where the item ended up, and how many records followed it."""

    from_: str = Field(..., alias="from")
    to: str
    records: int

    model_config = {"populate_by_name": True}


class FolderResponse(BaseModel):
    """A folder's location and what it declares about itself on disk."""

    path: str
    name: Optional[str] = None
    container_kind: str = ""
    nsfw: bool = False
    frames_container: bool = False
    markers: list[str] = Field(default_factory=list)


class CreateFolderRequest(BaseModel):
    parent: FsText
    name: FsText = Field(..., min_length=1, max_length=255)
    container_kind: str = ""
    nsfw: bool = False
    frames_container: bool = False


class MarkersRequest(BaseModel):
    path: FsText
    container_kind: Optional[str] = None
    nsfw: Optional[bool] = None
    # Independent of container_kind rather than a seventh kind: it describes
    # what the images in a tokens/ folder are for, not how a books/ folder's
    # children relate to each other. `None` leaves it untouched.
    frames_container: Optional[bool] = None


class DeleteFolderRequest(BaseModel):
    path: FsText
    # Required only when the folder still holds content: the API refuses the
    # delete with `confirm_required` until this matches the folder's own name.
    confirm_name: Optional[FsText] = None


class DeleteRequest(BaseModel):
    """A file or folder to remove, with the typed-name guard for full folders."""

    path: FsText
    confirm_name: Optional[FsText] = None
    # False (the default) is the *soft* delete: the indexed rows go, the files
    # stay, and a rescan brings back anything still present and not excluded.
    # The safer of the two is the default deliberately: the destructive one is
    # opted into, never fallen into by omitting a field.
    delete_files: bool = False


class DeleteResponse(BaseModel):
    """What the delete actually removed, for the confirmation message."""

    path: str
    records: int = 0
    files: int = 0
    # Whether files were unlinked, so the UI can word its confirmation for what
    # happened rather than for what was asked. A soft delete reports False and
    # `files: 0` even though it removed rows.
    files_deleted: bool = True
    # True when a permanent delete was saved but part of what it removed from
    # disk would not go (a folder locked part-way down). That part stays under
    # a hidden name, out of every scan, and the next scan tries again.
    leftover: bool = False


class FolderContentsResponse(BaseModel):
    """Whether a folder holds anything, so the UI knows which guard to show."""

    path: str
    has_content: bool
    name: str


class CampaignMapCopyOut(BaseModel):
    """One campaign using a map that a delete would take out of the library.

    ``outcome`` is ``copy`` when the campaign keeps its own copy; otherwise why
    not (``too_large``, ``uploads_disabled``, ``not_image``, ``file_missing``),
    in which case its map pages show a placeholder with Replace map.
    """

    campaign_id: str
    campaign_name: str
    map_id: str
    map_name: str
    outcome: str


class CampaignMapCopiesResponse(BaseModel):
    campaigns: list[CampaignMapCopyOut]


class ScaffoldRequest(BaseModel):
    path: FsText


class UploadResponse(BaseModel):
    """Where an uploaded file landed. `name` may differ from what was sent when
    the conflict policy suffixed it. `record_id`, `record_type` and `replaced`
    are set when `on_conflict=replace` overwrote an indexed file, which keeps
    its id. `record_type` is `book`, `map`, `token`, `audio` or `model`."""

    path: str
    name: str
    size: int
    record_id: Optional[str] = None
    record_type: Optional[str] = None
    replaced: bool = False


class ScaffoldResponse(BaseModel):
    """Which category folders were made, and which were already there."""

    path: str
    created: list[str]
    existing: list[str]
