"""Which books count as explicit: those marked so, and all those of a system that is.

``GameSystem.is_explicit`` speaks for the whole shelf, so nothing is copied onto
its books: marking or clearing the system takes effect at once, and a book's own
flag stays what somebody set on the book. A book linked onto another shelf
answers to the system it belongs to, not the one it is shown on.
"""
from typing import Any

from sqlalchemy import ColumnElement, and_, or_, select
from sqlalchemy.orm import Query, Session

from ...models import Book, GameSystem
from .. import access_control
from ..media.access import allow_explicit

# The same rule for the hand-written page-text queries, which name a ``book_id``.
EXPLICIT_BOOK_IDS_SQL = (
    "SELECT id FROM books WHERE is_explicit = TRUE OR game_system_id IN "
    "(SELECT id FROM game_systems WHERE is_explicit = TRUE)"
)


def is_explicit_book(book: Any) -> bool:
    """Whether ``book`` is explicit, by itself or through its system."""
    system = book.game_system
    return bool(book.is_explicit) or bool(system is not None and system.is_explicit)


def not_explicit_clause() -> ColumnElement[bool]:
    """WHERE clause keeping the books somebody with explicit content off may see."""
    explicit_systems = select(GameSystem.id).where(GameSystem.is_explicit.is_(True))
    return and_(
        Book.is_explicit.isnot(True),
        # A book of no system has a NULL here, which NOT IN would drop.
        or_(Book.game_system_id.is_(None), Book.game_system_id.not_in(explicit_systems)),
    )


def hides_explicit(db: Session, user: Any) -> bool:
    """Whether explicit content is kept from ``user``.

    Never from a guest: they have no preference of their own, and see only what
    somebody shared with them.
    """
    return getattr(user, "role", None) != "guest" and not allow_explicit(db, user.id)


def browsable_books(db: Session, q: Query, user: Any) -> Query:
    """``q`` narrowed to the books to offer ``user`` by name: visible, and not hidden as explicit."""
    q = access_control.visible_books(db, q, user)
    return q.filter(not_explicit_clause()) if hides_explicit(db, user) else q
