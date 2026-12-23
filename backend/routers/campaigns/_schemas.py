"""Pydantic request schemas for the campaigns package."""

import re
from typing import Annotated, List, Literal, Optional, Tuple
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator
from pydantic.json_schema import JsonDict

from ...display_names import clean_display_name
from .._link_urls import require_http_url
from .._names import Name, OptionalId
from ...services.bulk_service import MAX_BULK_ITEMS
from ...services.campaigns.labels import LABELS, clean_labels
from ...services.campaigns.map_fog import MAX_CELLS, MAX_INDEX, MAX_SIZE, MIN_SIZE
from ...text.wiki_bodies import WIKI_BODY_MAX_LENGTH, normalize_newlines

# Who a private resource is shared with: a campaign's own members.
MAX_SHARED_USERS = 500

# Icon tint accepted from clients: a preset palette token (resolved to a themed
# CSS variable in the UI) or a "#rrggbb" literal. "" clears the tint.
ICON_COLOR_PRESETS = frozenset(
    {"red", "orange", "gold", "green", "teal", "blue", "purple", "pink", "brown", "gray"}
)
_HEX_COLOR_RE = re.compile(r"^#[0-9a-f]{6}$")


def clean_icon_color(v: Optional[str]) -> Optional[str]:
    """Normalize/validate an icon tint; ``None``/``""`` mean "no tint"."""
    if v is None:
        return v
    v = v.strip().lower()
    if not v:
        return ""
    if v in ICON_COLOR_PRESETS or _HEX_COLOR_RE.match(v):
        return v
    raise ValueError("icon_color must be a preset name or a #rrggbb hex colour")


class CampaignResourceInput(BaseModel):
    resource_type: str  # book | map | token | audio | file
    resource_id: str
    visibility: str = "gm"  # public | private | gm
    shared_user_ids: Optional[List[str]] = Field(default=None, max_length=MAX_SHARED_USERS)  # for private visibility


# What kind of game a campaign is: any of LABELS, stored once each and in order.
CampaignLabels = Annotated[
    List[str],
    Field(max_length=len(LABELS) * 2, description=f"Any of: {', '.join(LABELS)}"),
    AfterValidator(clean_labels),
]


class CampaignCreate(BaseModel):
    name: Name
    description: str = ""
    is_gm_campaign: bool = False
    gm_title: str = "Game Master"
    parent_campaign_id: OptionalId = None
    system_id: OptionalId = None
    system_name: Optional[str] = None  # free text for a system not in the library
    labels: CampaignLabels = Field(default_factory=list)
    # Explicit resources chosen in the create wizard. When omitted (None), no
    # resources are linked. An empty list also links nothing.
    resources: Optional[List[CampaignResourceInput]] = Field(default=None, max_length=MAX_BULK_ITEMS)


class CampaignUpdate(BaseModel):
    name: Optional[Name] = None
    description: Optional[str] = None
    gm_title: Optional[str] = None
    system_id: Optional[str] = None
    system_name: Optional[str] = None  # "" clears it
    parent_campaign_id: Optional[str] = None
    labels: Optional[CampaignLabels] = None  # the whole list; [] clears it


class CampaignTransfer(BaseModel):
    """Hand the campaign to one of its members."""

    user_id: str


class CampaignConvert(BaseModel):
    """Promote a personal campaign to a GM-run (group) one.

    One-way by design: the reverse would strand members, guests, and the
    schedule, none of which a personal campaign can hold. ``gm_title`` is
    optional and defaults to the campaign's existing title.
    """

    gm_title: Optional[str] = None


class CampaignArchive(BaseModel):
    archived: bool


MemberRole = Literal["player", "gm"]


class InvitePayload(BaseModel):
    user_id: str
    role: MemberRole = "player"  # only the owner invites a GM


class MemberRoleUpdate(BaseModel):
    role: MemberRole


class GuestCreate(BaseModel):
    nickname: str = ""

    @field_validator("nickname")
    @classmethod
    def nickname_valid(cls, v: str) -> str:
        return clean_display_name(v) or ""


class MemberStatusUpdate(BaseModel):
    status: Optional[str] = None  # accepted | declined
    character_name: Optional[str] = None
    character_sheet_url: Optional[str] = None  # "" clears it

    _http_sheet_url = field_validator("character_sheet_url")(require_http_url)


