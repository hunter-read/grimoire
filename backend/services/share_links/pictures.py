"""Share links to a character's pictures: their portrait and campaign tokens.

The other shareable types are library items, each a row with a file on disk.
These are pictures hanging off a character, a campaign membership or a campaign,
so ``load`` describes one as a :class:`SharedPicture` for the rest of the
share-link code to use in the item's place.

A link points at whose picture it is, not at one file: replacing the picture
changes what the link serves, and removing it stops the link until there is a
picture again.

A token is served as its file. A portrait is served framed the way its player
framed it, as a square PNG, because that is how Grimoire shows it and what an
avatar needs. The format never changes with the upload, so the extension in a
link already handed out stays true.
"""
from __future__ import annotations

import io
import math
import os
import threading
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ...auth import CurrentUser
from ...config import CAMPAIGN_UPLOAD_DIR, CHARACTER_PORTRAIT_DIR
from ...indexer import slugify
from ...models import Campaign, CampaignMember, Character
from ..books.covers import COVER_MAX_SOURCE_PIXELS
from ..campaigns.access import is_member
from ..characters.access import can_read_character
from ..upload_images import open_upload_image

PORTRAIT = "portrait"
MEMBER_TOKEN = "member_token"
OWNER_TOKEN = "owner_token"

#: Each type and the id a link to it holds: a character, a membership, a campaign.
PICTURE_TYPES = (PORTRAIT, MEMBER_TOKEN, OWNER_TOKEN)

# The longest side of a served portrait, in pixels. Never enlarged to reach it.
PORTRAIT_SIZE = 512
# The framing's furthest zoom, as the character endpoints accept it.
_MAX_ZOOM = 4.0

_TOKEN_DIR = os.path.join(CAMPAIGN_UPLOAD_DIR, "tokens")


class PortraitError(ValueError):
    """The portrait's file cannot be turned into a picture to serve."""


@dataclass(frozen=True)
class SharedPicture:
    """One shareable picture. ``filepath`` is empty when there is none now."""

    id: str
    resource_type: str
    title: str
    filepath: str
    campaign: Optional[Any] = None
    crop: Optional[Any] = None

    @property
    def filename(self) -> str:
        """The name the link's URL ends in, with the extension actually served."""
        portrait = self.resource_type == PORTRAIT
        ext = ".png" if portrait else os.path.splitext(self.filepath)[1].lower()
        suffix = "portrait" if portrait else "token"
        # Long enough for any real name, short enough for the column it is kept in.
        stem = slugify(self.title)[:100].strip("-")
        return f"{stem}-{suffix}{ext}" if stem and stem != suffix else f"{suffix}{ext}"

    @property
    def file_size(self) -> Optional[int]:
        """The served file's size, or None for a portrait, which is rendered."""
        if self.resource_type == PORTRAIT:
            return None
        try:
            return os.path.getsize(self.filepath)
        except OSError:
            return None


def _path(directory: str, name: Optional[str]) -> str:
    # Stored as a bare filename; never join a stored path segment as-is.
    return os.path.join(directory, os.path.basename(name)) if name else ""


def load(db: Session, resource_type: str, resource_id: str) -> Optional[SharedPicture]:
    """The picture a link points at, or None once what it belongs to is gone."""
    if resource_type == PORTRAIT:
        character = db.query(Character).filter_by(id=resource_id).first()
        if character is None:
            return None
        return SharedPicture(
            id=character.id,
            resource_type=PORTRAIT,
            title=character.name or "Portrait",
            filepath=_path(CHARACTER_PORTRAIT_DIR, character.portrait_path),
            crop=character.portrait_crop,
        )
    if resource_type == MEMBER_TOKEN:
        member = db.query(CampaignMember).filter_by(id=resource_id).first()
        if member is None:
            return None
        return SharedPicture(
            id=member.id,
            resource_type=MEMBER_TOKEN,
            # Not the player's username, which a link would show to anyone.
            title=member.character_name or "Token",
            filepath=_path(_TOKEN_DIR, member.character_token_path),
            campaign=db.query(Campaign).filter_by(id=member.campaign_id).first(),
        )
    campaign = db.query(Campaign).filter_by(id=resource_id).first()
    if campaign is None:
        return None
    return SharedPicture(
        id=campaign.id,
        resource_type=OWNER_TOKEN,
        title=campaign.name or "Token",
        filepath=_path(_TOKEN_DIR, campaign.owner_token_path),
        campaign=campaign,
    )


