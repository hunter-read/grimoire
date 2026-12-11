"""Token CRUD, file-serving, and folder-tagging endpoints."""
import glob
import hashlib
import os
from pathlib import Path

from PIL import Image as PILImage  # type: ignore[import-untyped]

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session
from fastapi.responses import Response

from .._user_files import serve_user_file
from ...config import _THUMBNAIL_CACHE_HEADERS, THUMB_DIR, get_db, release_connection
from ...models import Token, TokenFolder
from ...models.base import utc_iso
from ...services import bulk_service, tag_service, variants
from ...services.token_frames import frame_folder_paths
from ...services.browse.media import MediaBrowse, MediaBrowser
from ...services.browse.paths import gallery_folder
from ...services.content_cache import content_token
from ...file_cache import etag_matches
from ...auth import require_gm_or_admin, get_current_user, CurrentUser
from ...indexer import TOKEN_VIDEO_EXTS, archive_ext, archive_mime, map_video_mime, slugify
from .._browse import MAX_MEDIA_LIMIT, MAX_OFFSET, media_browse_params
from .._bulk_schemas import BulkAddTags, BulkFolderTags
from ...services.media.access import (
    assert_media_access,
    assert_shelf_readable,
    guest_visible_variants,
    shelf_scope,
)
from .._thumbnails import clear_stale_thumbnail_flag as _clear_stale_thumbnail_flag
from ...services.media.access import allow_explicit
from ._schemas import FolderTagsUpdate, TokenBulkUpdate, TokenUpdate


def _is_video(filename: str) -> bool:
    """True for an animated token, which the browser plays rather than draws."""
    return not archive_ext(filename) and Path(filename).suffix.lower() in TOKEN_VIDEO_EXTS

router = APIRouter()


