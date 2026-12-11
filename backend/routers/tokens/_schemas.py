"""Pydantic schemas for the tokens API."""
from datetime import datetime
from typing import Optional
from pydantic import BaseModel, field_validator

from ...services import tag_service
from .._bulk_schemas import bulk_update_model
from .._variant_schemas import VariantCountMixin, VariantFamilyMixin
from .._tag_input import TagList


class TokenUpdate(BaseModel):
    description: Optional[str] = None
    tags: Optional[TagList] = None
    is_explicit: Optional[bool] = None

    @field_validator("tags", mode="before")
    @classmethod
    def dedupe_tags(cls, v):
        return tag_service.dedupe_tags(v, validate=True) if v is not None else v


# Batch form of TokenUpdate: {"items": [{"id": ..., ...TokenUpdate fields}]}.
TokenBulkUpdate = bulk_update_model(TokenUpdate, "Token")


class FolderTagsUpdate(BaseModel):
    path: str
    tags: TagList

    @field_validator("tags", mode="before")
    @classmethod
    def dedupe_tags(cls, v):
        # Keep the entered casing (dedupe by key); the folder-update handler
        # registers catalog rows with this casing and stores internal keys.
        return tag_service.dedupe_tags(v, validate=True)


class TokenOut(VariantCountMixin):
    """One token, as returned by the list endpoint.

    `description`/`file_size`/`has_thumbnail` are declared `default=...` on
    `Token` rather than NOT NULL, so NULL is still representable (the default
    applies at insert only, and rows predating a column migration keep NULL) —
    hence Optional. `is_explicit`/`is_missing`/`is_archive` are coalesced with
    `bool(...)` by the handler and stay required.
    """

    id: str
    filename: str
    relative_path: str
    description: Optional[str] = None
    tags: list[str]
    file_size: Optional[int] = None
    has_thumbnail: Optional[bool] = None
    is_explicit: bool
    is_missing: bool
    # When this first appeared in the library (issue #199); null for a legacy
    # row added before that was tracked.
    added_at: Optional[datetime] = None
    is_archive: bool
    # An animated token (.webm/.mp4, issue #1083): the file is played as a video,
    # while its thumbnail is a still frame like any other token's.
    is_video: bool = False


class TokenListResponse(BaseModel):
    total: int
    tokens: list[TokenOut]


class TokenDetailResponse(TokenOut, VariantFamilyMixin):
    """`GET /tokens/{id}` — token metadata, folder context, and image size.

    `pixel_width`/`pixel_height` are None for archives and for any image PIL
    cannot open.
    """

    folder_path: str
    folder_tags: list[str]
    # The game system whose book folder this token was read from (issue
    # #1008), or None for a token in tokens/ itself.
    source_system_id: Optional[str] = None
    pixel_width: Optional[int] = None
    pixel_height: Optional[int] = None


class FolderTagsOut(BaseModel):
    """One folder path and its tags.

    Note the list/update endpoints differ: `GET /token-folders` returns display
    tags, while the PATCH/bulk writes echo back the stored internal keys.
    """

    path: str
    tags: list[str]


class TokenFoldersResponse(BaseModel):
    folders: list[FolderTagsOut]
    # Folder paths, relative to `tokens/`, holding a `.frames-container` marker —
    # their images are token-editor overlay art. Reported separately from
    # `folders` because that list only carries folders someone has *tagged*,
    # while a frame folder is declared on disk and usually has no tags at all.
    # Any depth: "Fantasy Frames" and "Cyberpunk/Frames" are both valid.
    frame_folders: list[str] = []


class StatusResponse(BaseModel):
    status: str
