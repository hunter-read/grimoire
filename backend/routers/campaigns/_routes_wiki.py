"""Campaign wiki routes: pages, import / export, note templates, map pins and
hiding. Registered on the package's router by ``register``."""

from fastapi import APIRouter
from fastapi.responses import Response

from .wiki import (
    list_pages,
    get_page,
    create_page,
    update_page,
    delete_page,
    hide_page,
    unhide_page,
    search_pages,
    page_titles,
    reorder_pages,
)
from .wiki_export import export_wiki
from .wiki_send import send_wiki_page
from .._connector_send import SEND_DESCRIPTION, ConnectorSendResult
from .wiki_fog import get_fogged_map, paint_fog, update_fog
from .wiki_history import get_revision, list_history, restore_revision
from .wiki_trash import list_trash, purge_trashed_page, restore_trashed_page
from .wiki_io import import_wiki
from .wiki_pins import create_pin, delete_pin, update_pin
from .wiki_templates import (
    browse_wiki_templates,
    create_wiki_template,
    delete_wiki_template,
    download_wiki_template,
    export_wiki_template,
    get_wiki_template,
    list_wiki_templates,
    update_wiki_template,
    upload_wiki_template,
    use_wiki_template,
)
from ._wiki_history_schemas import (
    WikiHistoryOut,
    WikiRevisionOut,
    WikiTrashItemOut,
)
from ._response_schemas import (
    OkResponse,
    WikiImportOut,
    WikiMapFogOut,
    WikiMapPinOut,
    WikiPageDetailOut,
    WikiPageHiddenOut,
    WikiPageListItem,
    WikiPageSummaryOut,
    WikiPageTitleOut,
    WikiSearchOut,
    WikiTemplateBrowseOut,
    WikiTemplateDetailOut,
    WikiTemplateListOut,
    WikiTemplateUseOut,
)


