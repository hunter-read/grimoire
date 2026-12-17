"""Books shown on a second system's shelf (issue #446).

A link puts one book on another system's shelf without a second file or row -
see ``models/book_links.py``. This module answers the two questions everything
else asks about links: which books stand on a system's shelf (:func:`on_shelf`),
and which other systems a book appears in (:func:`linked_systems`).

Only the shelf grows. The book keeps one home, the system its folder gives it,
and everything shown about it on the linked shelf - tags, access level, cover -
is read from that one row, so a link can never show a book to anyone who could
not already open it. The one thing a link may say for itself is the category
the book stands under on the linked shelf (issue #1062, :func:`shelf_category`),
which falls back to the book's own.
"""
from __future__ import annotations

from typing import Any, Iterable

from sqlalchemy import ColumnElement, and_, case, func, or_, select
from sqlalchemy.orm import Query, Session

from ..models import Book, BookSystemLink, GameSystem
from ..models.game_types import GAME_TYPE_TTRPG
from .systems import book_relative_path, visible_systems_by_id


class BookLinkError(Exception):
    """A link was refused. Routers map this to a 400."""


def linked_ids(system_id: str) -> Any:
    """``SELECT book_id`` of the books linked onto ``system_id``'s shelf."""
    return select(BookSystemLink.book_id).where(BookSystemLink.game_system_id == system_id)


def on_shelf(system_id: str) -> ColumnElement[bool]:
    """Books standing on ``system_id``'s shelf: its own, and those linked onto it."""
    return or_(Book.game_system_id == system_id, Book.id.in_(linked_ids(system_id)))


def shelf_category(system_id: str) -> ColumnElement[Any]:
    """The category a book on ``system_id``'s shelf stands under there.

    Its own category for the shelf's own books. For a book linked onto the
    shelf, the link's category (issue #1062), or the book's own when the link
    names none. A link to the book's own system is ignored, as everywhere else.
    """
    link_category = (
        select(BookSystemLink.category)
        .where(
            BookSystemLink.book_id == Book.id,
            BookSystemLink.game_system_id == system_id,
        )
        .correlate(Book)
        .scalar_subquery()
    )
    return case(
        (Book.game_system_id == system_id, Book.category),
        else_=func.coalesce(link_category, Book.category),
    )


def is_linked_here(system_id: str) -> ColumnElement[bool]:
    """Books on ``system_id``'s shelf through a link rather than their folder."""
    return and_(
        or_(Book.game_system_id.is_(None), Book.game_system_id != system_id),
        Book.id.in_(linked_ids(system_id)),
    )


def on_any_shelf(system_ids: Iterable[str]) -> ColumnElement[bool]:
    """Books standing on the shelf of any of ``system_ids``."""
    ids = list(system_ids)
    linked = select(BookSystemLink.book_id).where(BookSystemLink.game_system_id.in_(ids))
    return or_(Book.game_system_id.in_(ids), Book.id.in_(linked))


def linked_rows(q: Query, system_ids: Iterable[str]) -> list[tuple[str, str, str | None, int]]:
    """``(book_id, shelf_id, home_id, pages)`` for each book linked onto one of ``system_ids``.

    ``q`` is a ``Book`` query already narrowed to what the user may see (access
    level, explicit content, variants), so a linked book counts exactly where it
    would show. A link to the book's own system is left out, as that book is
    counted in its folder. Rows rather than per-shelf counts, for totals over
    several shelves at once, where a book linked onto two of them, or onto one
    beside its home, must count once.
    """
    ids = list(system_ids)
    if not ids:
        return []
    rows = (
        q.join(BookSystemLink, BookSystemLink.book_id == Book.id)
        .filter(
            BookSystemLink.game_system_id.in_(ids),
            or_(Book.game_system_id.is_(None), Book.game_system_id != BookSystemLink.game_system_id),
        )
        .with_entities(
            Book.id, BookSystemLink.game_system_id, Book.game_system_id, Book.page_count
        )
        .all()
    )
    return [(bid, shelf, home, int(pages or 0)) for bid, shelf, home, pages in rows]


def add_counts(
    own: dict[str, tuple[int, int]], linked: dict[str, tuple[int, int]]
) -> dict[str, tuple[int, int]]:
    """``own`` and ``linked`` per-system ``(books, pages)`` summed."""
    out = dict(own)
    for sid, (count, pages) in linked.items():
        have = out.get(sid, (0, 0))
        out[sid] = (have[0] + count, int(have[1] or 0) + pages)
    return out


def linked_system_ids(db: Session, book_ids: Iterable[str]) -> dict[str, list[str]]:
    """``{book_id: [system_id, ...]}`` for each book's links, in one query."""
    ids = list(book_ids)
    if not ids:
        return {}
    out: dict[str, list[str]] = {}
    rows = (
        db.query(BookSystemLink.book_id, BookSystemLink.game_system_id)
        .filter(BookSystemLink.book_id.in_(ids))
        .all()
    )
    for book_id, system_id in rows:
        out.setdefault(book_id, []).append(system_id)
    return out


