"""Which characters a user may read.

Shared by the character endpoints and by share links, whose creator must still
be able to read a character for a link to its portrait to work.
"""
from typing import Any

from sqlalchemy import or_
from sqlalchemy.orm import Query, Session

from ...models import Character
from .rulesets import campaign_ids_for


def readable_filter(db: Session, user_id: str) -> Any:
    """Characters this user may read: their own, plus their parties' sheets.

    Reading a party member's sheet is the point of scoping a character to a
    campaign — a GM should be able to see what their players are playing.
    Writing stays with the owner, checked separately, because the sheet belongs
    to the person who wrote it.
    """
    campaigns = campaign_ids_for(db, user_id)
    arms = [Character.user_id == user_id]
    if campaigns:
        arms.append(Character.campaign_id.in_(campaigns))
    return or_(*arms)


def locked(query: "Query[Character]") -> "Query[Character]":
    """``query``'s characters, held against every other save until the commit.

    A sheet's ``data`` is one JSON value, saved by merging into what is stored,
    so two saves that both read before either wrote would lose one's fields.
    Written before it is read, which is what makes the second wait its turn on
    SQLite; the row lock is PostgreSQL's way to the same end. The write changes
    nothing: ``updated_at`` is given its own value so that it doesn't move.
    """
    query.update({Character.updated_at: Character.updated_at}, synchronize_session=False)
    return query.with_for_update().populate_existing()


def can_read_character(db: Session, user_id: str, character_id: str) -> bool:
    """Whether this user may read one character."""
    return (
        db.query(Character.id)
        .filter(Character.id == character_id)
        .filter(readable_filter(db, user_id))
        .first()
        is not None
    )
