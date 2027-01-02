"""Turning what a commit changed into events.

Characters, notes and GM screens are written from many places - handlers, file
imports, the MCP tools, a member leaving, an account going - and a publish call
in each is one somebody forgets. So this listens to every database session
instead: a flush notes which rows changed, the commit works out who may be told
while the transaction can still answer, and the events go out once it is saved.
A rollback drops them.

A bulk ``query.update()`` or ``.delete()`` never reaches the ORM, so the few that
matter say so with :func:`character_left`, :func:`note_sharing_changes` or
:func:`account_changed`.
"""
import logging
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional

from sqlalchemy import event, inspect
from sqlalchemy.orm import Session, SessionTransaction

from ..models import (
    AuthSession,
    Campaign,
    Character,
    GameSession,
    GmScreenPanel,
    User,
    WikiMapFog,
    WikiPage,
)
from .audience import Audiences, chunks
from .hub import RECHECK, Event
from .publisher import publish

logger = logging.getLogger("grimoire.events")

CHARACTER_UPDATED = "character.updated"
#: The character is not in this campaign any more: moved out, or deleted.
CHARACTER_REMOVED = "character.removed"
NOTE_UPDATED = "note.updated"
NOTE_DELETED = "note.deleted"
GM_SCREEN_UPDATED = "gm_screen.updated"
GAME_SESSIONS_UPDATED = "game_sessions.updated"

_KEY = "grimoire.events"
# More notes than this in one commit (an import) are told as one event with no
# id: "the notes changed", which a page answers with the one request either way.
_MANY_NOTES = 20


@dataclass
class _Changes:
    """What one transaction changed so far."""

    characters: set[str] = field(default_factory=set)
    # (character, the campaign it left)
    departures: set[tuple[str, str]] = field(default_factory=set)
    notes: set[str] = field(default_factory=set)
    # Note -> who could read it before its sharing changed.
    readers_before: dict[str, frozenset[str]] = field(default_factory=dict)
    # (campaign, the GM whose board it is)
    boards: set[tuple[str, str]] = field(default_factory=set)
    # Campaigns with a session added, changed or removed.
    game_sessions: set[str] = field(default_factory=set)
    accounts: set[str] = field(default_factory=set)
    # Events already worked out: a deleted row can't be asked about later.
    events: list[Event] = field(default_factory=list)


def _changes(session: Session) -> _Changes:
    found: _Changes = session.info.setdefault(_KEY, _Changes())
    return found


def character_left(db: Session, character_ids: Iterable[str], campaign_id: str) -> None:
    """Say a bulk update took these characters out of ``campaign_id``."""
    changes = _changes(db)
    for character_id in character_ids:
        changes.characters.add(character_id)
        changes.departures.add((character_id, campaign_id))


def note_sharing_changes(db: Session, page: WikiPage) -> None:
    """Say who can read ``page`` is about to change. Call it before the change.

    Its shares are rows of their own, so the page itself may not be written at
    all; and whoever loses it has to be known before they do.
    """
    changes = _changes(db)
    changes.notes.add(page.id)
    if page.id not in changes.readers_before:
        audiences = Audiences(db)
        shared = audiences.shares([page.id]).get(page.id, ())
        changes.readers_before[page.id] = audiences.note(
            page.campaign_id, page.visibility, page.created_by_id, shared
        )


def account_changed(db: Session, user_id: str) -> None:
    """Have the account's open streams check, after the commit, that they may stay."""
    _changes(db).accounts.add(str(user_id))


def guests_changed() -> None:
    """Have every guest's open streams check that they may stay. Call it after the
    commit that turned guest access on or off."""
    publish(Event(RECHECK, roles=frozenset({"guest"})))


# --- Noting changes -----------------------------------------------------------


def _previous(row: Any, attribute: str) -> Any:
    """The value ``attribute`` had before this flush, or None if it didn't change."""
    deleted = inspect(row).attrs[attribute].history.deleted
    return deleted[0] if deleted else None


def _note_change(session: Session, row: Any, *, new: bool) -> None:
    if isinstance(row, Character):
        changes = _changes(session)
        changes.characters.add(row.id)
        left = None if new else _previous(row, "campaign_id")
        if left and left != row.campaign_id:
            changes.departures.add((row.id, left))
    elif isinstance(row, WikiPage):
        _changes(session).notes.add(row.id)
    elif isinstance(row, WikiMapFog):
        # Players watch the map open up as the GM reveals it.
        _changes(session).notes.add(row.page_id)
    elif isinstance(row, GmScreenPanel):
        _changes(session).boards.add((row.campaign_id, row.user_id))
    elif isinstance(row, GameSession):
        # Its players' rows are not watched: whatever changes them touches it.
        _changes(session).game_sessions.add(row.campaign_id)
    elif isinstance(row, AuthSession):
        if not new and row.revoked_at is not None:
            account_changed(session, row.user_id)
    elif isinstance(row, User):
        if not new and _previous(row, "role") is not None:
            account_changed(session, row.id)


@event.listens_for(Session, "after_flush")
def _after_flush(session: Session, _context: Any) -> None:
    for row in session.new:
        _note_change(session, row, new=True)
    for row in session.dirty:
        if isinstance(row, _WATCHED) and session.is_modified(row):
            _note_change(session, row, new=False)


_WATCHED = (Character, WikiPage, WikiMapFog, GmScreenPanel, GameSession, AuthSession, User)


