"""Sending a character to another service through a connector add-on."""
import os
from typing import Optional

from fastapi import Depends
from sqlalchemy.orm import Session

from ...auth import CurrentUser, require_not_guest
from ...config import CHARACTER_PORTRAIT_DIR, get_db
from ...models import Campaign, CampaignMember, Character
from ...services.campaigns.upload_files import TOKEN_DIR
from ...services.characters.sections import sheet_sections
from ...services.characters.sheet_values import validated_document
from ...services.connectors import FilePart, SendItem, image_part
from .._connector_send import ConnectorSendRequest, run_send
from . import _helpers as helpers
from .core import _schema_for, _serialize_character


def _inside(directory: str, name: Optional[str]) -> Optional[str]:
    # Stored names are bare file names; basename keeps a bad one in its folder.
    base = os.path.basename(name or "")
    path = os.path.join(directory, base) if base else ""
    return path if path and os.path.isfile(path) else None


def _campaign_token(db: Session, row: Character) -> Optional[str]:
    """The owner's token in the character's campaign, if they made one."""
    if not row.campaign_id:
        return None
    campaign = db.query(Campaign).filter_by(id=row.campaign_id).first()
    if campaign is None:
        return None
    if campaign.owner_id == row.user_id:
        return _inside(TOKEN_DIR, campaign.owner_token_path)
    member = (
        db.query(CampaignMember).filter_by(campaign_id=row.campaign_id, user_id=row.user_id).first()
    )
    return _inside(TOKEN_DIR, member.character_token_path) if member else None


def _picture(path: Optional[str]) -> Optional[FilePart]:
    return image_part(path, os.path.basename(path)) if path else None


def send_character(
    character_id: str,
    connector_id: str,
    data: ConnectorSendRequest,
    current_user: CurrentUser = Depends(require_not_guest),
    db: Session = Depends(get_db),
):
    """Send a character - its sheet as plain sections, and its token - to another service.

    The token is the owner's token in the character's campaign, or else the
    portrait. Anyone who can read the sheet may send it, as they may export it.
    """
    row = helpers.readable_character_or_404(db, character_id, current_user.id)
    schema = _schema_for(db, current_user.id, row.schema_ref)
    detail = _serialize_character(row, schema, detail=True, db=db, viewer_id=current_user.id)
    document = validated_document(schema) if schema else {}
    portrait = _inside(CHARACTER_PORTRAIT_DIR, row.portrait_path)
    token = _campaign_token(db, row) or portrait
    item = SendItem(
        kind="character",
        item_id=row.id,
        fields={
            "name": row.name or "Character",
            "status": row.status or "active",
            "system": (schema.system if schema else "") or "",
            "sections": sheet_sections(
                document,
                detail.get("data") or {},
                detail.get("computed") or {},
                detail.get("entries") or {},
            ),
        },
        files={"portrait": lambda: _picture(portrait), "token": lambda: _picture(token)},
    )
    return run_send(db, current_user, connector_id, item, data)
