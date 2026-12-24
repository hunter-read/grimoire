"""Enrichment helpers for the tags API: turn (type, id) refs into display items."""
from typing import Any

from sqlalchemy.orm import Session

from ...models import Audio, Book, GameSystem, GenericMap, Model3D, Token, User
from ...services.books.explicit import is_explicit_book
from ...services.systems import resolve_cover_book_ids
from ...services.media import book_folders


def can_see_explicit(db: Session, user_id: str) -> bool:
    user = db.query(User).filter_by(id=user_id).first()
    return bool(user.allow_explicit) if user and user.allow_explicit is not None else True


def enrich_tagged_items(
    db: Session, refs: list[dict], *, see_explicit: bool, access_user: Any
) -> list[dict]:
    """Enrich ``[{resource_type, resource_id}]`` refs into display items.

    Mirrors the favorites enrichment shape so the Tags page can reuse the same
    cards. Explicit systems/books/tokens are dropped for users who can't see
    them. Missing rows (stale links) are skipped.
    """
    book_ids = [r["resource_id"] for r in refs if r["resource_type"] == "book"]
    map_ids = [r["resource_id"] for r in refs if r["resource_type"] == "map"]
    token_ids = [r["resource_id"] for r in refs if r["resource_type"] == "token"]
    audio_ids = [r["resource_id"] for r in refs if r["resource_type"] == "audio"]
    model_ids = [r["resource_id"] for r in refs if r["resource_type"] == "model"]
    system_ids = [r["resource_id"] for r in refs if r["resource_type"] == "system"]

    books = {b.id: b for b in db.query(Book).filter(Book.id.in_(book_ids))}
    # Maps, tokens and tracks read from a book folder answer to that shelf's
    # restrictions (issue #1008).
    def _shelved(model, ids):
        q = db.query(model).filter(model.id.in_(ids))
        return {r.id: r for r in book_folders.narrow(db, access_user, q, model)}

    maps = _shelved(GenericMap, map_ids)
    tokens = _shelved(Token, token_ids)
    audio = _shelved(Audio, audio_ids)
    models = {m.id: m for m in db.query(Model3D).filter(Model3D.id.in_(model_ids))}
    systems = {s.id: s for s in db.query(GameSystem).filter(GameSystem.id.in_(system_ids))}
    system_covers = resolve_cover_book_ids(db, systems.values(), access_user)

    items: list[dict] = []
    for r in refs:
        rid, rtype = r["resource_id"], r["resource_type"]
        if rtype == "book" and rid in books:
            b = books[rid]
            if not see_explicit and is_explicit_book(b):
                continue
            items.append(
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
        elif rtype == "map" and rid in maps:
            m = maps[rid]
            items.append(
                {
                    "item_type": "map",
                    "item_id": m.id,
                    "filename": m.filename,
                    "has_thumbnail": m.has_thumbnail,
                    "file_size": m.file_size,
                }
            )
        elif rtype == "token" and rid in tokens:
            t = tokens[rid]
            if t.is_explicit and not see_explicit:
                continue
            items.append(
                {
                    "item_type": "token",
                    "item_id": t.id,
                    "filename": t.filename,
                    "has_thumbnail": t.has_thumbnail,
                    "file_size": t.file_size,
                }
            )
        elif rtype == "audio" and rid in audio:
            a = audio[rid]
            items.append(
                {
                    "item_type": "audio",
                    "item_id": a.id,
                    "filename": a.filename,
                    "title": a.title or "",
                    "duration": a.duration or 0.0,
                    "has_artwork": bool(a.has_artwork),
                    "file_size": a.file_size,
                }
            )
        elif rtype == "model" and rid in models:
            model3d = models[rid]
            if model3d.is_explicit and not see_explicit:
                continue
            items.append(
                {
                    "item_type": "model",
                    "item_id": model3d.id,
                    "filename": model3d.filename,
                    "has_thumbnail": model3d.has_thumbnail,
                    "file_size": model3d.file_size,
                    "triangle_count": model3d.triangle_count,
                    "is_presupported": model3d.is_supported is True,
                    "is_unsupported": model3d.is_supported is False,
                }
            )
        elif rtype == "system" and rid in systems:
            s = systems[rid]
            if s.is_explicit and not see_explicit:
                continue
            items.append(
                {
                    "item_type": "system",
                    "item_id": s.id,
                    "name": s.name,
                    "publishers": s.publishers or [],
                    "cover_book_id": system_covers[s.id],
                }
            )
    return items
