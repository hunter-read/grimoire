"""Maps package — registers all map routes on a single router."""
from fastapi import APIRouter, Depends

from ... import api_keys
from ...auth import require_not_guest
from .._browse import BrowseIndexResponse, FolderGroupsResponse
from .._bulk_schemas import BulkResult, BulkTagResult
from .._page_export import DetectShapesResponse, PageSizeResponse, SaveExportResponse
from .._connector_send import SEND_DESCRIPTION, ConnectorSendResult
from .connector_send import send_map
from .otfbm_export import export_map_otfbm_image, get_map_otfbm
from .page_export import (
    detect_map_page_shapes,
    export_map_pages,
    get_map_page_size,
    save_map_export,
)
from .core import (
    export_map_uvtt,
    get_map_authoring,
    update_map_authoring,
    list_maps,
    list_map_groups,
    list_map_index,
    list_map_folders,
    update_map_folder,
    bulk_update_map_folders,
    get_map,
    serve_map_file,
    serve_map_page,
    serve_map_thumbnail,
    serve_map_vtt_image,
    get_map_vtt_data,
    update_map,
    bulk_update_maps,
    bulk_add_map_tags,
)
from ._schemas import (
    FolderTagsOut,
    VttAuthoringResponse,
    VttAuthoringSaveResponse,
    MapDetailResponse,
    MapFoldersResponse,
    MapListResponse,
    OtfbmPlanResponse,
    StatusResponse,
    VttDataResponse,
)

router = APIRouter(tags=["maps"])