def link_categories(db: Session, system_id: str, book_ids: Iterable[str]) -> dict[str, str]:
    """``{book_id: category}`` for the links onto ``system_id`` that name one."""
    ids = list(book_ids)
    if not ids:
        return {}
    rows = (
        db.query(BookSystemLink.book_id, BookSystemLink.category)
        .filter(
            BookSystemLink.game_system_id == system_id,
            BookSystemLink.book_id.in_(ids),
            BookSystemLink.category.isnot(None),
        )
        .all()
    )
    return {book_id: category for book_id, category in rows if category}


def serialize_system(system: GameSystem) -> dict[str, Any]:
    """The little a book needs to name a system it appears in."""
    return {
        "id": system.id,
        "name": system.name,
        "game_type": system.game_type or GAME_TYPE_TTRPG,
        "is_one_page": bool(system.is_one_page),
    }


def linked_systems(db: Session, book: Book, current_user: Any) -> list[dict[str, Any]]:
    """The other systems ``book`` appears in, as far as ``current_user`` can see.

    Each carries the link's ``category`` on that shelf: null when the book
    stands under its own there. A link naming a system hidden from the reader
    is left out, as the book's own system is when it is hidden. A link to the
    book's own system (left by a move that took the book there) is not another
    place it appears.
    """
    rows = (
        db.query(BookSystemLink.game_system_id, BookSystemLink.category)
        .filter(BookSystemLink.book_id == book.id)
        .all()
    )
    categories = {sid: category for sid, category in rows if sid != book.game_system_id}
    visible = visible_systems_by_id(db, list(categories), current_user)
    return sorted(
        ({**serialize_system(s), "category": categories.get(s.id)} for s in visible.values()),
        key=lambda s: s["name"].lower(),
    )


def add_link(
    db: Session, book: Book, system: GameSystem, category: str | None = None
) -> bool:
    """Put ``book`` on ``system``'s shelf, under ``category`` there. Not committed.

    ``category`` None files it under the book's own category. True when a link
    was created, False when it already existed (and is left as it was). Raises
    :class:`BookLinkError` for a link that would mean nothing: to the book's own
    system, or across the library and the armory, whose shelves never mix.
    """
    if system.id == book.game_system_id:
        raise BookLinkError("The book is already on this system's shelf")
    if (system.game_type or GAME_TYPE_TTRPG) != (book.game_type or GAME_TYPE_TTRPG):
        raise BookLinkError(
            "A role-playing book can only be linked to a role-playing system, "
            "and a wargame book to a wargame"
        )
    exists = (
        db.query(BookSystemLink)
        .filter_by(book_id=book.id, game_system_id=system.id)
        .first()
    )
    if exists is not None:
        return False
    db.add(BookSystemLink(book_id=book.id, game_system_id=system.id, category=category))
    return True


def set_link_category(db: Session, book_id: str, system_id: str, category: str | None) -> bool:
    """File ``book_id`` under ``category`` on ``system_id``'s shelf. Not committed.

    None puts it back under the book's own category. The book's own category,
    and so its file, are untouched. False when the book is not linked there,
    a link left on its own system (by a move that took it there) included.
    """
    link = (
        db.query(BookSystemLink)
        .join(Book, Book.id == BookSystemLink.book_id)
        .filter(
            BookSystemLink.book_id == book_id,
            BookSystemLink.game_system_id == system_id,
            or_(Book.game_system_id.is_(None), Book.game_system_id != system_id),
        )
        .first()
    )
    if link is None:
        return False
    link.category = category
    return True


def remove_link(db: Session, book_id: str, system_id: str) -> bool:
    """Take ``book_id`` off ``system_id``'s shelf. Not committed. True if it was on it."""
    removed = (
        db.query(BookSystemLink)
        .filter_by(book_id=book_id, game_system_id=system_id)
        .delete(synchronize_session=False)
    )
    return bool(removed)



def homes_for(
    db: Session, books: Iterable[Book], shelf_id: str, current_user: Any
) -> dict[str, dict[str, Any]]:
    """For each book on ``shelf_id`` through a link, where it really lives.

    ``{book_id: {"linked": True, "system": <system or None>, "category": ...}}``,
    with only the linked books as keys: a book in its own folder has nothing to
    say. ``category`` is the link's (None when it names none). The
    home system is named only when ``current_user`` may see it - a book can be
    open inside a restricted system, and its shelf mark must not name that.
    For such a book the entry also carries ``hidden: True`` and the book's path
    with the hidden system's folders cut out, which the row shows instead of
    its own ``relative_path`` and ``game_system_id`` - both would name it too.
    """
    linked = [b for b in books if b.game_system_id != shelf_id]
    if not linked:
        return {}
    visible = visible_systems_by_id(db, [b.game_system_id for b in linked], current_user)
    categories = link_categories(db, shelf_id, [b.id for b in linked])
    out: dict[str, dict[str, Any]] = {}
    for book in linked:
        home = visible.get(book.game_system_id or "")
        entry: dict[str, Any] = {
            "linked": True,
            "system": serialize_system(home) if home else None,
            "category": categories.get(book.id),
        }
        if home is None and book.game_system_id:
            entry["hidden"] = True
            entry["relative_path"] = book_relative_path(db, book, None)
        out[book.id] = entry
    return out
