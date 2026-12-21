"""Request and response models for duplicate resolution."""
from typing import Any, Literal, Optional, Union

from pydantic import BaseModel, Field

from .._variant_schemas import VariantEntry, VariantMain

# The four collections that can hold duplicates of each other. A map can never
# be a variant of a book, so every request names exactly one of these and the
# handler resolves it to a single model.
ResourceType = Literal["book", "map", "token", "audio", "model"]


class LinkChild(BaseModel):
    """One item to file under a parent, with the label the picker will show."""

    id: str
    # Validated against models.variants.VARIANT_KINDS by the service, not here,
    # so the error message can list the accepted values.
    kind: str
    label: str = ""


class LinkRequest(BaseModel):
    resource_type: ResourceType
    parent_id: str
    # Capped for the same reason bulk updates are: one request should not be
    # able to restructure an entire library.
    children: list[LinkChild] = Field(..., min_length=1, max_length=20)
    # How the parent names itself in the picker (issue #556). None leaves it
    # as it is; an empty kind and label mean "Main version".
    parent_kind: Optional[str] = None
    parent_label: Optional[str] = None


class DescribeRequest(BaseModel):
    """Rename one family member in the picker, from either end.

    For a variant this is the kind/label a link set. For a main version it is
    what replaces "Main version"; an empty kind and label restore that.
    """

    resource_type: ResourceType
    id: str
    kind: str = ""
    label: str = ""


class DescribeResult(BaseModel):
    id: str
    kind: str
    label: str


class PromoteRequest(BaseModel):
    """Hand an existing family a different main version.

    ``kind``/``label`` describe the *old* parent once it becomes a variant —
    the copy being demoted is the one that now needs describing.
    """

    resource_type: ResourceType
    new_parent_id: str
    old_parent_id: str
    kind: str = "other"
    label: str = ""


class PromoteResult(BaseModel):
    new_parent_id: str
    moved: int = 0


class LinkResult(BaseModel):
    """Per-item outcome, mirroring the bulk-update contract.

    A bad id in a batch skips that one item rather than failing the request, so
    the user keeps the links that were valid.
    """

    parent_id: str
    linked: list[str]
    errors: list[dict] = []


class UnlinkRequest(BaseModel):
    resource_type: ResourceType
    # Either specific children, or every child of a parent.
    ids: list[str] = []
    parent_id: Optional[str] = None


class UnlinkResult(BaseModel):
    unlinked: list[str]


class MergeMetadataRequest(BaseModel):
    resource_type: ResourceType
    source_id: str
    target_id: str
    # Explicit rather than "everything": copying blindly is how you lose the
    # good record's title to the bad one's.
    fields: list[str] = Field(..., min_length=1)
    # False fills only fields that are empty on the target.
    overwrite: bool = False


class MergeMetadataResult(BaseModel):
    updated: list[str]
    skipped: list[str]


class DeleteItemRequest(BaseModel):
    """``reparent_to`` is required when the item being deleted has variants.

    Empty string means "promote them all to standalone entries"; an id names
    which variant inherits the others. Both are explicit so deleting a parent can
    never silently hide its children.
    """

    delete_file: bool = True
    reparent_to: Optional[str] = None


class DeleteItemResult(BaseModel):
    id: str
    path: str
    file_deleted: bool
    # The record is gone but its file would not go all the way; it stays under
    # a hidden name until the next scan tries again.
    leftover: bool = False
    reparented: int = 0