class ResourceAdd(BaseModel):
    resource_type: str  # book | map | token | audio | file
    resource_id: str
    visibility: str = "gm"  # public | private | gm
    shared_user_ids: Optional[List[str]] = Field(default=None, max_length=MAX_SHARED_USERS)  # for private visibility
    category_id: Optional[str] = None


class ResourceUpdate(BaseModel):
    visibility: Optional[str] = None  # public | private | gm
    shared_user_ids: Optional[List[str]] = Field(default=None, max_length=MAX_SHARED_USERS)
    # Use the sentinel "" to clear the category (move back to the built-in type group).
    category_id: Optional[str] = None


class ResourceBulkAdd(BaseModel):
    resources: List[ResourceAdd] = Field(..., max_length=MAX_BULK_ITEMS)


class ResourceReorder(BaseModel):
    ordered_ids: List[str]


class CategoryCreate(BaseModel):
    name: str
    kind: str  # note | resource
    icon: Optional[str] = None  # curated Lucide key or an emoji
    icon_color: Optional[str] = None  # preset token or "#rrggbb"

    _check_icon_color = field_validator("icon_color")(clean_icon_color)


class CategoryUpdate(BaseModel):
    name: Optional[str] = None
    icon: Optional[str] = None  # "" clears it
    icon_color: Optional[str] = None  # "" clears it

    _check_icon_color = field_validator("icon_color")(clean_icon_color)


class CategoryReorder(BaseModel):
    # Ordered list of category ids defining the new sort order.
    ordered_ids: List[str]


class ResourceGroupOrder(BaseModel):
    # Ordered list of group keys ("type:book"/"type:map"/"type:token"/"type:audio"/"type:file"
    # and "cat:<category_id>") defining the resource panel's group display order.
    ordered_keys: List[str]


def clean_wiki_body(v: Optional[str]) -> Optional[str]:
    """``v`` with ``\\n`` line endings; refused over ``WIKI_BODY_MAX_LENGTH`` characters.

    The line endings are made ``\\n`` here as well as on the model, so a
    ``base_body`` compares equal to the stored body it was read from.

    A validator rather than ``max_length`` so the editor, which shows the
    message as it is, can say what was too long.
    """
    if v is None:
        return v
    v = normalize_newlines(v)
    if len(v) > WIKI_BODY_MAX_LENGTH:
        raise ValueError(
            f"Too long: a page holds at most {WIKI_BODY_MAX_LENGTH:,} characters"
        )
    return v


# Documents the cap in the OpenAPI schema, where the validator above is not seen.
_BODY_SCHEMA: JsonDict = {"maxLength": WIKI_BODY_MAX_LENGTH}


class SessionNoteCreate(BaseModel):
    session_date: str  # YYYY-MM-DD
    title: str = ""


class SessionNoteUpdate(BaseModel):
    title: Optional[str] = None


class PlayerNoteUpdate(BaseModel):
    # Becomes a wiki page body at startup (wiki_migration), so held to the same cap.
    content: str = Field(..., json_schema_extra=_BODY_SCHEMA)

    _check_content = field_validator("content")(clean_wiki_body)


class GMNoteUpdate(BaseModel):
    internal_content: Optional[str] = Field(None, json_schema_extra=_BODY_SCHEMA)
    external_content: Optional[str] = Field(None, json_schema_extra=_BODY_SCHEMA)

    _check_content = field_validator("internal_content", "external_content")(
        clean_wiki_body
    )


class ScheduleUpsert(BaseModel):
    days: List[int] = []  # weekday indices (0=Mon … 6=Sun), local; empty for custom
    frequency: str = "weekly"  # weekly | biweekly | monthly | rotation | custom
    # "HH:MM" in the *local* zone named by `timezone`. Both halves of the pair are
    # local, so an evening session can no longer disagree with its own weekday:
    # storing a UTC clock beside a local weekday is what published Sunday-night
    # games as Saturday, because 19:30 America/Los_Angeles is 02:30 UTC the
    # *following* day and only the clock survived the conversion.
    time_local: Optional[str] = None
    # Legacy alias. Older frontends still post a UTC clock; accepted so a cached
    # bundle keeps working mid-deploy, then converted on write.
    time_utc: Optional[str] = None
    # IANA zone the weekdays and time are expressed in (e.g. "America/Los_Angeles").
    timezone: Optional[str] = None
    biweekly_reference: Optional[str] = None  # YYYY-MM-DD anchor for biweekly
    monthly_week: Optional[int] = None  # 1-4 or -1 (last) for monthly
    # rotation: the weekdays of each week in a 2-4 week cycle, e.g. [[4], [5]]
    # for Friday one week and Saturday the next; a week may be empty (off).
    rotation: Optional[List[List[int]]] = None
    rotation_reference: Optional[str] = None  # YYYY-MM-DD in the cycle's first week
    custom_dates: Optional[List[str]] = None  # ["YYYY-MM-DD", ...] for custom
    enabled: bool = True  # when False the definition is kept but inactive


