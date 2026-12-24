"""Who may see a gallery item read from a book folder (issue #1008).

With ``book_folder_media_in_galleries`` on, ``books/<System>/Maps/cave.png``
is a book on the shelf *and* a map in the gallery: two rows, one file. The
shelf is where an admin restricts it - the system, its category, a folder rule,
or the book itself - and the gallery must not become a way round that. So a
gallery row with a ``source_system_id`` answers to the shelf:

* When a book row holds the same file (an image or PDF, which the books walk
  registers too), the gallery row is visible exactly when that book is. Its own
  level and book grants apply, in either direction.
* Otherwise (a track, a video, a ``.uvtt``: formats the shelf does not list),
  the cascade is resolved from the system and category the row was read under,
  plus any folder rule over its path. Such a row has no level of its own.

* An image or PDF row whose file is gone and that no book holds is shown to
  admins only. Such a file is always a book on the shelf as well, so with no
  book left at its path it is most often a book whose file moved elsewhere (a
  category change, a move on disk picked up by a rescan): the book went with
  it, and so would the book's own level if the row then fell back on the open
  cascade. The row is kept for the missing-file sweep, so this does not fix
  itself. A track, video or ``.uvtt`` never has a book, so a missing one keeps
  answering to the cascade.

A row from the collection's own folder (``source_system_id`` NULL) is not
affected, and an admin sees everything, as with books.

Explicit content follows the shelf too: a row whose system is explicit (a
``.nsfw`` shelf), or whose book is, is hidden from anyone - admins included -
who has explicit content turned off, exactly as the book is.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

from sqlalchemy import ColumnElement, and_, exists, func, or_, select
from sqlalchemy.orm import Session

from ...indexer.constants import IMAGE_EXTS, PDF_EXTS
from ...models import Audio, Book, GameSystem, GenericMap, Model3D, Token
from ...models.access import LEVEL_ADMIN, LEVEL_OPEN
from .. import access_control

# The gallery tables that can hold rows read from a book folder, by the
# resource type their routes and campaign links use.
MODELS: dict[str, Any] = {"map": GenericMap, "token": Token, "audio": Audio}

# The gallery formats the books walk registers as books too: a gallery row of
# one of these in a book folder has a book row for the same file.
BOOKABLE_EXTS = frozenset(IMAGE_EXTS | PDF_EXTS)


def _shelf(model: Any) -> access_control.Shelf:
    return access_control.Shelf(
        model.__tablename__, model.source_system_id, model.source_category, model.relative_path
    )


def _hides_explicit(db: Session, user: Any) -> bool:
    """Whether ``user`` has explicit content turned off."""
    from .access import allow_explicit

    user_id = user if isinstance(user, str) else getattr(user, "id", None)
    return user_id is not None and not allow_explicit(db, user_id)


def _explicit_clause(model: Any) -> ColumnElement[bool]:
    """True for a ``model`` row read from an explicit shelf, or beside an explicit book."""
    return or_(
        exists(select(Book.id).where(Book.filepath == model.filepath, Book.is_explicit.is_(True))),
        exists(
            select(GameSystem.id).where(
                GameSystem.id == model.source_system_id, GameSystem.is_explicit.is_(True)
            )
        ),
    )


def _bookable(filepath: Optional[str]) -> bool:
    """Whether the books walk registers a file like this one as a book too."""
    return Path(filepath or "").suffix.lower() in BOOKABLE_EXTS


def _bookable_clause(model: Any) -> ColumnElement[bool]:
    """SQL twin of :func:`_bookable`, over ``model.filepath``."""
    path = func.lower(model.filepath)
    return or_(*(path.like(f"%{ext}") for ext in sorted(BOOKABLE_EXTS)))


def visible_clause(
    db: Session, user: Any, model: Any, *, hide_explicit: Optional[bool] = None
) -> Optional[ColumnElement[bool]]:
    """WHERE clause keeping only the ``model`` rows ``user`` may see, or None for all.

    Correlated on the file path, which the books walk and the gallery walk
    store identically, so the book lookup is one seek on the unique index per
    borrowed row; a row from the collection's own folder never reaches it.
    ``hide_explicit`` is the user's explicit-content preference when the
    caller already has it; otherwise it is looked up.
    """
    if not hasattr(model, "source_system_id"):
        return None
    if hide_explicit is None:
        hide_explicit = _hides_explicit(db, user)
    own = model.source_system_id.is_(None)
    clauses: list[ColumnElement[bool]] = []
    shelf = access_control.shelf_filter(db, user, _shelf(model))
    if shelf is not None:
        same_file = Book.filepath == model.filepath
        book = access_control.shelf_filter(db, user, access_control.BOOK_SHELF)
        book_visible = exists(
            select(Book.id).where(same_file, *([book] if book is not None else []))
        )
        has_book = exists(select(Book.id).where(same_file))
        orphaned = and_(model.is_missing.is_(True), _bookable_clause(model))
        clauses.append(or_(own, book_visible, and_(~has_book, ~orphaned, shelf)))
    if hide_explicit:
        clauses.append(or_(own, ~_explicit_clause(model)))
    if not clauses:
        return None
    return clauses[0] if len(clauses) == 1 else and_(*clauses)


def is_explicit_id(db: Session, resource_type: str, resource_id: str) -> bool:
    """Whether one gallery row was read from an explicit shelf or beside an explicit book."""
    model = MODELS.get(resource_type)
    if model is None:
        return False
    return bool(
        db.query(model.id)
        .filter(model.id == resource_id, model.source_system_id.isnot(None))
        .filter(_explicit_clause(model))
        .first()
    )


def is_marked_explicit(db: Session, resource_type: str, resource_id: str) -> bool:
    """Whether one gallery row is explicit: marked so itself, or by its shelf."""
    # 3D models are never read from a book folder, but are marked like the rest.
    model = Model3D if resource_type == "model" else MODELS.get(resource_type)
    if model is None:
        return False
    if hasattr(model, "is_explicit") and (
        db.query(model.id).filter(model.id == resource_id, model.is_explicit.is_(True)).first()
    ):
        return True
    return is_explicit_id(db, resource_type, resource_id)


def _shelf_book(db: Session, record: Any) -> Optional[Book]:
    """The book the cascade is resolved for: the shelf's own row for this file,
    or a stand-in carrying only what the cascade reads. The stand-in is never
    added to the session, so nothing about it is written. None for an image or
    PDF row whose file is gone and that no book holds: that one is for admins
    only (see above)."""
    book = db.query(Book).filter(Book.filepath == record.filepath).first()
    if book is not None:
        return book
    if getattr(record, "is_missing", False) and _bookable(record.filepath):
        return None
    return Book(
        relative_path=record.relative_path,
        game_system_id=record.source_system_id,
        category=record.source_category,
        access_level=None,
    )


def _columns(model: Any) -> tuple:
    return (
        model.id,
        model.filepath,
        model.relative_path,
        model.source_system_id,
        model.source_category,
        model.is_missing,
    )


def can_read(db: Session, user: Any, record: Any) -> bool:
    """Whether ``user`` may see one gallery row, by the rule above."""
    if getattr(record, "source_system_id", None) is None or access_control.sees_everything(user):
        return True
    book = _shelf_book(db, record)
    return book is not None and access_control.can_access_book(db, user, book)


def can_read_id(db: Session, user: Any, resource_type: str, resource_id: str) -> bool:
    """:func:`can_read` for a row known only by type and id; True when there is none."""
    model = MODELS.get(resource_type)
    if model is None or access_control.sees_everything(user):
        return True
    row = db.query(*_columns(model)).filter(model.id == resource_id).first()
    return row is None or can_read(db, user, row)


def readable_ids(db: Session, user: Any, resource_type: str, ids: list[str]) -> set[str]:
    """The ``ids`` ``user`` may see. An id with no row is kept: a stale link is
    listed as it always was, and there is nothing behind it to protect."""
    model = MODELS.get(resource_type)
    if model is None or access_control.sees_everything(user):
        return set(ids)
    rows = {r.id: r for r in db.query(*_columns(model)).filter(model.id.in_(ids))}
    return {i for i in ids if i not in rows or can_read(db, user, rows[i])}


def required_level_id(db: Session, resource_type: str, resource_id: str) -> str:
    """The access level the shelf sets on one gallery row; open for any other row."""
    model = MODELS.get(resource_type)
    if model is None:
        return LEVEL_OPEN
    row = db.query(*_columns(model)).filter(model.id == resource_id).first()
    if row is None or row.source_system_id is None:
        return LEVEL_OPEN
    book = _shelf_book(db, row)
    return LEVEL_ADMIN if book is None else access_control.resolve_level(db, book)


def narrow(db: Session, user: Any, q: Any, model: Any) -> Any:
    """``q`` (over ``model``) limited to the rows ``user`` may see, by the rule above."""
    clause = visible_clause(db, user, model)
    return q if clause is None else q.filter(clause)
