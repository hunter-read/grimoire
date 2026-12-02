"""Map CRUD, file-serving, and folder-tagging endpoints."""
import base64
import glob
import hashlib
import io
import json
import os
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session
from fastapi.responses import Response, StreamingResponse

from .._user_files import serve_user_file
from ...http_headers import content_disposition
from ...config import (
    _MEDIA_FILE_CACHE_HEADERS,
    _THUMBNAIL_CACHE_HEADERS,
    PAGE_CACHE_DIR,
    THUMB_DIR,
    get_db,
    logger,
    release_connection,
)
from ...models import GenericMap, MapFolder
from ...security import SAME_ORIGIN_FRAME_HEADERS
from ...models.base import utc_iso
from ...render.ops import MIN_RENDER_WIDTH
from ...services import bulk_service, tag_service, variants
from ...services.browse.media import MediaBrowse, MediaBrowser
from ...services.browse.paths import gallery_folder
from ...services.content_cache import content_token
from ...file_cache import etag_matches
from ...auth import require_gm_or_admin, get_current_user, CurrentUser
from ...indexer import MAP_OPAQUE_EXTS, archive_ext, archive_mime, is_vtt_data, slugify
from .._browse import MAX_MEDIA_LIMIT, MAX_OFFSET, media_browse_params
from .._bulk_schemas import BulkAddTags, BulkFolderTags
from ...services.media.access import (
    assert_media_access,
    assert_shelf_readable,
    guest_visible_variants,
    shelf_scope,
)
from .._thumbnails import clear_stale_thumbnail_flag as _clear_stale_thumbnail_flag
from ...services.media.maps import (
    is_pdf,
    map_image_info,
    map_media_type,
    sniff_image_mime,
    render_map_pdf_page,
    render_map_preview,
    vtt_authoring_doc,
    vtt_image_bytes,
    vtt_image_size,
    vtt_metadata,
)
from ...services.media.map_export import export_grid, has_single_raster
from ._schemas import FolderTagsUpdate, MapBulkUpdate, MapUpdate, VttAuthoringUpdate
from ...services.media.otfbm import MIN_SOURCE_PX
from ...services.media.uvtt import build_uvtt, check_grid_plausible, resolve_grid, round2
from ...services.media.vtt_authoring import VttDataError, doc_counts, normalize_vtt_data
from .._page_num import PageNum

router = APIRouter()


def _folder_path(relative_path: str) -> str:
    """A map's gallery folder: its path without ``maps/`` and the filename.

    A map read from a book shelf keeps its whole folder path (issue #1008).
    """
    return gallery_folder(relative_path)