def assert_readable(db: Session, user: CurrentUser, picture: SharedPicture) -> None:
    """Raise as the picture's own route does unless ``user`` may see it."""
    if picture.resource_type == PORTRAIT:
        if not can_read_character(db, user.id, picture.id):
            raise HTTPException(404, "Character not found")
        return
    campaign = picture.campaign
    if campaign is None or not (
        campaign.owner_id == user.id or is_member(db, campaign.id, user.id)
    ):
        raise HTTPException(403, "Not a member of this campaign")


def _number(value: Any, low: float, high: float, default: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return default
    return min(high, max(low, float(value)))


def framing(crop: Any) -> tuple[float, float, float]:
    """``(x, y, zoom)`` from a stored crop; centred and unzoomed without one."""
    stored = crop if isinstance(crop, dict) else {}
    return (
        _number(stored.get("x"), 0, 100, 50),
        _number(stored.get("y"), 0, 100, 50),
        _number(stored.get("zoom"), 1, _MAX_ZOOM, 1),
    )


def crop_box(width: int, height: int, frame: tuple[float, float, float]) -> tuple[int, int, int, int]:
    """The square of a picture that a square frame shows.

    The same square the browser draws (``framedImageStyle`` in the frontend):
    ``object-fit: cover`` positioned at the focus point, then scaled about it.
    """
    x, y, zoom = frame
    side = max(1, round(min(width, height) / zoom))
    left = round((width - side) * x / 100)
    top = round((height - side) * y / 100)
    return left, top, left + side, top + side


# One render at a time: a portrait may be 40 megapixels, and a link posted to a
# busy channel is fetched by many clients at once.
_render_lock = threading.Lock()


def portrait_png(picture: SharedPicture) -> bytes:
    """A portrait as its square PNG. Raises :class:`PortraitError` if it can't be read."""
    try:
        version = os.stat(picture.filepath).st_mtime_ns
    except OSError as exc:
        raise PortraitError("No portrait") from exc
    with _render_lock:
        return _render(picture.filepath, version, framing(picture.crop))


# Held in memory rather than in the page cache on disk, so removing a portrait
# leaves no copy behind. ``version`` is the file's mtime, which every upload
# moves, so a replaced picture is rendered afresh.
@lru_cache(maxsize=32)
def _render(path: str, version: int, frame: tuple[float, float, float]) -> bytes:
    from PIL import Image, ImageOps

    try:
        with open(path, "rb") as handle:
            data = handle.read()
        with open_upload_image(data) as source:
            if source.width * source.height > COVER_MAX_SOURCE_PIXELS:
                raise PortraitError("The portrait is too large")
            # A colour profile describes the original mode's channels, so it
            # only still applies when the conversion below keeps them.
            keeps_profile = source.mode in ("RGB", "RGBA", "P")
            profile = source.info.get("icc_profile") if keeps_profile else None
            ImageOps.exif_transpose(source, in_place=True)
            img = source.crop(crop_box(source.width, source.height, frame))
            img = img.convert("RGBA" if source.has_transparency_data else "RGB")
        if img.width > PORTRAIT_SIZE:
            img = img.resize((PORTRAIT_SIZE, PORTRAIT_SIZE), Image.Resampling.LANCZOS)
        out = io.BytesIO()
        # Encoding afresh leaves the original's metadata, such as where a photo
        # was taken, out of what the link hands to the public.
        img.save(out, format="PNG", icc_profile=profile)
        return out.getvalue()
    except PortraitError:
        raise
    except Exception as exc:
        raise PortraitError("The portrait could not be read") from exc
