"""Connectors package — each user's keys for the services connector add-ons reach."""
from fastapi import APIRouter

from ... import api_keys
from ._schemas import ConnectorInfo, ConnectorList, SentList, TargetList
from .core import (
    delete_connection,
    list_connectors,
    list_sent,
    list_targets,
    save_connection,
    test_connection,
    update_connection,
    update_settings,
)

router = APIRouter(prefix="/connectors", tags=["connectors"])

__all__ = ["router"]

router.add_api_route(
    "",
    list_connectors,
    methods=["GET"],
    summary="List connectors",
    description=(
        "Every installed, enabled connector add-on (a service Grimoire can send "
        "maps, tokens, audio, handouts and characters to), what each takes, and "
        "the caller's saved connections to it: the server's own, then any of "
        "their own servers. A connection reports its address and the key's "
        "last few characters, never the key."
    ),
    response_model=ConnectorList,
)
router.add_api_route(
    "/sent",
    list_sent,
    methods=["GET"],
    summary="Where an item was sent",
    description="The caller's earlier sends of one item (by kind and id), newest first.",
    response_model=SentList,
)
router.add_api_route(
    "/{connector_id}/connections",
    save_connection,
    methods=["POST"],
    summary="Save a key for a service",
    description=(
        "Checks the key against the service, then stores it sealed under the "
        "server's secret key. `address` null or empty means the server's own "
        "address for the service; an address of your own must be public and "
        "https, and may carry a `label`. A key for an address you already saved "
        "one for replaces it. Signed-in sessions only."
    ),
    response_model=ConnectorInfo,
    openapi_extra=api_keys.EXCLUDED,
)
router.add_api_route(
    "/{connector_id}/connections/{connection_id}",
    update_connection,
    methods=["PATCH"],
    summary="Rename a saved key, or replace it",
    description=(
        "Renames one of your connections, or replaces its key, which is checked "
        "against the service first. Signed-in sessions only."
    ),
    response_model=ConnectorInfo,
    openapi_extra=api_keys.EXCLUDED,
)
router.add_api_route(
    "/{connector_id}/connections/{connection_id}",
    delete_connection,
    methods=["DELETE"],
    summary="Forget a key for a service",
    description="Deletes one of your saved keys for a service. 404 when there is none.",
    status_code=204,
)
router.add_api_route(
    "/{connector_id}/connections/{connection_id}/test",
    test_connection,
    methods=["POST"],
    summary="Test a saved key",
    description="Tries one of your saved keys against the service again.",
    response_model=ConnectorInfo,
    openapi_extra=api_keys.READ_ONLY,
)
router.add_api_route(
    "/{connector_id}/targets/{target}",
    list_targets,
    methods=["GET"],
    summary="List what to send into",
    description=(
        "Asks the service what the caller may send into, such as their campaigns "
        "there. `connection_id` picks which of the caller's servers to ask; "
        "without it, the server's own, or their only one."
    ),
    response_model=TargetList,
)
router.add_api_route(
    "/{connector_id}/settings",
    update_settings,
    methods=["PATCH"],
    summary="Set a connector's server address",
    description=(
        "Admin only, signed-in sessions only. Sets the server's own address for "
        "the service (which may be on the local network) and whether users may "
        "enter their own. An address pinned by CONNECTOR_ADDRESSES cannot change."
    ),
    response_model=ConnectorInfo,
    openapi_extra=api_keys.EXCLUDED,
)
