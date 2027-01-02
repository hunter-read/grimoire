"""Characters package — per-user character sheets and the schemas describing them."""
from fastapi import APIRouter, Depends

from .._connector_send import SEND_DESCRIPTION, ConnectorSendResult
from .connector_send import send_character
from ...auth import require_current_account, require_ttrpg_access

from ._schemas import (
    CharacterDeletedResponse,
    SheetCatalogueResponse,
    CharacterDetail,
    CharacterExport,
    CharacterListResponse,
    ImportedCharacter,
    ImporterListResponse,
    UserImporterInstalled,
    ImageFieldResponse,
    PortraitResponse,
    SchemaDeletedResponse,
    SchemaDetail,
    SchemaListResponse,
    SheetUpdateListResponse,
)
from .importers import (
    import_external,
    install_user_importer,
    list_importers,
    uninstall_user_importer,
)
from .images import delete_image, get_image, upload_image
from .portraits import delete_portrait, get_portrait, upload_portrait
from .core import (
    browse_sheets,
    create_character,
    install_sheet,
    export_character,
    import_character,
    delete_character,
    delete_schema,
    get_character,
    get_schema,
    import_schema,
    list_characters,
    list_schemas,
    list_sheet_updates,
    update_character,
)
from .transfer import transfer_character

router = APIRouter(
    prefix="/characters",
    tags=["characters"],
    # A campaign's GM reads its players' sheets, whatever kind of account they
    # have; a guest invited to a league reaches only leagues and armies.
    dependencies=[Depends(require_current_account), Depends(require_ttrpg_access)],
)

__all__ = ["router"]

# Literal segments before /{character_id}, so they are not swallowed by it.
router.add_api_route(
    "/schemas",
    list_schemas,
    methods=["GET"],
    summary="List installed character schemas",
    response_model=SchemaListResponse,
)
router.add_api_route(
    "/schemas",
    import_schema,
    methods=["POST"],
    summary="Install a pasted character schema",
    response_model=SchemaDetail,
)
router.add_api_route(
    "/schemas/browse",
    browse_sheets,
    methods=["GET"],
    summary="Browse the community sheet catalogue",
    response_model=SheetCatalogueResponse,
)
router.add_api_route(
    "/schemas/updates",
    list_sheet_updates,
    methods=["GET"],
    summary="Installed sheets the catalogue has a newer version of",
    response_model=SheetUpdateListResponse,
)
router.add_api_route(
    "/schemas/install/{sheet_id}",
    install_sheet,
    methods=["POST"],
    summary="Install a sheet from the catalogue",
    response_model=SchemaDetail,
)
router.add_api_route(
    "/schemas/{schema_id}",
    get_schema,
    methods=["GET"],
    summary="Get a schema and its document",
    response_model=SchemaDetail,
)
router.add_api_route(
    "/schemas/{schema_id}",
    delete_schema,
    methods=["DELETE"],
    summary="Uninstall a schema",
    response_model=SchemaDeletedResponse,
)
router.add_api_route(
    "/import",
    import_character,
    methods=["POST"],
    summary="Import a character from an exported file",
    response_model=CharacterDetail,
)
router.add_api_route(
    "/importers",
    list_importers,
    methods=["GET"],
    summary="List installed character importers",
    response_model=ImporterListResponse,
)
router.add_api_route(
    "/importers/{importer_id}/install",
    install_user_importer,
    methods=["POST"],
    summary="Install a file-only character importer for yourself",
    response_model=UserImporterInstalled,
)
router.add_api_route(
    "/importers/{importer_id}",
    uninstall_user_importer,
    methods=["DELETE"],
    summary="Remove a character importer you installed",
    response_model=CharacterDeletedResponse,
)
router.add_api_route(
    "/import/external",
    import_external,
    methods=["POST"],
    summary="Import a character from another tool's file or link",
    response_model=ImportedCharacter,
)
router.add_api_route(
    "",
    list_characters,
    methods=["GET"],
    summary="List the user's characters",
    response_model=CharacterListResponse,
)
router.add_api_route(
    "",
    create_character,
    methods=["POST"],
    summary="Create a character",
    response_model=CharacterDetail,
)
router.add_api_route(
    "/{character_id}",
    get_character,
    methods=["GET"],
    summary="Get a character with computed values",
    response_model=CharacterDetail,
)
router.add_api_route(
    "/{character_id}",
    update_character,
    methods=["PUT"],
    summary="Update a character",
    response_model=CharacterDetail,
)
router.add_api_route(
    "/{character_id}/transfer",
    transfer_character,
    methods=["POST"],
    summary="Give a character to a player in a campaign you run",
    response_model=CharacterDetail,
)
router.add_api_route(
    "/{character_id}/export",
    export_character,
    methods=["GET"],
    summary="Export a character as a self-contained file",
    response_model=CharacterExport,
    response_model_by_alias=True,
)
router.add_api_route(
    "/{character_id}/portrait",
    upload_portrait,
    methods=["POST"],
    summary="Set a character's portrait",
    response_model=PortraitResponse,
)
router.add_api_route(
    "/{character_id}/portrait",
    get_portrait,
    methods=["GET"],
    summary="A character's portrait image",
)
router.add_api_route(
    "/{character_id}/portrait",
    delete_portrait,
    methods=["DELETE"],
    summary="Remove a character's portrait",
    response_model=CharacterDeletedResponse,
)
router.add_api_route(
    "/{character_id}/images/{field}",
    upload_image,
    methods=["POST"],
    summary="Set the picture an image field holds",
    response_model=ImageFieldResponse,
)
router.add_api_route(
    "/{character_id}/images/{field}",
    get_image,
    methods=["GET"],
    summary="An image field's picture",
)
router.add_api_route(
    "/{character_id}/images/{field}",
    delete_image,
    methods=["DELETE"],
    summary="Remove an image field's picture",
    response_model=CharacterDeletedResponse,
)
router.add_api_route(
    "/{character_id}",
    delete_character,
    methods=["DELETE"],
    summary="Delete a character",
    response_model=CharacterDeletedResponse,
)
router.add_api_route(
    "/{character_id}/send/{connector_id}",
    send_character,
    methods=["POST"],
    summary="Send a character to another service",
    description=SEND_DESCRIPTION
    + " A character goes as plain typed sections (numbers, lines, texts and "
    "tables, following the sheet's layout) with its token: the owner's token in "
    "the character's campaign, or else its portrait.",
    response_model=ConnectorSendResult,
)
