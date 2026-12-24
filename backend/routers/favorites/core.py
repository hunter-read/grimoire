"""Favorites CRUD endpoints."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from ...config import get_db
from ...auth import get_current_user, CurrentUser
from ...models import Favorite, Book, GenericMap, Token, Audio, Model3D, GameSystem
from ...services import access_control, tag_service
from ...services.books.explicit import browsable_books, hides_explicit
from ...services.systems import resolve_cover_book_ids
from ...services.media import book_folders
from ..systems.covers import has_cover_file
from ._schemas import FavoriteIn

router = APIRouter()

# A "tag" favorite is keyed by the tag's internal string (not a row id).
VALID_TYPES = {"book", "map", "token", "audio", "model", "system", "tag"}


def list_favorites(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(Favorite).filter_by(user_id=user.id).order_by(Favorite.created_at).all()
    # The ORM row, not the token payload: grant lookups query against it.
    access_user = access_control.load_user(db, user)

    book_ids = [r.item_id for r in rows if r.item_type == "book"]
    map_ids = [r.item_id for r in rows if r.item_type == "map"]
    token_ids = [r.item_id for r in rows if r.item_type == "token"]
    audio_ids = [r.item_id for r in rows if r.item_type == "audio"]
    model_ids = [r.item_id for r in rows if r.item_type == "model"]
    system_ids = [r.item_id for r in rows if r.item_type == "system"]
    tag_internals = [r.item_id for r in rows if r.item_type == "tag"]

    # A favourited book that later becomes restricted drops out of the list
    # rather than 404ing when opened (issue #258).
    books = {
        b.id: b
        for b in browsable_books(
            db, db.query(Book).filter(Book.id.in_(book_ids)), access_user
        )
    }
    # Maps, tokens and tracks read from a book folder answer to that shelf the
    # same way (issue #1008).
    def _shelved(model, ids):
        q = db.query(model).filter(model.id.in_(ids))
        return {r.id: r for r in book_folders.narrow(db, access_user, q, model)}

    maps = _shelved(GenericMap, map_ids)
    tokens = _shelved(Token, token_ids)
    audio = _shelved(Audio, audio_ids)
    models = {m.id: m for m in db.query(Model3D).filter(Model3D.id.in_(model_ids))}
    systems = {
        s.id: s
        for s in access_control.visible_systems(
            db, db.query(GameSystem).filter(GameSystem.id.in_(system_ids)), access_user
        )
    }
    if hides_explicit(db, user):
        tokens, models, systems = (
            {k: v for k, v in found.items() if not v.is_explicit}
            for found in (tokens, models, systems)
        )
    tag_meta = tag_service.tags_meta_for_internals(db, tag_internals, user=access_user)

    if user.role == "guest":
        # A guest's favourites resolve only to what is shared into their
        # campaign: favouriting an arbitrary id must not turn this list into a
        # way to read its name (issue #519). Systems and tags are library
        # browsing, which guests have no access to at all.
        from ...services.campaigns.access import user_can_access_resource

        def _shared(rtype: str, found: dict) -> dict:
            return {
                k: v for k, v in found.items() if user_can_access_resource(db, user.id, rtype, k)
            }

        books = _shared("book", books)
        maps = _shared("map", maps)
        tokens = _shared("token", tokens)
        audio = _shared("audio", audio)
        models = _shared("model", models)
        systems = {}
        tag_meta = {}

    # Shared tags (display strings) for the media types that surface them.
    map_tags = tag_service.display_tags_for_resources(db, "map", map_ids)
    token_tags = tag_service.display_tags_for_resources(db, "token", token_ids)
    audio_tags = tag_service.display_tags_for_resources(db, "audio", audio_ids)
    model_tags = tag_service.display_tags_for_resources(db, "model", model_ids)
    system_covers = resolve_cover_book_ids(db, systems.values(), access_user)

    enriched = []
    for r in rows:
        if r.item_type == "book" and r.item_id in books:
            b = books[r.item_id]
            enriched.append(
                {
                    "item_type": "book",
                    "item_id": b.id,
                    "title": b.title,
                    "category": b.category,
                    "has_thumbnail": b.has_thumbnail,
                    "page_count": b.page_count,
                    "indexed": b.indexed,
                    "index_failed": b.index_failed,
                }
            )
        elif r.item_type == "map" and r.item_id in maps:
            m = maps[r.item_id]
            enriched.append(
                {
                    "item_type": "map",
                    "item_id": m.id,
                    "filename": m.filename,
                    "has_thumbnail": m.has_thumbnail,
                    "file_size": m.file_size,
                    "tags": map_tags.get(m.id, []),
                }
            )
        elif r.item_type == "token" and r.item_id in tokens:
            t = tokens[r.item_id]
            enriched.append(
                {
                    "item_type": "token",
                    "item_id": t.id,
                    "filename": t.filename,
                    "has_thumbnail": t.has_thumbnail,
                    "file_size": t.file_size,
                    "tags": token_tags.get(t.id, []),
                }
            )
        elif r.item_type == "audio" and r.item_id in audio:
            a = audio[r.item_id]
            enriched.append(
                {
                    "item_type": "audio",
                    "item_id": a.id,
                    "filename": a.filename,
                    "title": a.title or "",
                    "duration": a.duration or 0.0,
                    "has_artwork": bool(a.has_artwork),
                    "file_size": a.file_size,
                    "tags": audio_tags.get(a.id, []),
                }
            )
        elif r.item_type == "model" and r.item_id in models:
            model3d = models[r.item_id]
            enriched.append(
                {
                    "item_type": "model",
                    "item_id": model3d.id,
                    "filename": model3d.filename,
                    "has_thumbnail": model3d.has_thumbnail,
                    "file_size": model3d.file_size,
                    "triangle_count": model3d.triangle_count,
                    "is_presupported": model3d.is_supported is True,
                    "is_unsupported": model3d.is_supported is False,
                    "tags": model_tags.get(model3d.id, []),
                }
            )
        elif r.item_type == "system" and r.item_id in systems:
            s = systems[r.item_id]
            enriched.append(
                {
                    "item_type": "system",
                    "item_id": s.id,
                    "name": s.name,
                    "publishers": s.publishers or [],
                    "cover_book_id": system_covers[s.id],
                    # Container folders (issues #261, #262) own no books, so
                    # `cover_book_id` is always null for them and folder art /
                    # an upload served by GET /systems/{id}/cover is their only
                    # cover source. Without this flag they rendered art-less
                    # here while showing a cover everywhere else.
                    "has_cover": has_cover_file(s),
                    "container_kind": s.container_kind or "",
                }
            )
        elif r.item_type == "tag" and r.item_id in tag_meta:
            meta = tag_meta[r.item_id]
            enriched.append(
                {
                    "item_type": "tag",
                    "item_id": r.item_id,
                    "internal": meta["internal"],
                    "display": meta["display"],
                    "count": meta["count"],
                }
            )

    all_ids = [{"item_type": r.item_type, "item_id": r.item_id} for r in rows]
    return {"favorites": all_ids, "items": enriched}


def add_favorite(
    body: FavoriteIn,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if body.item_type not in VALID_TYPES:
        raise HTTPException(400, f"item_type must be one of: {', '.join(VALID_TYPES)}")
    try:
        fav = Favorite(user_id=user.id, item_type=body.item_type, item_id=body.item_id)
        db.add(fav)
        db.commit()
        return {"item_type": body.item_type, "item_id": body.item_id}
    except IntegrityError:
        db.rollback()
        return {"item_type": body.item_type, "item_id": body.item_id}  # already exists, idempotent


def remove_favorite(
    item_type: str,
    item_id: str,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    db.query(Favorite).filter_by(user_id=user.id, item_type=item_type, item_id=item_id).delete()
    db.commit()
