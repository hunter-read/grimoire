"""Sending a token to another service through a connector add-on."""
import os
from pathlib import Path

from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session

from ...auth import CurrentUser, require_not_guest
from ...config import get_db
from ...indexer import archive_ext
from ...models import Token
from ...services.connectors import ConnectorError, FilePart, SendItem, image_part
from ...services.media.access import assert_media_access
from ...services.media.maps import map_video_mime
from .._connector_send import ConnectorSendRequest, run_send


def _image(t: Token) -> FilePart:
    part = image_part(t.filepath, t.filename)
    if part is None:
        raise ConnectorError("This token is not a picture Grimoire can read")
    return part


def send_token(
    token_id: str,
    connector_id: str,
    data: ConnectorSendRequest,
    current_user: CurrentUser = Depends(require_not_guest),
    db: Session = Depends(get_db),
):
    """Send a token's picture to another service."""
    t = db.query(Token).filter_by(id=token_id).first()
    if not t:
        raise HTTPException(404)
    assert_media_access(db, current_user, "token", t.id, is_explicit=bool(t.is_explicit))
    if not os.path.exists(t.filepath):
        raise HTTPException(404, "File not found on disk")
    if archive_ext(t.filename) or map_video_mime(Path(t.filepath).suffix.lower()):
        raise HTTPException(400, "Only picture tokens can be sent")
    item = SendItem(
        kind="token",
        item_id=t.id,
        fields={"name": Path(t.filename).stem},
        files={"image": lambda: _image(t)},
    )
    return run_send(db, current_user, connector_id, item, data)
