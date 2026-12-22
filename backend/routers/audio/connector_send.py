"""Sending an audio track to another service through a connector add-on."""
import os
from pathlib import Path

from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session

from ...auth import CurrentUser, require_not_guest
from ...config import get_db
from ...indexer import archive_ext
from ...models import Audio
from ...services.connectors import SendItem, audio_part
from ...services.media.access import assert_media_access
from ...services.media.audio import AUDIO_MIME
from .._connector_send import ConnectorSendRequest, run_send


def send_audio(
    audio_id: str,
    connector_id: str,
    data: ConnectorSendRequest,
    current_user: CurrentUser = Depends(require_not_guest),
    db: Session = Depends(get_db),
):
    """Send an audio track to another service. It goes as it is: never converted."""
    a = db.query(Audio).filter_by(id=audio_id).first()
    if not a:
        raise HTTPException(404)
    assert_media_access(db, current_user, "audio", a.id)
    if not os.path.exists(a.filepath):
        raise HTTPException(404, "File not found on disk")
    if archive_ext(a.filename):
        raise HTTPException(400, "Only single tracks can be sent")
    ext = Path(a.filepath).suffix.lower()
    item = SendItem(
        kind="audio",
        item_id=a.id,
        fields={
            "name": a.title or Path(a.filename).stem,
            "artist": a.artist or "",
            "album": a.album or "",
            "duration": a.duration,
        },
        files={
            "audio": lambda: audio_part(
                a.filepath, a.filename, AUDIO_MIME.get(ext, "application/octet-stream")
            )
        },
    )
    return run_send(db, current_user, connector_id, item, data)