def list_maps(
    map_type: Optional[str] = None,
    limit: int = Query(MAX_MEDIA_LIMIT, ge=1, le=MAX_MEDIA_LIMIT),
    offset: int = Query(0, ge=0, le=MAX_OFFSET),
    params: MediaBrowse = Depends(media_browse_params),
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    # Filtering, ordering and the folder scope all run in SQL (issue #221); see
    # services/browse/media.py. Variants never reach the list (issues #304,
    # #306) - the browser restricts to variant parents first.
    if map_type:
        params.extra.append(GenericMap.map_type == map_type)
    browser = MediaBrowser(db, "map", current_user, hide_explicit=False)
    total, maps = browser.page(params, limit, offset)
    map_tags = tag_service.display_tags_for_resources(db, "map", [m.id for m in maps])
    vcounts = variants.variant_counts(db, GenericMap, [m.id for m in maps])
    vkinds = variants.variant_kinds(db, GenericMap, [m.id for m in maps])
    return {
        "total": total,
        "maps": [
            {
                "id": m.id,
                "filename": m.filename,
                "relative_path": m.relative_path,
                "description": m.description,
                "tags": map_tags.get(m.id, []),
                "map_type": m.map_type,
                "file_size": m.file_size,
                "has_thumbnail": m.has_thumbnail,
                "is_missing": bool(m.is_missing),
                "is_archive": bool(archive_ext(m.filename)),
                "variant_count": vcounts.get(m.id, 0),
                "variant_kinds": vkinds.get(m.id, []),
                "added_at": utc_iso(m.added_at),
            }
            for m in maps
        ],
    }


def list_map_groups(
    params: MediaBrowse = Depends(media_browse_params),
    map_type: Optional[str] = None,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Every folder holding maps that match the filters, with how many."""
    if map_type:
        params.extra.append(GenericMap.map_type == map_type)
    total, groups = MediaBrowser(db, "map", current_user, hide_explicit=False).groups(params)
    return {"total": total, "groups": groups}

def list_map_index(
    params: MediaBrowse = Depends(media_browse_params),
    map_type: Optional[str] = None,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Where each letter (or added month) starts in the flat map list."""
    if map_type:
        params.extra.append(GenericMap.map_type == map_type)
    browser = MediaBrowser(db, "map", current_user, hide_explicit=False)
    return {"entries": browser.index(params)}


def list_map_folders(db: Session = Depends(get_db)):
    folders = db.query(MapFolder).all()
    return {
        "folders": [
            {"path": f.path, "tags": tag_service.folder_display_tags(db, f.tags or [])}
            for f in folders
        ]
    }


def update_map_folder(
    data: FolderTagsUpdate,
    _: CurrentUser = Depends(require_gm_or_admin),
    db: Session = Depends(get_db),
):
    # Register catalog rows (display casing lives there) and store internal keys
    # on the folder, so a tags.json rescan can't revert user edits.
    internals = tag_service.upsert_folder_tags(db, MapFolder, data.path, data.tags, category="map")
    db.commit()
    return {"path": data.path, "tags": internals}


def get_map(
    map_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    m = db.query(GenericMap).filter_by(id=map_id).first()
    if not m:
        raise HTTPException(404)
    assert_media_access(db, current_user, "map", m.id)
    img_info = map_image_info(
        m.filepath, m.relative_path, (m.grid_width, m.grid_height, m.grid_px)
    )
    folder_path = _folder_path(m.relative_path)
    folder = db.query(MapFolder).filter_by(path=folder_path).first()
    variant_parent, siblings = variants.family_for(db, GenericMap, m)
    siblings = guest_visible_variants(db, current_user, "map", m.id, siblings)
    return {
        "id": m.id,
        "filename": m.filename,
        "relative_path": m.relative_path,
        "folder_path": folder_path,
        "source_system_id": m.source_system_id,
        "folder_tags": tag_service.folder_display_tags(db, folder.tags if folder else []),
        "description": m.description,
        "tags": tag_service.display_tags_for_resource(db, "map", m.id),
        "map_type": m.map_type,
        "grid_size": m.grid_size,
        "grid_width": m.grid_width,
        "grid_height": m.grid_height,
        "grid_px": m.grid_px,
        "file_size": m.file_size,
        "has_thumbnail": m.has_thumbnail,
        "is_missing": bool(m.is_missing),
        "is_archive": bool(archive_ext(m.filename)),
        "variant_parent_id": m.variant_parent_id,
        "variant_kind": m.variant_kind or "",
        "variant_label": m.variant_label or "",
        "variant_main_id": variant_parent.id,
        **variants.main_fields(variant_parent),
        "variants": [variants.serialize_variant(v) for v in siblings],
        **img_info,
    }


def serve_map_file(
    map_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    m = db.query(GenericMap).filter_by(id=map_id).first()
    if not m:
        raise HTTPException(404)
    assert_media_access(db, current_user, "map", m.id)
    if not os.path.exists(m.filepath):
        if not m.is_missing:
            m.is_missing = True
            db.commit()
        raise HTTPException(404, "File not found on disk")
    arc_ext = archive_ext(m.filename)
    if arc_ext:
        media = archive_mime(arc_ext)
    else:
        media = map_media_type(m.filepath)
    # Videos are viewed in place (MapVideoPane points a <video src> straight at
    # this route), so they must not arrive with a Content-Disposition that makes
    # the browser download them instead. VTT data used to be exempt for the same
    # reason, but the viewer now reads /vtt/data and /vtt/image instead of the
    # envelope, so /file is only ever a download for it -- and without the
    # attachment hint the browser named it from the URL and the JSON type,
    # saving "tavern.uvtt" as "file.json".
    inline = media.startswith("video/")
    # A PDF map is framed: the viewer's PDF mode puts this route in a
    # same-origin <iframe>, which a download hint or the app-wide
    # frame-ancestors 'none' would refuse. It gets what the book file route sends
    # the reader for the same thing.
    framed = media == "application/pdf"
    headers = dict(_MEDIA_FILE_CACHE_HEADERS)
    if framed:
        headers["Content-Disposition"] = content_disposition(m.filename, "inline")
        headers.update(SAME_ORIGIN_FRAME_HEADERS)
    # A large file can take minutes to send; don't hold a pooled connection
    # through it.
    release_connection(db)
    return serve_user_file(
        m.filepath,
        media,
        filename=None if inline or framed else m.filename,
        headers=headers,
        same_origin_frame=framed,
    )


def _map_image_etag(m: GenericMap, *variant: object) -> str:
    """ETag for a rendered or extracted map image: the map's contents plus the variant.

    The URL stays the same when the map file is replaced, so the browser
    revalidates every time and this tag tells it whether its copy still holds.
    """
    suffix = "-".join(str(v) for v in variant)
    return f'"{content_token(m.content_hash, m.filepath)}-{suffix}"'


def serve_map_page(
    map_id: str,
    page_num: PageNum,
    request: Request,
    width: int = Query(1600, ge=MIN_RENDER_WIDTH, le=3000),
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Render a single page of a PDF map to WebP.

    Image maps have exactly one page and are streamed as-is (page_num must be 1).
    PDF maps are rendered server-side with PyMuPDF and cached, mirroring the book
    page reader but without text extraction. A client that already holds the
    current image gets a 304 before anything is rendered.
    """
    m = db.query(GenericMap).filter_by(id=map_id).first()
    if not m:
        raise HTTPException(404)
    assert_media_access(db, current_user, "map", m.id)
    if not os.path.exists(m.filepath):
        if not m.is_missing:
            m.is_missing = True
            db.commit()
        raise HTTPException(404, "File not found on disk")
    filepath = m.filepath
    # Nothing below needs the database, and a cold render can take seconds
    # (issue #701).
    release_connection(db)

    # Archives have no renderable pages — the client downloads them instead.
    if archive_ext(m.filename):
        raise HTTPException(400, "Archives have no viewable pages")

    etag = _map_image_etag(m, page_num, width)
    if etag_matches(request, etag):
        return Response(status_code=304, headers={"ETag": etag, **_THUMBNAIL_CACHE_HEADERS})
    headers = {**_THUMBNAIL_CACHE_HEADERS, "ETag": etag}

    if not is_pdf(filepath):
        if page_num != 1:
            raise HTTPException(400, "Image maps have only one page")
        ext = Path(filepath).suffix.lower()
        # Videos and VTT data have no rendered page — the viewer plays/parses the
        # original via /file rather than asking for a raster.
        if ext in MAP_OPAQUE_EXTS:
            raise HTTPException(400, "This map format has no viewable pages")
        # Serve a downscaled WebP rather than the original. A 50MB battlemap took
        # seconds to appear when the browser had to pull the whole file; the
        # preview is a few hundred KB and caches like a PDF page render. SVG is
        # vector (already small, and Pillow cannot rasterise it), so it streams
        # as-is.
        if ext != ".svg":
            try:
                return StreamingResponse(
                    io.BytesIO(render_map_preview(filepath, width)),
                    media_type="image/webp",
                    headers=headers,
                )
            except Exception:
                # A format Pillow cannot decode still has a usable original.
                logger.warning(f"Map preview render failed, serving original: {filepath}")
        media = map_media_type(filepath)
        return serve_user_file(filepath, media, headers=headers)

    try:
        img_bytes = render_map_pdf_page(filepath, page_num, width)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception:
        raise HTTPException(500, "Failed to render page") from None
    return StreamingResponse(io.BytesIO(img_bytes), media_type="image/webp", headers=headers)


def _load_accessible_map(map_id: str, current_user: CurrentUser, db: Session) -> GenericMap:
    """Fetch a map the caller may see, 404ing on missing rows and missing files."""
    m = db.query(GenericMap).filter_by(id=map_id).first()
    if not m:
        raise HTTPException(404)
    assert_media_access(db, current_user, "map", m.id)
    if not os.path.exists(m.filepath):
        if not m.is_missing:
            m.is_missing = True
            db.commit()
        raise HTTPException(404, "File not found on disk")
    return m


def serve_map_vtt_image(
    map_id: str,
    request: Request,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Serve the battlemap image embedded in a Universal VTT file.

    The .uvtt envelope carries the picture as base64, so handing the raw file to
    the browser would mean shipping (and decoding) a string a third larger than
    the image. This decodes server-side and returns an ordinary image response.
    """
    m = _load_accessible_map(map_id, current_user, db)
    if not is_vtt_data(m.filename):
        raise HTTPException(400, "Not a Universal VTT map")
    etag = _map_image_etag(m, "vtt")
    if etag_matches(request, etag):
        return Response(status_code=304, headers={"ETag": etag, **_THUMBNAIL_CACHE_HEADERS})
    try:
        raw = vtt_image_bytes(m.filepath)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    return StreamingResponse(
        io.BytesIO(raw),
        media_type=sniff_image_mime(raw),
        headers={**_THUMBNAIL_CACHE_HEADERS, "ETag": etag},
    )


def export_map_uvtt(
    map_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Export a raster map as a Universal VTT file (issue #125).

    Carries the image, the grid, and whatever walls, doors and lights the GM
    authored in the editor (issues #126/#127) -- empty arrays when nothing has
    been. The grid is the user's manual override when set, otherwise the
    detected one, otherwise a default.

    The file is assembled here and returned as a download. Nothing is written
    into the library: the source image is never modified and no sidecar .uvtt
    appears beside it.

    The result is cached on disk: re-encoding a 5700x7700 battlemap to WebP and
    base64 is real work, and a download that gets retried should not pay it
    twice. Keyed on mtime, so replacing the file on disk invalidates the export.
    """
    m = _load_accessible_map(map_id, current_user, db)
    if not os.path.exists(m.filepath):
        raise HTTPException(404, "File not found on disk")
    # A PDF, video or archive has no single raster to embed. A .uvtt *is* one of
    # these files, so it re-exports rather than being rejected: the GM may have
    # edited its walls, and the export is how the edit leaves Grimoire.
    is_vtt = is_vtt_data(m.filename)
    if not has_single_raster(m):
        raise HTTPException(400, "Only image maps can be exported to Universal VTT")

    # A raster map already linked to a real Universal VTT file has nothing to
    # gain from this export: the linked file carries walls, doors and lights,
    # and ours would carry none of them. What makes them a pair is the variant
    # link, not the filename -- the duplicate manager lets a user link two files
    # whatever they are called -- so check the family. `variant_kind` is the
    # signal when the link was categorised; a link made without one falls back
    # to the sibling's extension. The .uvtt side of such a pair is exempt: it is
    # the file carrying the geometry, so exporting it is the whole point.
    if not is_vtt:
        _, siblings = variants.family_for(db, GenericMap, m)
        if any(
            s.id != m.id and (s.variant_kind == "universal-vtt" or is_vtt_data(s.filename))
            for s in siblings
        ):
            raise HTTPException(400, "This map is already linked to a Universal VTT file")

    # Nothing below needs the database, and measuring and encoding a large
    # battlemap can take seconds (issue #782).
    release_connection(db)

    info, grid = export_grid(m, is_vtt)

    try:
        mtime = int(os.path.getmtime(m.filepath))
    except OSError:
        mtime = 0
    # Hash the DB-sourced filepath plus the grid, never user input, so no
    # tainted data reaches the filesystem path.
    # The authored geometry is part of the identity of the export: editing a
    # wall must not serve the previously cached file. Hashed as its canonical
    # JSON so the key stays a fixed length whatever the map holds.
    # An unedited .uvtt exports the geometry it already carries, matching what
    # the editor shows when opening it. Once saved, `vtt_data` is the truth.
    export_doc = m.vtt_data
    if is_vtt and export_doc is None:
        try:
            export_doc = vtt_authoring_doc(m.filepath)
        except ValueError:
            export_doc = None
    doc_key = hashlib.sha1(
        json.dumps(export_doc or {}, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()[:16]
    key = f"{m.filepath}:{mtime}:{grid['width']}x{grid['height']}@{grid['px']}:{doc_key}"
    cache_path = os.path.join(
        PAGE_CACHE_DIR, f"uvtt_{hashlib.sha1(key.encode()).hexdigest()[:16]}.uvtt"
    )
    if os.path.exists(cache_path):
        with open(cache_path, "rb") as f:
            payload = f.read()
    else:
        # A .uvtt hands its own base64 picture straight through: there is no
        # file for Pillow to open, and re-encoding an already-web-ready image
        # would only cost quality.
        image_b64 = None
        if is_vtt:
            try:
                image_b64 = base64.b64encode(vtt_image_bytes(m.filepath)).decode("ascii")
            except ValueError as e:
                raise HTTPException(400, str(e)) from None
        payload = json.dumps(build_uvtt(m.filepath, grid, export_doc, image_b64)).encode("utf-8")
        try:
            with open(cache_path, "wb") as f:
                f.write(payload)
        except OSError as e:  # a full or read-only cache must not fail the export
            logger.warning(f"Could not cache UVTT export: {e}")

    # Slugify the stem only, then append the extension: slugify strips the dot,
    # so slugifying the whole filename would yield "the-villageuvtt" -- no
    # extension at all, which the browser then saves as a .json.
    name = f"{slugify(Path(m.filename).stem) or 'map'}.uvtt"
    return Response(
        content=payload,
        # Not application/json: this is a file to save, not an API payload, and
        # a JSON content type makes the browser offer it as .json.
        media_type="application/octet-stream",
        headers={"Content-Disposition": content_disposition(name)},
    )


def get_map_authoring(
    map_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """The authored walls/portals/lights for a map, for the editor to load.

    Returns the resolved grid alongside the geometry so the editor can draw its
    overlay without a second request, and reports the pixels_per_grid the
    geometry was *authored* at. When that disagrees with the map's current grid,
    the stored coordinates no longer line up with the image -- the editor warns
    rather than silently redrawing walls in the wrong place.
    """
    m = _load_accessible_map(map_id, current_user, db)
    is_vtt = is_vtt_data(m.filename)
    info = map_image_info(m.filepath, m.relative_path, (m.grid_width, m.grid_height, m.grid_px))
    # A .uvtt's raster is base64 inside the envelope, so nothing at the path can
    # be measured and `info` comes back with no dimensions. The editor sizes its
    # canvas and grid overlay from these, so measure the embedded image instead.
    if is_vtt and not info.get("pixel_width"):
        px_w, px_h = vtt_image_size(m.filepath)
        if px_w:
            info = {**info, "pixel_width": px_w, "pixel_height": px_h}
    grid = resolve_grid(m, info)
    # The file states its own cell size. Trust it over a detected or defaulted
    # one -- it is what the geometry inside was authored against, so anything
    # else would draw the file's own walls onto a grid they do not fit. A manual
    # override still wins: that is the user correcting the file.
    if is_vtt and grid["source"] != "manual":
        try:
            meta = vtt_metadata(m.filepath)
        except ValueError:
            meta = {}
        file_px = meta.get("pixels_per_grid")
        # The same floor a manual grid has: a file claiming a sub-pixel cell
        # would otherwise scale the OTFBM background up by thousands.
        if isinstance(file_px, (int, float)) and file_px >= MIN_SOURCE_PX:
            px_w, px_h = info.get("pixel_width"), info.get("pixel_height")
            grid = {
                "width": round2(px_w / file_px) if px_w else meta.get("grid_width") or 0.0,
                "height": round2(px_h / file_px) if px_h else meta.get("grid_height") or 0.0,
                "px": float(file_px),
                "source": "vtt",
            }
    doc = m.vtt_data or None

    # A Universal VTT map opens on its own geometry. Editing one means editing
    # what the file already holds, so an unedited .uvtt seeds the document from
    # the file rather than presenting a blank overlay over drawn walls. Once the
    # GM saves, `vtt_data` is the truth and the file is no longer consulted --
    # otherwise a deliberately emptied document would refill itself on reload.
    seeded = False
    if is_vtt and doc is None:
        try:
            doc = vtt_authoring_doc(m.filepath)
            seeded = doc is not None
        except ValueError:
            doc = None
    # A .uvtt carries its picture as base64 inside the envelope, so the editor
    # has to draw against the decoding endpoint rather than the page renderer.
    image_url = f"/maps/{m.id}/vtt/image" if is_vtt else f"/maps/{m.id}/page/1"

    return {
        "map_id": m.id,
        "filename": m.filename,
        "pixel_width": info.get("pixel_width"),
        "pixel_height": info.get("pixel_height"),
        "grid": {
            "width": grid["width"],
            "height": grid["height"],
            "cell_px": grid["px"],
            "source": grid["source"],
        },
        "data": doc,
        "image_url": image_url,
        "is_vtt": is_vtt,
        # True when the geometry came from the file and has never been saved:
        # the editor says so, since "save" will then move authorship into
        # Grimoire rather than back into the user's file.
        "seeded_from_file": seeded,
        **doc_counts(doc),
    }


def update_map_authoring(
    map_id: str,
    payload: VttAuthoringUpdate,
    current_user: CurrentUser = Depends(require_gm_or_admin),
    db: Session = Depends(get_db),
):
    """Replace a map's authored Universal VTT geometry.

    A whole-document PUT rather than per-feature routes: the editor holds the
    entire drawing in memory and one atomic replace is what "save" means there.

    Nothing is written to the library -- this only updates the map row. The
    .uvtt itself is built on demand by the export endpoint, so the user's own
    files are never modified and no sidecar appears beside them.
    """
    m = db.query(GenericMap).filter_by(id=map_id).first()
    if not m:
        raise HTTPException(404)
    assert_shelf_readable(db, current_user, "map", m.id)
    try:
        doc = normalize_vtt_data(payload.data.model_dump() if payload.data else None)
    except VttDataError as e:
        raise HTTPException(400, str(e)) from None
    m.vtt_data = doc
    db.commit()
    return {"status": "ok", **doc_counts(doc)}


def get_map_vtt_data(
    map_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Grid, wall, portal, and light counts parsed from a Universal VTT file."""
    m = _load_accessible_map(map_id, current_user, db)
    if not is_vtt_data(m.filename):
        raise HTTPException(400, "Not a Universal VTT map")
    try:
        return vtt_metadata(m.filepath)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None


def serve_map_thumbnail(
    map_id: str,
    request: Request,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    m = db.query(GenericMap).filter_by(id=map_id).first()
    if not m:
        raise HTTPException(404)
    assert_media_access(db, current_user, "map", m.id)
    # A gallery of thousands of maps hits this route once per visible card, so an
    # uncached response means the whole grid is re-downloaded on every visit and
    # every scroll back. The ETag carries the content token (not the path-derived
    # filename, which cannot tell a replaced image from the original), so a client
    # holding a stale thumbnail still finds out — mirroring books' cover route.
    etag = f'"{content_token(m.content_hash, m.filepath)}"'
    if etag_matches(request, etag):
        return Response(status_code=304, headers={"ETag": etag, **_THUMBNAIL_CACHE_HEADERS})
    headers = {**_THUMBNAIL_CACHE_HEADERS, "ETag": etag}
    title = Path(m.filename).stem.replace("_", " ").replace("-", " ")
    slug = slugify(title)
    fhash = hashlib.md5(m.filepath.encode()).hexdigest()[:8]
    thumb_path = os.path.join(THUMB_DIR, "maps", f"{slug}_{fhash}.webp")
    if os.path.exists(thumb_path):
        return serve_user_file(thumb_path, "image/webp", headers=headers)
    # See the token route: a file renamed since it was indexed has its thumbnail
    # under the old filename stem, and the path hash is what still finds it.
    matches = glob.glob(os.path.join(THUMB_DIR, "maps", f"*_{fhash}.webp"))
    if matches:
        return serve_user_file(matches[0], "image/webp", headers=headers)
    _clear_stale_thumbnail_flag(db, m)
    raise HTTPException(404)


def update_map(
    map_id: str,
    data: MapUpdate,
    current_user: CurrentUser = Depends(require_gm_or_admin),
    db: Session = Depends(get_db),
):
    m = db.query(GenericMap).filter_by(id=map_id).first()
    if not m:
        raise HTTPException(404)
    assert_shelf_readable(db, current_user, "map", m.id)
    payload = data.model_dump(exclude_none=True)
    # A grid field sent explicitly as 0 means "drop the override and go back to
    # detection". The validator normalises that 0 to None, which exclude_none
    # would then swallow, so the clear is re-applied from the raw request fields.
    sent = data.model_fields_set
    for field in ("grid_width", "grid_height", "grid_px"):
        if field in sent and getattr(data, field) is None:
            payload[field] = None
    bulk_service.apply_updates(db, "map", m, payload)
    db.commit()

    # Advisory only: an implausible grid is still saved, because some maps
    # genuinely have one. The UI surfaces this as a confirmable notice.
    warning = None
    if m.grid_width and m.grid_height:
        info = map_image_info(m.filepath, m.relative_path)
        warning = check_grid_plausible(
            info.get("pixel_width"), info.get("pixel_height"), m.grid_width, m.grid_height
        )
    return {"status": "ok", "grid_warning": warning}


def bulk_update_maps(
    data: MapBulkUpdate,  # type: ignore[valid-type]
    current_user: CurrentUser = Depends(require_gm_or_admin),
    db: Session = Depends(get_db),
):
    """Apply per-map edits for a whole selection in one transaction (issue #270)."""
    return bulk_service.run_bulk_update(
        db,
        "map",
        list(data.items),  # type: ignore[attr-defined]
        payload_for=lambda item: item.model_dump(exclude_none=True, exclude={"id"}),
        scope=shelf_scope(db, current_user, "map"),
        not_found_detail="Map not found",
    )


def bulk_add_map_tags(
    data: BulkAddTags,
    current_user: CurrentUser = Depends(require_gm_or_admin),
    db: Session = Depends(get_db),
):
    """Additively tag a whole selection of maps in one transaction."""
    return bulk_service.run_bulk_add_tags(
        db,
        "map",
        data.ids,
        data.tags,
        scope=shelf_scope(db, current_user, "map"),
        not_found_detail="Map not found",
    )


def bulk_update_map_folders(
    data: BulkFolderTags,
    _: CurrentUser = Depends(require_gm_or_admin),
    db: Session = Depends(get_db),
):
    """Set tags on many map folders in one transaction."""
    folders = []
    for entry in data.folders:
        internals = tag_service.upsert_folder_tags(
            db, MapFolder, entry.path, entry.tags, category="map"
        )
        folders.append({"path": entry.path, "tags": internals})
    db.commit()
    return {"folders": folders}