def list_tokens(
    limit: int = Query(MAX_MEDIA_LIMIT, ge=1, le=MAX_MEDIA_LIMIT),
    offset: int = Query(0, ge=0, le=MAX_OFFSET),
    params: MediaBrowse = Depends(media_browse_params),
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    # Filtering, ordering and the folder scope all run in SQL (issue #221); see
    # services/browse/media.py.
    browser = MediaBrowser(
        db, "token", current_user, hide_explicit=not allow_explicit(db, current_user.id)
    )
    total, tokens = browser.page(params, limit, offset)
    token_tags = tag_service.display_tags_for_resources(db, "token", [t.id for t in tokens])
    vcounts = variants.variant_counts(db, Token, [t.id for t in tokens])
    vkinds = variants.variant_kinds(db, Token, [t.id for t in tokens])
    return {
        "total": total,
        "tokens": [
            {
                "id": t.id,
                "filename": t.filename,
                "relative_path": t.relative_path,
                "description": t.description,
                "tags": token_tags.get(t.id, []),
                "file_size": t.file_size,
                "has_thumbnail": t.has_thumbnail,
                "is_explicit": bool(t.is_explicit),
                "is_missing": bool(t.is_missing),
                "variant_count": vcounts.get(t.id, 0),
                "variant_kinds": vkinds.get(t.id, []),
                "is_archive": bool(archive_ext(t.filename)),
                "is_video": _is_video(t.filename),
                "added_at": utc_iso(t.added_at),
            }
            for t in tokens
        ],
    }


def list_token_groups(
    params: MediaBrowse = Depends(media_browse_params),
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Every folder holding tokens that match the filters, with how many."""
    browser = MediaBrowser(
        db, "token", current_user, hide_explicit=not allow_explicit(db, current_user.id)
    )
    total, groups = browser.groups(params)
    return {"total": total, "groups": groups}

def list_token_index(
    params: MediaBrowse = Depends(media_browse_params),
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Where each letter (or added month) starts in the flat list of tokens."""
    browser = MediaBrowser(
        db, "token", current_user, hide_explicit=not allow_explicit(db, current_user.id)
    )
    return {"entries": browser.index(params)}


def list_token_folders(db: Session = Depends(get_db)):
    folders = db.query(TokenFolder).all()
    return {
        "folders": [
            {"path": f.path, "tags": tag_service.folder_display_tags(db, f.tags or [])}
            for f in folders
        ],
        # Which of the token folders hold editor frames. A separate list because
        # `folders` only covers folders someone has tagged, and a frame folder
        # declares itself on disk rather than through tags.
        "frame_folders": frame_folder_paths(),
    }


def update_token_folder(
    data: FolderTagsUpdate,
    _: CurrentUser = Depends(require_gm_or_admin),
    db: Session = Depends(get_db),
):
    internals = tag_service.upsert_folder_tags(
        db, TokenFolder, data.path, data.tags, category="token"
    )
    db.commit()
    return {"path": data.path, "tags": internals}


def get_token(
    token_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    t = db.query(Token).filter_by(id=token_id).first()
    if not t:
        raise HTTPException(404)
    assert_media_access(db, current_user, "token", t.id, is_explicit=bool(t.is_explicit))
    # A file read from a book shelf keeps its whole folder path (issue #1008).
    folder_path = gallery_folder(t.relative_path)
    folder = db.query(TokenFolder).filter_by(path=folder_path).first()

    is_archive = bool(archive_ext(t.filename))
    is_video = _is_video(t.filename)
    if is_archive or is_video:
        # Archives are opaque blobs, and Pillow cannot read a video: there is
        # no image to measure.
        pixel_width, pixel_height = None, None
    else:
        try:
            img = PILImage.open(t.filepath)
            pixel_width, pixel_height = img.size
            img.close()
        except Exception:
            pixel_width, pixel_height = None, None

    variant_parent, siblings = variants.family_for(db, Token, t)
    siblings = guest_visible_variants(db, current_user, "token", t.id, siblings)
    return {
        "id": t.id,
        "filename": t.filename,
        "relative_path": t.relative_path,
        "folder_path": folder_path,
        "source_system_id": t.source_system_id,
        "folder_tags": tag_service.folder_display_tags(db, folder.tags if folder else []),
        "description": t.description,
        "tags": tag_service.display_tags_for_resource(db, "token", t.id),
        "file_size": t.file_size,
        "has_thumbnail": t.has_thumbnail,
        "is_explicit": bool(t.is_explicit),
        "is_missing": bool(t.is_missing),
        "is_archive": is_archive,
        "is_video": is_video,
        "added_at": utc_iso(t.added_at),
        "pixel_width": pixel_width,
        "pixel_height": pixel_height,
        "variant_parent_id": t.variant_parent_id,
        "variant_kind": t.variant_kind or "",
        "variant_label": t.variant_label or "",
        "variant_main_id": variant_parent.id,
        **variants.main_fields(variant_parent),
        "variants": [variants.serialize_variant(v) for v in siblings],
    }


def serve_token_file(
    token_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    t = db.query(Token).filter_by(id=token_id).first()
    if not t:
        raise HTTPException(404)
    assert_media_access(db, current_user, "token", t.id, is_explicit=bool(t.is_explicit))
    if not os.path.exists(t.filepath):
        if not t.is_missing:
            t.is_missing = True
            db.commit()
        raise HTTPException(404, "File not found on disk")
    arc_ext = archive_ext(t.filename)
    if arc_ext:
        media = archive_mime(arc_ext)
    else:
        ext = Path(t.filepath).suffix.lower()
        # An animated token needs a video type, or <video> will not play it.
        media = map_video_mime(ext) or f"image/{ext[1:]}"
    # A large file can take minutes to send; don't hold a pooled connection
    # through it.
    release_connection(db)
    # An animated token is played in place (LoopingVideoPane points a <video
    # src> here), so like an animated map it carries no attachment hint.
    inline = media.startswith("video/")
    return serve_user_file(t.filepath, media, filename=None if inline else t.filename)


def serve_token_thumbnail(
    token_id: str,
    request: Request,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    t = db.query(Token).filter_by(id=token_id).first()
    if not t:
        raise HTTPException(404)
    assert_media_access(db, current_user, "token", t.id, is_explicit=bool(t.is_explicit))
    # See the note on maps' thumbnail route: a token grid is denser still, so an
    # uncached response is the dominant cost of opening the page.
    etag = f'"{content_token(t.content_hash, t.filepath)}"'
    if etag_matches(request, etag):
        return Response(status_code=304, headers={"ETag": etag, **_THUMBNAIL_CACHE_HEADERS})
    headers = {**_THUMBNAIL_CACHE_HEADERS, "ETag": etag}
    title = Path(t.filename).stem.replace("_", " ").replace("-", " ")
    slug = slugify(title)
    fhash = hashlib.md5(t.filepath.encode()).hexdigest()[:8]
    thumb_path = os.path.join(THUMB_DIR, "tokens", f"{slug}_{fhash}.webp")
    if os.path.exists(thumb_path):
        return serve_user_file(thumb_path, "image/webp", headers=headers)
    # The slug half of the name is the filename as it was at index time, so a
    # file renamed since then has its thumbnail on disk under the old stem. The
    # path hash still identifies it, so fall back to that rather than reporting
    # no thumbnail for an image that is sitting right there (mirrors the book
    # cover route, issue #421).
    matches = glob.glob(os.path.join(THUMB_DIR, "tokens", f"*_{fhash}.webp"))
    if matches:
        return serve_user_file(matches[0], "image/webp", headers=headers)
    _clear_stale_thumbnail_flag(db, t)
    raise HTTPException(404)


def update_token(
    token_id: str,
    data: TokenUpdate,
    current_user: CurrentUser = Depends(require_gm_or_admin),
    db: Session = Depends(get_db),
):
    t = db.query(Token).filter_by(id=token_id).first()
    if not t:
        raise HTTPException(404)
    assert_shelf_readable(db, current_user, "token", t.id)
    bulk_service.apply_updates(db, "token", t, data.model_dump(exclude_none=True))
    db.commit()
    return {"status": "ok"}


def bulk_update_tokens(
    data: TokenBulkUpdate,  # type: ignore[valid-type]
    current_user: CurrentUser = Depends(require_gm_or_admin),
    db: Session = Depends(get_db),
):
    """Apply per-token edits for a whole selection in one transaction (issue #270).

    Replaces the frontend's N-way PATCH fan-out, which raced on tag creation and
    returned intermittent 500s.
    """
    return bulk_service.run_bulk_update(
        db,
        "token",
        list(data.items),  # type: ignore[attr-defined]
        payload_for=lambda item: item.model_dump(exclude_none=True, exclude={"id"}),
        scope=shelf_scope(db, current_user, "token"),
        not_found_detail="Token not found",
    )


def bulk_add_token_tags(
    data: BulkAddTags,
    current_user: CurrentUser = Depends(require_gm_or_admin),
    db: Session = Depends(get_db),
):
    """Additively tag a whole selection of tokens in one transaction."""
    return bulk_service.run_bulk_add_tags(
        db,
        "token",
        data.ids,
        data.tags,
        scope=shelf_scope(db, current_user, "token"),
        not_found_detail="Token not found",
    )


def bulk_update_token_folders(
    data: BulkFolderTags,
    _: CurrentUser = Depends(require_gm_or_admin),
    db: Session = Depends(get_db),
):
    """Set tags on many token folders in one transaction."""
    folders = []
    for entry in data.folders:
        internals = tag_service.upsert_folder_tags(
            db, TokenFolder, entry.path, entry.tags, category="token"
        )
        folders.append({"path": entry.path, "tags": internals})
    db.commit()
    return {"folders": folders}