class CompareItem(BaseModel):
    """One side of a side-by-side comparison."""

    id: str
    filename: str
    relative_path: str
    file_size: int
    content_hash: Optional[str] = None
    has_thumbnail: bool = False
    is_missing: bool = False
    created_at: Optional[str] = None
    title: Optional[str] = None
    page_count: Optional[int] = None
    mime_type: Optional[str] = None
    game_system_id: Optional[str] = None
    game_system_name: Optional[str] = None
    description: Optional[str] = None
    tags: list[str] = []
    # What the filesystem cannot tell you and the decision usually turns on:
    # how much user work is attached to this copy.
    reference_counts: dict[str, int] = {}
    variant_parent_id: Optional[str] = None
    variant_kind: str = ""
    variant_label: str = ""
    variants: list[VariantEntry] = []
    # The scan's filename-based guess at what this copy is relative to the
    # other one (gridless, printer-friendly, ...), so the form can be
    # pre-filled for both sides. Only filled for a two-way compare, since the
    # guess is relational. "other" means nothing told the two apart.
    suggested_kind: str = ""
    suggested_label: str = ""
    # The family this copy already belongs to, when it is itself a variant.
    # Named rather than left as a bare id because the compare view has to offer
    # the user a way *out* of that dead end, and "promote its main version
    # instead" is unactionable if the UI cannot say which item that is.
    variant_main: Optional[VariantMain] = None


class CompareDifference(BaseModel):
    field: str
    values: list[Optional[str]]
    same: bool


class CompareResult(BaseModel):
    resource_type: ResourceType
    items: list[CompareItem]
    differences: list[CompareDifference]
    # What the copy-metadata picker may offer. Declared here so the response
    # model does not strip it: left out, the panel never had fields to show.
    mergeable_fields: list[str] = []
    # How far a synced page-flip can go before one side runs out.
    page_count_min: int = 0
    suggested_parent_id: Optional[str] = None


class ScanRequest(BaseModel):
    """Which collections to scan, and how hard to look.

    Empty ``resource_types`` means all four. ``accuracy`` trades certainty for
    reach: ``exact`` finds only byte-identical files and never a false positive,
    while the looser levels take longer and return matches that need judging.
    """

    resource_types: list[ResourceType] = []
    accuracy: Literal["exact", "high", "medium", "low"] = "medium"


class ScanStatus(BaseModel):
    running: bool = False
    phase: Optional[str] = None
    accuracy: Optional[str] = None
    resource_type: Optional[str] = None
    scanned: int = 0
    total: int = 0
    groups_found: int = 0
    scan_id: Optional[str] = None
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    # Last time the running scan touched its status; how the client and
    # /cancel-scan tell a slow scan from an abandoned one.
    heartbeat: Optional[str] = None
    error: Optional[str] = None


class ScanTriggerResult(BaseModel):
    status: str


class GroupMember(BaseModel):
    """One candidate inside a group, with everything the review row shows."""

    id: str
    filename: str
    relative_path: str
    file_size: int = 0
    title: Optional[str] = None
    page_count: Optional[int] = None
    has_thumbnail: bool = False
    is_missing: bool = False
    game_system_name: Optional[str] = None
    content_hash: Optional[str] = None
    suggested_kind: str = "other"
    suggested_label: str = ""
    reference_counts: dict[str, int] = {}


class CompareResponse(BaseModel):
    """The side-by-side payload: two-to-four items, their diff, and what can be copied."""

    resource_type: str
    items: list[dict] = []
    differences: list[dict] = []
    mergeable_fields: list[str] = []
    page_count_min: int = 0
    suggested_parent_id: Optional[str] = None


class GroupEdge(BaseModel):
    """One pairwise match inside a group — the unit review actually works in."""

    a: str
    b: str
    reason: str = ""
    score: float = 0.0


class DuplicateGroupOut(BaseModel):
    id: str
    resource_type: str
    confidence: float
    reasons: list[str] = []
    reason_text: str = ""
    suggested_parent_id: Optional[str] = None
    members: list[GroupMember] = []
    edges: list[GroupEdge] = []


class GroupListResponse(BaseModel):
    """A page of candidate groups from the most recent completed scan."""

    scan_id: Optional[str] = None
    # Open groups walked to fill this page - not a count of the whole table.
    # See the note in detection.list_groups: a table-wide total would mean
    # hydrating every group on every request.
    total: int = 0
    groups: list[DuplicateGroupOut] = []


# The most items one dismissal names. Every pair among them is recorded, so
# the work grows with the square: 500 is about 125,000 pairs.
MAX_DISMISS_MEMBERS = 500