# Browsing the whole map library is blocked for guests. Serving an individual
# map/thumbnail by id is allowed, but the get/file/thumbnail handlers enforce
# access themselves (via assert_media_access): guests are limited to maps shared
# into their campaign.
router.add_api_route(
    "/maps",
    list_maps,
    methods=["GET"],
    summary="List maps",
    description="Returns a paginated list of maps. Filter by `map_type` or `folder`.",
    dependencies=[Depends(require_not_guest)],
    response_model=MapListResponse,
)
# Declared ahead of "/maps/{id}", which would otherwise take "groups" as an id.
router.add_api_route(
    "/maps/groups",
    list_map_groups,
    methods=["GET"],
    summary="Folders holding matching maps",
    description=(
        "Every folder that holds maps matching the filters, with how many. Takes "
        "the same filters as the list; the gallery renders folders from this and "
        "opens each with the list's `folder` parameter (issue #221)."
    ),
    dependencies=[Depends(require_not_guest)],
    response_model=FolderGroupsResponse,
)
router.add_api_route(
    "/maps/index",
    list_map_index,
    methods=["GET"],
    summary="Where each letter starts in the flat list",
    description=(
        "For the `name` sort, each first letter's run (`#` for digits and symbols); "
        "for `added_at`, each month. Gives the run's length and its offset in the "
        "list for the same filters and order, so a jump rail can open the list there. "
        "Other sorts return no entries."
    ),
    dependencies=[Depends(require_not_guest)],
    response_model=BrowseIndexResponse,
)
router.add_api_route(
    "/map-folders",
    list_map_folders,
    methods=["GET"],
    summary="List map folders",
    description="Returns all known map folder paths and their associated tags.",
    dependencies=[Depends(require_not_guest)],
    response_model=MapFoldersResponse,
)
router.add_api_route(
    "/map-folders",
    update_map_folder,
    methods=["PATCH"],
    summary="Set tags on a map folder",
    description="Creates or replaces the tag list for a folder path. GM or admin role required.",
    response_model=FolderTagsOut,
)
router.add_api_route(
    "/maps/{map_id}",
    get_map,
    methods=["GET"],
    summary="Get a map",
    description="Returns full map metadata including pixel dimensions, DPI, detected grid size, and folder tags.",
    response_model=MapDetailResponse,
)
router.add_api_route(
    "/maps/{map_id}/file",
    serve_map_file,
    methods=["GET"],
    summary="Download map file",
    description="Streams the original map image or PDF.",
)
router.add_api_route(
    "/maps/{map_id}/page/{page_num}",
    serve_map_page,
    methods=["GET"],
    summary="Render a map page",
    description="Renders a single page of a PDF map to WebP (`?width=` sets the target pixel width, default 1600, max 3000). Image maps are streamed as-is and only accept page 1.",
)
# Page export for PDF maps (issue #207) - the same export the book reader has.
router.add_api_route(
    "/maps/{map_id}/page/{page_num}/size",
    get_map_page_size,
    methods=["GET"],
    summary="Get a map page's size",
    description="The PDF map page's width and height in points. 400 for non-PDF maps.",
    response_model=PageSizeResponse,
)
router.add_api_route(
    "/maps/{map_id}/page/{page_num}/shapes",
    detect_map_page_shapes,
    methods=["GET"],
    summary="Suggest cut-outs on a map page",
    description="As `GET /books/{id}/page/{n}/shapes`, for a PDF map. 400 for non-PDF maps.",
    response_model=DetectShapesResponse,
)
router.add_api_route(
    "/maps/{map_id}/export",
    export_map_pages,
    methods=["POST"],
    summary="Export map pages or cut-outs",
    description="As `POST /books/{id}/export`, for a PDF map. 400 for non-PDF maps.",
    openapi_extra=api_keys.READ_ONLY,
)
router.add_api_route(
    "/maps/{map_id}/export/save",
    save_map_export,
    methods=["POST"],
    summary="Save a map export into the library",
    description="As `POST /books/{id}/export/save`, for a PDF map. Admin role required.",
    response_model=SaveExportResponse,
)
router.add_api_route(
    "/maps/{map_id}/vtt/image",
    serve_map_vtt_image,
    methods=["GET"],
    summary="Universal VTT map image",
    description=(
        "Decodes and streams the base64 battlemap image embedded in a `.uvtt`/`.dd2vtt` "
        "file, so the browser never downloads the base64 envelope. 400 if the map is not "
        "a Universal VTT file or carries no image."
    ),
)
router.add_api_route(
    "/maps/{map_id}/export.uvtt",
    export_map_uvtt,
    methods=["GET"],
    summary="Export a map as Universal VTT",
    description=(
        "Builds a Universal VTT (`.uvtt`) file for a raster map: the image as "
        "base64 WebP, the grid resolution, and any walls/portals/lights authored "
        "in the in-app editor (empty arrays when nothing has been authored). "
        "The grid is the manual override when one is set, else the detected "
        "grid, else a 140px default. The file is assembled on demand and never "
        "written into the library. 400 for PDF, video, archive, or existing "
        "Universal VTT maps."
    ),
)
router.add_api_route(
    "/maps/{map_id}/send/{connector_id}",
    send_map,
    methods=["POST"],
    summary="Send a map to another service",
    description=SEND_DESCRIPTION
    + " A map goes as a Universal VTT file (its picture, grid, walls, doors and "
    "lights), or as its picture, as the connector asks. A picture linked to a "
    ".uvtt file sends that file's geometry.",
    response_model=ConnectorSendResult,
)
# OTFBM (issue #551): the plan is JSON for the export dialog; the image is the
# resized background itself, served as a download.
router.add_api_route(
    "/maps/{map_id}/otfbm",
    get_map_otfbm,
    methods=["GET"],
    summary="OTFBM setup for a map",
    description=(
        "How to set a map up as an OTFBM background for Avrae's `!map`: the "
        "whole-cell map size, the cell size (`?cell=`, 20-100; defaults to a "
        "suggestion of at most 70 and never above the map's own cell size), "
        "and the size the image is resized to so each cell is exactly that "
        "many pixels. Uses the same resolved grid as the Universal VTT "
        "export. 403 unless you may create share links; 400 for PDF, video "
        "and archive maps."
    ),
    response_model=OtfbmPlanResponse,
)
router.add_api_route(
    "/maps/{map_id}/otfbm/image",
    export_map_otfbm_image,
    methods=["GET"],
    summary="Export a map as an OTFBM background",
    description=(
        "The map resized so each grid cell is `?cell=` pixels (as in "
        "`GET /maps/{id}/otfbm`), as a JPEG -- or a PNG when the map has "
        "transparency, since OTFBM does not accept WebP. Returned as an "
        "attachment named `<slug>-<W>x<H>c<cell>`; never written into the "
        "library. 403 unless you may create share links; 400 for PDF, video "
        "and archive maps."
    ),
)
router.add_api_route(
    "/maps/{map_id}/vtt/data",
    get_map_vtt_data,
    methods=["GET"],
    summary="Universal VTT grid and feature data",
    description=(
        "Returns the grid resolution and wall/portal/light counts parsed from a "
        "`.uvtt`/`.dd2vtt` file, with the embedded image omitted. 400 if the map is not "
        "a Universal VTT file."
    ),
    response_model=VttDataResponse,
)
# Universal VTT authoring (issues #126/#127). Reading is open to anyone who can
# see the map -- the editor is also how you inspect what a map carries -- while
# writing is GM/admin like every other map edit.
router.add_api_route(
    "/maps/{map_id}/vtt/authoring",
    get_map_authoring,
    methods=["GET"],
    summary="Get authored Universal VTT geometry",
    description=(
        "Returns the walls, portals, lights and environment authored for a map "
        "in the in-app editor, along with the resolved grid to draw them on. "
        "`data` is null when nothing has been authored."
    ),
    response_model=VttAuthoringResponse,
)
router.add_api_route(
    "/maps/{map_id}/vtt/authoring",
    update_map_authoring,
    methods=["PUT"],
    summary="Replace authored Universal VTT geometry",
    description=(
        "Replaces a map's authored walls/portals/lights in one atomic write. "
        "Body: {data: {...}} — send `{\"data\": null}` to clear everything. "
        "Coordinates are in grid units. Nothing is written to the library: the "
        "`.uvtt` is built on demand by the export endpoint. GM or admin role "
        "required."
    ),
    response_model=VttAuthoringSaveResponse,
)
router.add_api_route(
    "/maps/{map_id}/thumbnail",
    serve_map_thumbnail,
    methods=["GET"],
    summary="Map thumbnail",
    description="Returns the pregenerated WebP thumbnail for a map. 404 if not yet generated.",
)
router.add_api_route(
    "/maps/{map_id}",
    update_map,
    methods=["PATCH"],
    summary="Update map metadata",
    description="Updates editable fields on a map (description, tags, map_type, grid_size). GM or admin role required.",
    response_model=StatusResponse,
)
# Bulk routes (issue #270). Applying a selection one PATCH per item raced on tag
# creation and 500'd; these take the whole batch in one transaction.
router.add_api_route(
    "/maps/bulk",
    bulk_update_maps,
    methods=["POST"],
    summary="Bulk update maps",
    description=(
        "Applies per-map edits for many maps in one transaction. "
        "Body: {items: [{id, description?, tags?, map_type?, grid_size?}]}. Unknown "
        "ids are reported in `errors` and skipped. GM or admin role required."
    ),
    response_model=BulkResult,
)
router.add_api_route(
    "/maps/bulk/tags",
    bulk_add_map_tags,
    methods=["POST"],
    summary="Bulk add tags to maps",
    description=(
        "Additively applies tags to many maps in one transaction. "
        "Body: {ids: [...], tags: [...]}. GM or admin role required."
    ),
    response_model=BulkTagResult,
)
router.add_api_route(
    "/map-folders/bulk",
    bulk_update_map_folders,
    methods=["POST"],
    summary="Bulk set map folder tags",
    description=(
        "Sets tags on many map folders in one transaction. "
        "Body: {folders: [{path, tags}]}. GM or admin role required."
    ),
    response_model=MapFoldersResponse,
)