class AvailabilityUpdate(BaseModel):
    status: str  # available | tentative | unavailable
    is_cancelled: Optional[bool] = None  # GM only
    user_id: Optional[str] = None  # GM/admin only — set another member's availability


class WikiPageCreate(BaseModel):
    title: str = ""
    body: str = Field("", json_schema_extra=_BODY_SCHEMA)
    # gm = author only, gms = every GM of the campaign (and the author),
    # group = public, members = private to an explicit share list.
    visibility: str = "gm"
    page_type: str = "note"  # note | session | map
    session_date: Optional[str] = None  # YYYY-MM-DD for session pages
    # A map page's picture: a library map linked to the campaign, or one of the
    # campaign's own image files. Ignored on any other page type.
    map_id: Optional[str] = None
    map_file_id: Optional[str] = None
    shared_user_ids: Optional[List[str]] = Field(default=None, max_length=MAX_SHARED_USERS)  # read access, members visibility
    # Subset of the share list that also gets write. Listing a user here alone is
    # enough — write implies read, so the server adds the read grant.
    shared_write_user_ids: Optional[List[str]] = None
    parent_id: Optional[str] = None  # nest under another page; null/"" = top level
    icon: Optional[str] = None  # curated Lucide key or an emoji
    icon_color: Optional[str] = None  # preset token or "#rrggbb"
    # Sent while the author is still typing: see WikiPageUpdate.autosave.
    autosave: bool = False

    _check_icon_color = field_validator("icon_color")(clean_icon_color)
    _check_body = field_validator("body")(clean_wiki_body)


class WikiPageUpdate(BaseModel):
    title: Optional[str] = None
    body: Optional[str] = Field(None, json_schema_extra=_BODY_SCHEMA)
    visibility: Optional[str] = None
    page_type: Optional[str] = None
    session_date: Optional[str] = None
    shared_user_ids: Optional[List[str]] = Field(default=None, max_length=MAX_SHARED_USERS)
    shared_write_user_ids: Optional[List[str]] = None
    # Use the sentinel "" to move the page back to the top level (no parent).
    parent_id: Optional[str] = None
    icon: Optional[str] = None  # "" clears it
    icon_color: Optional[str] = None  # "" clears it
    # Setting one clears the other: a map page shows one picture. "" clears it.
    map_id: Optional[str] = None
    map_file_id: Optional[str] = None
    # Sent while the author is still typing (issue #1046). A [[Page Title]] that
    # names no page yet may be half typed, so it doesn't create one. Refused with
    # 409 on a page anyone but its author can see.
    autosave: bool = False
    # The body this edit started from, as the caller was given it. When the page
    # no longer reads that way the update is refused with 412, so an autosave
    # can't silently replace text written on another device.
    base_body: Optional[str] = Field(None, json_schema_extra=_BODY_SCHEMA)

    _check_icon_color = field_validator("icon_color")(clean_icon_color)
    _check_body = field_validator("body", "base_body")(clean_wiki_body)


class WikiReorder(BaseModel):
    ordered_ids: List[str]


# Pins on a map page (issue #578). `x`/`y` are fractions of the picture.
class WikiMapPinCreate(BaseModel):
    x: float = Field(..., ge=0, le=1)
    y: float = Field(..., ge=0, le=1)
    label: str = Field("", max_length=255)
    # The page the pin opens, by id. Or by title: one that names no page yet
    # creates a stub, the way a [[Page Title]] link does. Neither = no link.
    target_page_id: Optional[str] = None
    target_title: Optional[str] = Field(None, max_length=255)
    icon: Optional[str] = Field(None, max_length=50)
    icon_color: Optional[str] = None
    # page = follows the map page and target page; gm = the GMs' alone.
    visibility: str = "page"

    _check_icon_color = field_validator("icon_color")(clean_icon_color)


