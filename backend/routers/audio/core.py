"""Audio CRUD, file-serving, and folder-tagging endpoints."""
import os
from pathlib import Path
from typing import Optional

from fastapi import Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session
from fastapi.responses import Response

from .._user_files import serve_user_file
from ...config import _THUMBNAIL_CACHE_HEADERS, get_db, release_connection
from ...file_cache import etag_matches
from ...models import Audio, AudioFolder
from ...security import INERT_DOCUMENT_HEADERS
from ...models.base import utc_iso
from ...services import bulk_service, tag_service, variants
from ...services.browse.media import MediaBrowse, MediaBrowser
from ...services.browse.paths import gallery_folder
from ...auth import require_gm_or_admin, get_current_user, CurrentUser
from ...indexer import (
    _extract_embedded_art,
    _find_folder_artwork,
    archive_ext,
    archive_mime,
    read_chapters,
)
from .._browse import MAX_MEDIA_LIMIT, MAX_OFFSET, media_browse_params
from .._bulk_schemas import BulkAddTags, BulkFolderTags
from ...services.media.audio import AUDIO_MIME
from ...services.media.audio_artwork import (
    ArtworkSize,
    SmallArtwork,
    small_cover,
    small_embedded,
)
from ...services.media.maps import sniff_image_mime
from ...services.media.access import (
    assert_media_access,
    assert_shelf_readable,
    guest_visible_variants,
    shelf_scope,
)
from ._schemas import AudioBulkUpdate, AudioUpdate, FolderTagsUpdate


def _serialize(a: Audio, tags: list[str] | None = None) -> dict:
    return {
        "id": a.id,
        "filename": a.filename,
        "relative_path": a.relative_path,
        "description": a.description,
        "tags": tags if tags is not None else [],
        "duration": a.duration or 0.0,
        "title": a.title or "",
        "artist": a.artist or "",
        "album": a.album or "",
        # Null both for "no tag" (stored as 0) and "not read yet" (NULL).
        "track_number": a.track_number or None,
        "disc_number": a.disc_number or None,
        "has_artwork": bool(a.has_artwork),
        # True only for a cover set through the UI (issue #286) — lets the editor
        # offer "remove cover" without mistaking folder/embedded art for one.
        "has_cover": bool(a.cover_image),
        "file_size": a.file_size,
        "is_missing": bool(a.is_missing),
        "is_archive": bool(archive_ext(a.filename)),
        "added_at": utc_iso(a.added_at),
    }


