"""Endpoint handlers for connectors: each user's keys for other services.

The sends themselves are registered by each area (``POST /maps/{id}/send/...``
and so on, see ``routers/_connector_send.py``); these routes manage the
connections they use.
"""
import json
from typing import Optional

from fastapi import Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ... import api_keys
from ...auth import CurrentUser, require_admin, require_not_guest
from ...config import get_db, release_connection
from ...models import ConnectorSend
from ...models.base import utc_iso
from ...services.connectors import ConnectorError, addresses, connections, engine
from .._connector_send import http_error
from ._schemas import (
    ConnectionSave,
    ConnectionUpdate,
    ConnectorAdminSettings,
    ConnectorInfo,
    ConnectorList,
    SentList,
    SentRecord,
    TargetList,
    TargetOption,
)

_KINDS = "^(map|token|audio|handout|character)$"


def _describe(db: Session, user: CurrentUser, connector_id: str) -> ConnectorInfo:
    manifest = connections.load_usable(db, connector_id)
    return ConnectorInfo(
        **connections.describe(db, user.id, manifest, is_admin=user.role == "admin")
    )


def list_connectors(
    current_user: CurrentUser = Depends(require_not_guest),
    db: Session = Depends(get_db),
):
    """Every enabled connector, with the caller's connection to each."""
    return ConnectorList(
        connectors=[
            ConnectorInfo(
                **connections.describe(db, current_user.id, m, is_admin=current_user.role == "admin")
            )
            for m in connections.installed(db)
        ]
    )


def save_connection(
    connector_id: str,
    data: ConnectionSave,
    current_user: CurrentUser = Depends(require_not_guest),
    db: Session = Depends(get_db),
):
    """Check a key against the service, then keep it sealed.

    Only a signed-in session may save a key: an API key could otherwise point
    the account's sends at a service of its choosing.
    """
    api_keys.assert_session(current_user, "Save a key for another service while signed in")
    try:
        manifest = connections.load_usable(db, connector_id)
        connections.save(
            db, current_user.id, manifest, address=data.address, key=data.key, label=data.label
        )
        return _describe(db, current_user, connector_id)
    except ConnectorError as exc:
        raise http_error(exc) from None


def update_connection(
    connector_id: str,
    connection_id: str,
    data: ConnectionUpdate,
    current_user: CurrentUser = Depends(require_not_guest),
    db: Session = Depends(get_db),
):
    """Rename one of the caller's connections, or replace its key."""
    api_keys.assert_session(current_user, "Change a key for another service while signed in")
    try:
        manifest = connections.load_usable(db, connector_id)
        connections.update(
            db, current_user.id, manifest, connection_id, key=data.key, label=data.label
        )
        return _describe(db, current_user, connector_id)
    except ConnectorError as exc:
        raise http_error(exc) from None


def delete_connection(
    connector_id: str,
    connection_id: str,
    current_user: CurrentUser = Depends(require_not_guest),
    db: Session = Depends(get_db),
):
    """Forget one of the caller's keys. Works even if the connector is uninstalled."""
    if not connections.remove(db, current_user.id, connector_id, connection_id):
        raise HTTPException(404, "No such key is saved")


def test_connection(
    connector_id: str,
    connection_id: str,
    current_user: CurrentUser = Depends(require_not_guest),
    db: Session = Depends(get_db),
):
    """Try one of the caller's saved keys again, and keep what it answered: whose
    the key is and when it last worked."""
    try:
        manifest = connections.load_usable(db, connector_id)
        endpoint = connections.endpoint_for(db, current_user.id, manifest, connection_id)
        release_connection(db)
        account = connections.check(manifest, endpoint)
        row = connections.connection_by_id(db, current_user.id, connector_id, connection_id)
        row.account = account
        connections.touch(db, connection_id)
        db.commit()
        return _describe(db, current_user, connector_id)
    except ConnectorError as exc:
        raise http_error(exc) from None


def list_targets(
    connector_id: str,
    target: str,
    connection_id: Optional[str] = Query(None, max_length=36),
    current_user: CurrentUser = Depends(require_not_guest),
    db: Session = Depends(get_db),
):
    """What the caller may send into on the service, such as their campaigns there.

    ``connection_id`` names which of the caller's servers to ask; without it,
    the server's own, or their only one.
    """
    try:
        manifest = connections.load_usable(db, connector_id)
        endpoint = connections.endpoint_for(db, current_user.id, manifest, connection_id)
        release_connection(db)
        items = engine.list_targets(manifest, endpoint, target)
    except ConnectorError as exc:
        raise http_error(exc) from None
    return TargetList(items=[TargetOption(**item) for item in items])


def list_sent(
    kind: str = Query(..., pattern=_KINDS),
    item_id: str = Query(..., max_length=64),
    current_user: CurrentUser = Depends(require_not_guest),
    db: Session = Depends(get_db),
):
    """Where the caller has sent an item before, newest first."""
    rows = (
        db.query(ConnectorSend)
        .filter_by(user_id=current_user.id, content_kind=kind, item_id=item_id)
        .order_by(ConnectorSend.sent_at.desc())
        .limit(50)
        .all()
    )
    updatable: dict[str, bool] = {}

    def updates(row: ConnectorSend) -> bool:
        """Whether sending again updates this copy: a remote id, and update steps."""
        key = f"{row.connector_id}:{row.content_kind}"
        if key not in updatable:
            try:
                spec = connections.load(row.connector_id).connector
            except ConnectorError:
                spec = None
            send = spec.sends.get(row.content_kind) if spec else None
            updatable[key] = bool(send and send.update)
        return bool(row.remote_id) and updatable[key]

    out = []
    for row in rows:
        try:
            targets = json.loads(row.targets or "{}")
        except ValueError:
            targets = {}
        out.append(
            SentRecord(
                connector_id=row.connector_id,
                address=row.address,
                targets={str(k): str(v) for k, v in targets.items()} if isinstance(targets, dict) else {},
                sent_at=utc_iso(row.sent_at),
                updates=updates(row),
            )
        )
    return SentList(sends=out)


def update_settings(
    connector_id: str,
    data: ConnectorAdminSettings,
    current_user: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Set the server's own address for a service, the public address people
    open it at, and whether users may use their own.

    The server's address may be on the local network; it decides where every
    user's key may go, so only a signed-in admin may set it.
    """
    api_keys.assert_session(current_user, "Change a connector's address while signed in")
    try:
        manifest = connections.load(connector_id)
        addresses.set_instance_settings(
            db,
            manifest,
            address=data.instance_address,
            allow_user_addresses=data.allow_user_addresses,
            public_address=data.instance_public_address,
        )
        db.commit()
        return _describe(db, current_user, connector_id)
    except ConnectorError as exc:
        raise http_error(exc) from None