class WikiMapPinUpdate(BaseModel):
    x: Optional[float] = Field(None, ge=0, le=1)
    y: Optional[float] = Field(None, ge=0, le=1)
    label: Optional[str] = Field(None, max_length=255)
    # "" unlinks the pin.
    target_page_id: Optional[str] = None
    target_title: Optional[str] = Field(None, max_length=255)
    icon: Optional[str] = Field(None, max_length=50)  # "" clears it
    icon_color: Optional[str] = None  # "" clears it
    visibility: Optional[str] = None

    _check_icon_color = field_validator("icon_color")(clean_icon_color)


# Fog over a map page (issue #138). Lengths are fractions of the picture's width.
class WikiMapFogUpdate(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    enabled: Optional[bool] = None
    # Changing any of these hides the whole map again.
    shape: Optional[Literal["hex", "hex_flat", "square"]] = None
    # The distance between the middles of two neighbouring cells.
    size: Optional[float] = Field(None, ge=MIN_SIZE, le=MAX_SIZE)
    # The middle of the cell numbered [0, 0].
    offset_x: Optional[float] = Field(None, ge=-1, le=1)
    offset_y: Optional[float] = Field(None, ge=-1, le=1)


_CellIndex = Annotated[int, Field(ge=-MAX_INDEX, le=MAX_INDEX)]


class WikiMapFogGrid(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    shape: Literal["hex", "hex_flat", "square"]
    size: float
    offset_x: float
    offset_y: float


class WikiMapFogCells(BaseModel):
    # [column, row] pairs. A cell in both lists is revealed.
    reveal: List[Tuple[_CellIndex, _CellIndex]] = Field(default=[], max_length=MAX_CELLS)
    hide: List[Tuple[_CellIndex, _CellIndex]] = Field(default=[], max_length=MAX_CELLS)
    # The grid they were picked on. Refused (409) once the page has another one.
    grid: Optional[WikiMapFogGrid] = None


# Note templates. `name` and `body` are the substance; system/category are free
# text mirroring the community manifest, so a downloaded template and one
# written by hand carry the same shape.
# The page defaults a template seeds a new page with. Stored as a frontmatter
# block on the body, but exchanged with the client as fields — the editor shows
# them as an icon picker and a dropdown, not raw YAML.
class WikiTemplateDefaults(BaseModel):
    # The page's starting name, distinct from the template's own name: a
    # template called "NPC" might create pages titled "New NPC".
    title: str = ""
    icon: str = ""
    icon_color: str = ""
    visibility: str = "gm"
    page_type: str = "note"

    _check_icon_color = field_validator("icon_color")(clean_icon_color)


class WikiTemplateInput(BaseModel):
    name: str
    # No `system`: a hand-written template isn't for a game system, and the
    # server marks it as authored rather than taking one from the client.
    category: str = ""
    description: str = ""
    body: str = Field("", json_schema_extra=_BODY_SCHEMA)
    defaults: Optional[WikiTemplateDefaults] = None

    _check_body = field_validator("body")(clean_wiki_body)

    @field_validator("name")
    @classmethod
    def name_required(cls, v: str) -> str:
        if not (v or "").strip():
            raise ValueError("name cannot be empty")
        return v


class WikiTemplateUpdate(BaseModel):
    name: Optional[str] = None
    category: Optional[str] = None
    description: Optional[str] = None
    body: Optional[str] = Field(None, json_schema_extra=_BODY_SCHEMA)
    defaults: Optional[WikiTemplateDefaults] = None

    _check_body = field_validator("body")(clean_wiki_body)



class BannerSourceIn(BaseModel):
    """Set the banner from an image Grimoire already holds (issue #286).

    `source_type` is one of the kinds `services.image_source.SOURCE_TYPES`
    accepts; `campaign_file` resolves against this campaign's own uploads.
    """

    source_type: str
    source_id: str

    @field_validator("source_type")
    @classmethod
    def known_source(cls, v: str) -> str:
        from ...services.image_source import SOURCE_TYPES

        if v not in SOURCE_TYPES:
            raise ValueError(f"source_type must be one of {', '.join(SOURCE_TYPES)}")
        return v


class BannerFocusIn(BaseModel):
    """Vertical focal point of the banner in the 2:1 hero: 0 (top) to 100 (bottom)."""

    focus_y: int

    @field_validator("focus_y")
    @classmethod
    def in_range(cls, v: int) -> int:
        if not 0 <= v <= 100:
            raise ValueError("focus_y must be between 0 and 100")
        return v
