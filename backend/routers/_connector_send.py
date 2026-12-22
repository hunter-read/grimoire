"""The "send to another service" route each area of the app shares.

Maps, tokens, audio, wiki pages and characters each register a
``POST .../send/{connector_id}`` route. The area loads its item with its own
access checks and builds a ``SendItem``; this module runs the send and turns a
``ConnectorError`` into an HTTP answer. See ``backend/services/connectors``.
"""
from typing import Any, Optional

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..auth import CurrentUser
from ..config import release_connection
from ..services.connectors import ConnectorError, SendItem, connections, engine


class ConnectorSendRequest(BaseModel):
    """Where to send, and the options the connector offers for it."""

    targets: dict[str, str] = Field(default_factory=dict)
    options: dict[str, Any] = Field(default_factory=dict)
    # Which of the caller's servers for the service to send to (a connection
    # id from GET /api/connectors). Omitted: the server's own, or the only one.
    connection_id: Optional[str] = Field(default=None, max_length=36)


class ConnectorSendResult(BaseModel):
    """What happened. ``updated`` is true when an earlier copy was updated."""

    updated: bool
    remote_id: Optional[str] = None
    link: Optional[str] = None


def http_error(exc: ConnectorError) -> HTTPException:
    headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after else None
    return HTTPException(exc.status, exc.message, headers=headers)


def run_send(
    db: Session, user: CurrentUser, connector_id: str, item: SendItem, body: ConnectorSendRequest
) -> ConnectorSendResult:
    """Send ``item`` for ``user``. Gives the DB connection back while it waits.

    The routes calling this take ``require_not_guest``: a guest has no
    connections, and no business reaching another service through Grimoire.
    """
    try:
        manifest = connections.load_usable(db, connector_id)
        # Nothing is pending on the session yet; uploading a large map can
        # take a while, and a pooled connection should not wait with it.
        release_connection(db)
        result = engine.send(
            db,
            user.id,
            manifest,
            item,
            targets=body.targets,
            options=body.options,
            connection_id=body.connection_id,
        )
    except ConnectorError as exc:
        raise http_error(exc) from None
    return ConnectorSendResult(**result)


SEND_DESCRIPTION = (
    "Sends this item to another service through an installed connector add-on, "
    "with the caller's own saved key for it. The body names the targets the "
    "connector asks for (such as a campaign) and its options. Sending the same "
    "item to the same place again updates the earlier copy when the connector "
    "supports that. Errors from the other service come back as 502 (503 with "
    "Retry-After when it is busy), never as its own status."
)