class DismissRequest(BaseModel):
    resource_type: ResourceType
    member_ids: list[str] = Field(..., min_length=2, max_length=MAX_DISMISS_MEMBERS)
    note: str = Field("", max_length=2000)


class DismissalOut(BaseModel):
    id: str
    resource_type: str
    member_ids: list[str] = []
    note: str = ""
    created_at: Optional[str] = None
    member_names: list[str] = []


class DismissalListResponse(BaseModel):
    dismissals: list[DismissalOut] = []


class MergeRequest(BaseModel):
    """Merge copies into one (issue #589).

    ``keep_id`` may be omitted on a dry run only: the suggested keeper is then
    chosen from ``merge_ids``, so a dialog opens on the recommendation in one
    request. A real merge always names the copy it keeps.
    """

    resource_type: ResourceType
    keep_id: Optional[str] = None
    merge_ids: list[str] = Field(..., min_length=1, max_length=20)
    # "fill-empty" copies a value only where the keeper is blank; "none" copies
    # nothing; a list copies those fields, overwriting, as merge-metadata does.
    # Tags are unioned regardless: their links move with the other references.
    fields: Union[Literal["fill-empty", "none"], list[str]] = "fill-empty"
    delete_files: bool = False
    dry_run: bool = False


class MergeItem(BaseModel):
    """One copy involved in a merge, as it stood before anything moved."""

    id: str
    title: Optional[str] = None
    filename: str
    relative_path: str
    file_size: int = 0
    page_count: Optional[int] = None
    is_missing: bool = False
    has_thumbnail: bool = False
    created_at: Optional[str] = None
    variant_parent_id: Optional[str] = None
    variant_count: int = 0
    reference_counts: dict[str, int] = {}


class MergeFieldChange(BaseModel):
    field: str
    from_id: str
    value: Any = None


class ReferenceTally(BaseModel):
    """Rows moved to the keeper, and rows dropped because it already had them."""

    moved: int = 0
    deduplicated: int = 0


class MergeFile(BaseModel):
    id: str
    path: str
    # Whether the merge deletes (or, on a dry run, would delete) this file.
    delete: bool = False
    file_deleted: bool = False
    error: Optional[str] = None


class MergeWarning(BaseModel):
    """Something the user should know before confirming.

    ``page_mismatch``: bookmarks moving onto a copy with a different page count,
    which may no longer land on the same content. ``keep_missing``: the kept
    copy's file is missing. ``read_only``: the files cannot be deleted.
    """

    code: str
    id: Optional[str] = None
    count: Optional[int] = None
    pages: Optional[int] = None
    keep_pages: Optional[int] = None
    out_of_range: Optional[int] = None


class MergeResult(BaseModel):
    resource_type: ResourceType
    keep_id: str
    merge_ids: list[str]
    suggested_keep_id: Optional[str] = None
    dry_run: bool = False
    # The keeper first, then the merged copies in request order.
    items: list[MergeItem] = []
    fields: list[MergeFieldChange] = []
    tags_added: list[str] = []
    references: dict[str, ReferenceTally] = {}
    variants_reparented: int = 0
    keeper_promoted: bool = False
    files: list[MergeFile] = []
    warnings: list[MergeWarning] = []


class MergeBatchEntry(BaseModel):
    resource_type: ResourceType
    keep_id: str
    merge_ids: list[str] = Field(..., min_length=1, max_length=20)


class MergeBatchRequest(BaseModel):
    """Several independent merges behind one confirmation.

    Each merge commits on its own, mirroring the bulk-update contract: one
    group that cannot merge should not cost the user the others.
    """

    merges: list[MergeBatchEntry] = Field(..., min_length=1, max_length=200)
    fields: Union[Literal["fill-empty", "none"], list[str]] = "fill-empty"
    delete_files: bool = False
    dry_run: bool = False


class MergeBatchOutcome(BaseModel):
    keep_id: str
    ok: bool
    detail: str = ""
    result: Optional[MergeResult] = None


class MergeBatchResult(BaseModel):
    results: list[MergeBatchOutcome] = []
    merged: int = 0
    failed: int = 0