def register(router: APIRouter) -> None:
    """Every /{campaign_id}/wiki route, literal segments before /{page_id}."""
    # --- Wiki pages (search/titles before /{page_id} to avoid routing conflict) ---
    router.add_api_route(
        "/{campaign_id}/wiki",
        list_pages,
        methods=["GET"],
        summary="List visible wiki pages",
        response_model=list[WikiPageListItem],
    )
    router.add_api_route(
        "/{campaign_id}/wiki",
        create_page,
        methods=["POST"],
        summary="Create a wiki page",
        status_code=201,
        response_model=WikiPageSummaryOut,
    )
    router.add_api_route(
        "/{campaign_id}/wiki/search",
        search_pages,
        methods=["GET"],
        summary="Search wiki pages",
        response_model=WikiSearchOut,
    )
    router.add_api_route(
        "/{campaign_id}/wiki/titles",
        page_titles,
        methods=["GET"],
        summary="Wiki page titles for [[link]] autocomplete",
        response_model=list[WikiPageTitleOut],
    )
    router.add_api_route(
        "/{campaign_id}/wiki/reorder",
        reorder_pages,
        methods=["PUT"],
        summary="Reorder wiki pages (drag-and-drop)",
        response_model=OkResponse,
    )
    router.add_api_route(
        "/{campaign_id}/wiki/trash",
        list_trash,
        methods=["GET"],
        summary="List the wiki's trashed pages",
        response_model=list[WikiTrashItemOut],
    )
    router.add_api_route(
        "/{campaign_id}/wiki/trash/{page_id}/restore",
        restore_trashed_page,
        methods=["POST"],
        summary="Restore a trashed wiki page",
        response_model=WikiPageSummaryOut,
    )
    router.add_api_route(
        "/{campaign_id}/wiki/trash/{page_id}",
        purge_trashed_page,
        methods=["DELETE"],
        summary="Delete a trashed wiki page for good",
        status_code=204,
    )
    # Export returns a raw Response — a zip, a markdown file, or a JSON attachment —
    # so it must not be filtered through a response_model.
    router.add_api_route(
        "/{campaign_id}/wiki/export",
        export_wiki,
        methods=["GET"],
        summary="Export campaign wiki (md zip or json bundle)",
    )
    router.add_api_route(
        "/{campaign_id}/wiki/import",
        import_wiki,
        methods=["POST"],
        summary="Import wiki pages from a file or a picked folder",
        status_code=201,
        response_model=WikiImportOut,
    )
    router.add_api_route(
        "/{campaign_id}/wiki/templates",
        list_wiki_templates,
        methods=["GET"],
        summary="List the campaign's note templates",
        response_model=WikiTemplateListOut,
    )
    router.add_api_route(
        "/{campaign_id}/wiki/templates",
        create_wiki_template,
        methods=["POST"],
        summary="Write a new note template",
        status_code=201,
        response_model=WikiTemplateDetailOut,
    )
    # Literal segments before /{template_id}, so they aren't swallowed by it.
    router.add_api_route(
        "/{campaign_id}/wiki/templates/browse",
        browse_wiki_templates,
        methods=["GET"],
        summary="Browse the community note-template catalogue",
        response_model=WikiTemplateBrowseOut,
    )
    router.add_api_route(
        "/{campaign_id}/wiki/templates/upload",
        upload_wiki_template,
        methods=["POST"],
        summary="Add a note template from an uploaded .md file",
        status_code=201,
        response_model=WikiTemplateDetailOut,
    )
    router.add_api_route(
        "/{campaign_id}/wiki/templates/download/{template_id}",
        download_wiki_template,
        methods=["POST"],
        summary="Download a community note template into the campaign",
        status_code=201,
        response_model=WikiTemplateDetailOut,
    )
    router.add_api_route(
        "/{campaign_id}/wiki/templates/{template_id}",
        get_wiki_template,
        methods=["GET"],
        summary="Get a note template incl. its body",
        response_model=WikiTemplateDetailOut,
    )
    router.add_api_route(
        "/{campaign_id}/wiki/templates/{template_id}",
        update_wiki_template,
        methods=["PATCH"],
        summary="Edit a note template",
        response_model=WikiTemplateDetailOut,
    )
    router.add_api_route(
        "/{campaign_id}/wiki/templates/{template_id}",
        delete_wiki_template,
        methods=["DELETE"],
        summary="Delete a note template",
        status_code=204,
    )
    # Exports the template as a .zip attachment (a raw Response), so no response_model.
    router.add_api_route(
        "/{campaign_id}/wiki/templates/{template_id}/export",
        export_wiki_template,
        methods=["GET"],
        summary="Export a note template as a .zip folder",
    )
    router.add_api_route(
        "/{campaign_id}/wiki/templates/{template_id}/use",
        use_wiki_template,
        methods=["POST"],
        summary="Create a wiki page from a note template",
        status_code=201,
        response_model=WikiTemplateUseOut,
    )
    router.add_api_route(
        "/{campaign_id}/wiki/{page_id}",
        get_page,
        methods=["GET"],
        summary="Get a wiki page",
        response_model=WikiPageDetailOut,
    )
    router.add_api_route(
        "/{campaign_id}/wiki/{page_id}",
        update_page,
        methods=["PATCH"],
        summary="Update a wiki page",
        response_model=WikiPageSummaryOut,
    )
    router.add_api_route(
        "/{campaign_id}/wiki/{page_id}",
        delete_page,
        methods=["DELETE"],
        summary="Delete a wiki page",
        status_code=204,
    )
    router.add_api_route(
        "/{campaign_id}/wiki/{page_id}/send/{connector_id}",
        send_wiki_page,
        methods=["POST"],
        summary="Send a wiki page to another service as a handout",
        description=SEND_DESCRIPTION
        + " A page goes as markdown, with ||GM secrets|| removed whoever sends it.",
        response_model=ConnectorSendResult,
    )
    router.add_api_route(
        "/{campaign_id}/wiki/{page_id}/history",
        list_history,
        methods=["GET"],
        summary="List a wiki page's earlier versions",
        response_model=WikiHistoryOut,
    )
    router.add_api_route(
        "/{campaign_id}/wiki/{page_id}/history/{revision_id}",
        get_revision,
        methods=["GET"],
        summary="Get one version of a wiki page",
        response_model=WikiRevisionOut,
    )
    router.add_api_route(
        "/{campaign_id}/wiki/{page_id}/history/{revision_id}/restore",
        restore_revision,
        methods=["POST"],
        summary="Restore a wiki page to one of its versions",
        response_model=WikiPageSummaryOut,
    )
    router.add_api_route(
        "/{campaign_id}/wiki/{page_id}/pins",
        create_pin,
        methods=["POST"],
        summary="Add a pin to a map page",
        status_code=201,
        response_model=WikiMapPinOut,
    )
    router.add_api_route(
        "/{campaign_id}/wiki/{page_id}/pins/{pin_id}",
        update_pin,
        methods=["PATCH"],
        summary="Move or edit a pin on a map page",
        response_model=WikiMapPinOut,
    )
    router.add_api_route(
        "/{campaign_id}/wiki/{page_id}/pins/{pin_id}",
        delete_pin,
        methods=["DELETE"],
        summary="Remove a pin from a map page",
        status_code=204,
    )
    router.add_api_route(
        "/{campaign_id}/wiki/{page_id}/fog",
        update_fog,
        methods=["PUT"],
        summary="Turn a map page's fog on or off, or change its grid",
        response_model=WikiMapFogOut,
    )
    router.add_api_route(
        "/{campaign_id}/wiki/{page_id}/fog/cells",
        paint_fog,
        methods=["POST"],
        summary="Reveal or hide parts of a map page",
        response_model=WikiMapFogOut,
    )
    router.add_api_route(
        "/{campaign_id}/wiki/{page_id}/map",
        get_fogged_map,
        methods=["GET"],
        summary="A map page's picture with the hidden part covered",
        response_class=Response,
    )
    router.add_api_route(
        "/{campaign_id}/wiki/{page_id}/hide",
        hide_page,
        methods=["POST"],
        summary="Hide a wiki page from your own view",
        response_model=WikiPageHiddenOut,
    )
    router.add_api_route(
        "/{campaign_id}/wiki/{page_id}/hide",
        unhide_page,
        methods=["DELETE"],
        summary="Un-hide a wiki page you had hidden",
        response_model=WikiPageHiddenOut,
    )