@event.listens_for(Session, "before_flush")
def _before_flush(session: Session, _context: Any, _instances: Any) -> None:
    """Work out who to tell of a deletion while the rows are still there."""
    gone = [row for row in session.deleted if isinstance(row, _WATCHED)]
    if not gone:
        return
    # A campaign deleted whole has no page left to refresh.
    campaigns = {row.id for row in session.deleted if isinstance(row, Campaign)}
    changes = _changes(session)
    audiences = Audiences(session)
    notes = [row for row in gone if isinstance(row, WikiPage) and row.campaign_id not in campaigns]
    shared = audiences.shares(row.id for row in notes)
    deleted_notes = {
        row.id: (
            row.campaign_id,
            audiences.note(
                row.campaign_id, row.visibility, row.created_by_id, shared.get(row.id, ())
            ),
        )
        for row in notes
    }
    changes.notes.difference_update(deleted_notes)
    changes.events.extend(_note_events(NOTE_DELETED, deleted_notes))
    for row in gone:
        if isinstance(row, Character):
            changes.characters.discard(row.id)
            changes.events.append(
                Event(
                    CHARACTER_REMOVED,
                    {"id": row.id, "campaign_id": row.campaign_id},
                    users=audiences.character(row.user_id, row.campaign_id),
                )
            )
        elif isinstance(row, GmScreenPanel) and row.campaign_id not in campaigns:
            changes.boards.add((row.campaign_id, row.user_id))
        elif isinstance(row, GameSession) and row.campaign_id not in campaigns:
            changes.game_sessions.add(row.campaign_id)
        elif isinstance(row, AuthSession):
            changes.accounts.add(row.user_id)
        elif isinstance(row, User):
            changes.accounts.add(row.id)


# --- Working out the events ---------------------------------------------------


def _note_events(kind: str, notes: dict[str, tuple[str, frozenset[str]]]) -> list[Event]:
    """One event a note, or one a campaign where very many changed at once."""
    by_campaign: dict[str, list[tuple[str, frozenset[str]]]] = {}
    for page_id, (campaign_id, users) in notes.items():
        by_campaign.setdefault(campaign_id, []).append((page_id, users))
    events = []
    for campaign_id, pages in by_campaign.items():
        if len(pages) > _MANY_NOTES:
            everyone = frozenset().union(*(users for _, users in pages))
            events.append(Event(kind, {"id": None, "campaign_id": campaign_id}, users=everyone))
            continue
        events.extend(
            Event(kind, {"id": page_id, "campaign_id": campaign_id}, users=users)
            for page_id, users in pages
        )
    return events


def _resolve(db: Session, changes: _Changes) -> list[Event]:
    """The events for ``changes``, read inside the transaction that made them."""
    audiences = Audiences(db)
    events: list[Event] = []

    for ids in chunks(changes.characters):
        for character_id, user_id, campaign_id in db.query(
            Character.id, Character.user_id, Character.campaign_id
        ).filter(Character.id.in_(ids)):
            events.append(
                Event(
                    CHARACTER_UPDATED,
                    {"id": character_id, "campaign_id": campaign_id},
                    users=audiences.character(user_id, campaign_id),
                )
            )
    for character_id, campaign_id in sorted(changes.departures):
        events.append(
            Event(
                CHARACTER_REMOVED,
                {"id": character_id, "campaign_id": campaign_id},
                users=audiences.table(campaign_id),
            )
        )

    notes: dict[str, tuple[str, frozenset[str]]] = {}
    shared = audiences.shares(changes.notes)
    for ids in chunks(changes.notes):
        for page_id, campaign_id, visibility, author_id in db.query(
            WikiPage.id, WikiPage.campaign_id, WikiPage.visibility, WikiPage.created_by_id
        ).filter(WikiPage.id.in_(ids)):
            notes[page_id] = (
                campaign_id,
                audiences.note(campaign_id, visibility, author_id, shared.get(page_id, ())),
            )
    events.extend(_note_events(NOTE_UPDATED, notes))
    # To someone it is no longer shared with, a note is gone.
    lost = {
        page_id: (campaign_id, changes.readers_before.get(page_id, frozenset()) - readers)
        for page_id, (campaign_id, readers) in notes.items()
    }
    events.extend(
        _note_events(NOTE_DELETED, {page_id: gone for page_id, gone in lost.items() if gone[1]})
    )

    for campaign_id, user_id in sorted(changes.boards):
        events.append(
            Event(
                GM_SCREEN_UPDATED,
                {"campaign_id": campaign_id},
                users=audiences.gms(campaign_id) & {user_id},
            )
        )
    events.extend(
        Event(
            GAME_SESSIONS_UPDATED,
            {"campaign_id": campaign_id},
            users=audiences.table(campaign_id),
        )
        for campaign_id in sorted(changes.game_sessions)
    )
    events.extend(Event(RECHECK, users=frozenset({user_id})) for user_id in changes.accounts)
    return events


@event.listens_for(Session, "before_commit")
def _before_commit(session: Session) -> None:
    if session.in_nested_transaction():
        return  # A savepoint: the commit that counts is still to come.
    # What the commit was about to write, so that it is noted as well.
    session.flush()
    changes: Optional[_Changes] = session.info.get(_KEY)
    if changes is None:
        return
    try:
        resolved = _resolve(session, changes)
    except Exception:  # noqa: BLE001 - a missed live update must not cost anyone their save
        logger.exception("Couldn't work out who to tell of a change")
        resolved = []
    session.info[_KEY] = _Changes(events=changes.events + resolved)


@event.listens_for(Session, "after_commit")
def _after_commit(session: Session) -> None:
    if session.in_nested_transaction():
        return
    changes: Optional[_Changes] = session.info.pop(_KEY, None)
    for item in changes.events if changes else ():
        publish(item)


@event.listens_for(Session, "after_transaction_end")
def _after_transaction_end(session: Session, transaction: SessionTransaction) -> None:
    # Rolled back or closed: nothing was saved, so there is nothing to tell.
    if transaction.parent is None:
        session.info.pop(_KEY, None)