def list_audio(
    limit: int = Query(MAX_MEDIA_LIMIT, ge=1, le=MAX_MEDIA_LIMIT),
    offset: int = Query(0, ge=0, le=MAX_OFFSET),
    params: MediaBrowse = Depends(media_browse_params),
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    # Filtering, ordering and the folder scope all run in SQL (issue #221); see
    # services/browse/media.py.
    browser = MediaBrowser(db, "audio", current_user, hide_explicit=False)
    total, tracks = browser.page(params, limit, offset)
    audio_tags = tag_service.display_tags_for_resources(db, "audio", [a.id for a in tracks])
    vcounts = variants.variant_counts(db, Audio, [a.id for a in tracks])
    vkinds = variants.variant_kinds(db, Audio, [a.id for a in tracks])
    return {
        "total": total,
        "audio": [
            {
                **_serialize(a, tags=audio_tags.get(a.id, [])),
                "variant_count": vcounts.get(a.id, 0),
                "variant_kinds": vkinds.get(a.id, []),
            }
            for a in tracks
        ],
    }


def list_audio_groups(
    params: MediaBrowse = Depends(media_browse_params),
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Every folder holding tracks that match the filters, with how many."""
    browser = MediaBrowser(db, "audio", current_user, hide_explicit=False)
    total, groups = browser.groups(params)
    return {"total": total, "groups": groups}

def list_audio_index(
    params: MediaBrowse = Depends(media_browse_params),
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Where each letter (or added month) starts in the flat list of tracks."""
    browser = MediaBrowser(
        db, "audio", current_user, hide_explicit=False
    )
    return {"entries": browser.index(params)}


def list_audio_folders(db: Session = Depends(get_db)):
    folders = db.query(AudioFolder).all()
    return {
        "folders": [
            {"path": f.path, "tags": tag_service.folder_display_tags(db, f.tags or [])}
            for f in folders
        ]
    }


def update_audio_folder(
    data: FolderTagsUpdate,
    _: CurrentUser = Depends(require_gm_or_admin),
    db: Session = Depends(get_db),
):
    internals = tag_service.upsert_folder_tags(
        db, AudioFolder, data.path, data.tags, category="audio"
    )
    db.commit()
    return {"path": data.path, "tags": internals}


def get_audio(
    audio_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    a = db.query(Audio).filter_by(id=audio_id).first()
    if not a:
        raise HTTPException(404)
    assert_media_access(db, current_user, "audio", a.id)
    # A file read from a book shelf keeps its whole folder path (issue #1008).
    folder_path = gallery_folder(a.relative_path)
    folder = db.query(AudioFolder).filter_by(path=folder_path).first()
    variant_parent, siblings = variants.family_for(db, Audio, a)
    siblings = guest_visible_variants(db, current_user, "audio", a.id, siblings)
    return {
        **_serialize(a, tags=tag_service.display_tags_for_resource(db, "audio", a.id)),
        "folder_path": folder_path,
        "source_system_id": a.source_system_id,
        "folder_tags": tag_service.folder_display_tags(db, folder.tags if folder else []),
        "variant_parent_id": a.variant_parent_id,
        "variant_kind": a.variant_kind or "",
        "variant_label": a.variant_label or "",
        "variant_main_id": variant_parent.id,
        **variants.main_fields(variant_parent),
        "variants": [variants.serialize_variant(v) for v in siblings],
    }


def get_audio_chapters(
    audio_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Chapter markers embedded in the track (audiobooks, issue #564).

    Read from the file on request rather than stored at scan time: only the
    player asks, once per track it loads, and the read seeks past the audio.
    """
    a = db.query(Audio).filter_by(id=audio_id).first()
    if not a:
        raise HTTPException(404)
    assert_media_access(db, current_user, "audio", a.id)
    if archive_ext(a.filename) or not os.path.exists(a.filepath):
        return {"chapters": []}
    return {"chapters": read_chapters(a.filepath)}


def serve_audio_file(
    audio_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    a = db.query(Audio).filter_by(id=audio_id).first()
    if not a:
        raise HTTPException(404)
    assert_media_access(db, current_user, "audio", a.id)
    if not os.path.exists(a.filepath):
        if not a.is_missing:
            a.is_missing = True
            db.commit()
        raise HTTPException(404, "File not found on disk")
    arc_ext = archive_ext(a.filename)
    if arc_ext:
        media = archive_mime(arc_ext)
    else:
        ext = Path(a.filepath).suffix.lower()
        media = AUDIO_MIME.get(ext, "application/octet-stream")
    # FileResponse honours HTTP Range requests, so browsers can seek/stream.
    # A track streams for as long as it plays; don't hold a pooled connection
    # through it.
    release_connection(db)
    return serve_user_file(a.filepath, media, filename=a.filename)


def _serve_small_artwork(request: Request, art: SmallArtwork) -> Response:
    headers = {**_THUMBNAIL_CACHE_HEADERS, "ETag": art.etag}
    if etag_matches(request, art.etag):
        return Response(status_code=304, headers=headers)
    image = art.render()
    if image is None:
        raise HTTPException(404)
    return Response(image, media_type="image/webp", headers=headers)


# Picture types a cover's own bytes don't name to ``sniff_image_mime``.
_DECLARED_PICTURES = frozenset({"image/svg+xml", "image/avif", "image/tiff"})


def _picture_mime(data: bytes, declared: str) -> Optional[str]:
    """The type to serve an embedded cover as, or None when it is not a picture.

    Read from the bytes: a tag's own word is whatever wrote the file put there,
    and is often wrong (``image/jpg``, or PNG for a JPEG).
    """
    sniffed = sniff_image_mime(data)
    if sniffed.startswith("image/"):
        return sniffed
    if data.startswith(b"BM"):
        return "image/bmp"
    declared = (declared or "").split(";")[0].strip().lower()
    return declared if declared in _DECLARED_PICTURES else None


def serve_audio_artwork(
    audio_id: str,
    request: Request,
    size: Optional[ArtworkSize] = Query(
        None, description="`thumb` for a small WebP copy; the original without it"
    ),
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    a = db.query(Audio).filter_by(id=audio_id).first()
    if not a:
        raise HTTPException(404)
    assert_media_access(db, current_user, "audio", a.id)
    # A cover set through the UI wins: it is the only one of the three the user
    # actually chose (issue #286). Then folder art, then embedded album art.
    from .covers import resolve_cover_file

    chosen = resolve_cover_file(a)
    filepath = a.filepath
    # The rest is file work: reading, and shrinking, an image.
    release_connection(db)
    cover = chosen or _find_folder_artwork(os.path.dirname(filepath))
    if cover and os.path.exists(cover):
        ext = Path(cover).suffix.lower().lstrip(".")
        # An SVG is already small and scales itself: it is served as it is, with
        # the headers that keep it inert.
        if size and ext != "svg" and (art := small_cover(cover, size)):
            return _serve_small_artwork(request, art)
        return serve_user_file(cover, f"image/{'jpeg' if ext == 'jpg' else ext}")
    if size and (art := small_embedded(filepath, size)):
        return _serve_small_artwork(request, art)
    embedded = _extract_embedded_art(filepath)
    if embedded:
        data, declared = embedded
        mime = _picture_mime(data, declared)
        if mime:
            return Response(content=data, media_type=mime, headers=INERT_DOCUMENT_HEADERS)
    raise HTTPException(404)


def update_audio(
    audio_id: str,
    data: AudioUpdate,
    current_user: CurrentUser = Depends(require_gm_or_admin),
    db: Session = Depends(get_db),
):
    a = db.query(Audio).filter_by(id=audio_id).first()
    if not a:
        raise HTTPException(404)
    assert_shelf_readable(db, current_user, "audio", a.id)
    bulk_service.apply_updates(db, "audio", a, data.model_dump(exclude_none=True))
    db.commit()
    return {"status": "ok"}


def bulk_update_audio(
    data: AudioBulkUpdate,  # type: ignore[valid-type]
    current_user: CurrentUser = Depends(require_gm_or_admin),
    db: Session = Depends(get_db),
):
    """Apply per-track edits for a whole selection in one transaction (issue #270)."""
    return bulk_service.run_bulk_update(
        db,
        "audio",
        list(data.items),  # type: ignore[attr-defined]
        payload_for=lambda item: item.model_dump(exclude_none=True, exclude={"id"}),
        scope=shelf_scope(db, current_user, "audio"),
        not_found_detail="Audio not found",
    )


def bulk_add_audio_tags(
    data: BulkAddTags,
    current_user: CurrentUser = Depends(require_gm_or_admin),
    db: Session = Depends(get_db),
):
    """Additively tag a whole selection of audio tracks in one transaction."""
    return bulk_service.run_bulk_add_tags(
        db,
        "audio",
        data.ids,
        data.tags,
        scope=shelf_scope(db, current_user, "audio"),
        not_found_detail="Audio not found",
    )


def bulk_update_audio_folders(
    data: BulkFolderTags,
    _: CurrentUser = Depends(require_gm_or_admin),
    db: Session = Depends(get_db),
):
    """Set tags on many audio folders in one transaction."""
    folders = []
    for entry in data.folders:
        internals = tag_service.upsert_folder_tags(
            db, AudioFolder, entry.path, entry.tags, category="audio"
        )
        folders.append({"path": entry.path, "tags": internals})
    db.commit()
    return {"folders": folders}
