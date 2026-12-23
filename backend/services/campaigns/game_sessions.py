"""Who is in a campaign's game sessions, and what leaving the campaign does to them.

A session's players are everybody who signed up, in the order they did. With a
number of seats set, the first that many are in and the rest wait; somebody
dropping out lets the next one in, with nobody having to say so. Whoever runs
the session is not one of its players.
"""
import datetime
from typing import Iterable, Optional

from sqlalchemy import or_
from sqlalchemy.orm import Query, Session

from ...models import Campaign, CampaignMember, GameSession, GameSessionPerson
from ...models.game_sessions import CANCELLED, PROPOSED, SCHEDULED, now
from .access import campaign_ids_run_by

# Sessions still to be played: these take sign-ups.
OPEN = (PROPOSED, SCHEDULED)


def signed_up(session: GameSession, people: Iterable[GameSessionPerson]) -> list[GameSessionPerson]:
    """The people signed up for ``session``, first come first."""
    waiting = [p for p in people if p.signed_up_at is not None and p.user_id != session.gm_id]
    return sorted(waiting, key=lambda p: (p.signed_up_at or datetime.datetime.min, p.id))


def players(session: GameSession, people: Iterable[GameSessionPerson]) -> set[str]:
    """The user ids of those signed up who have a seat."""
    queue = signed_up(session, people)
    return {p.user_id for p in (queue if session.seats is None else queue[: session.seats])}


def touch(session: GameSession) -> None:
    """Say something about ``session`` changed."""
    session.updated_at = now()


def upcoming_for(db: Session, campaign_ids: list[str], user_id: str) -> dict[str, list[GameSession]]:
    """Campaign id -> the dated sessions ahead that ``user_id`` runs or has a seat in.

    Soonest first, those called off included: a calendar shows them as such.
    From yesterday, like the recurring schedule, so that tonight's game does not
    vanish for somebody west of the server.
    """
    out: dict[str, list[GameSession]] = {}
    if not campaign_ids:
        return out
    since = (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
    joined = db.query(GameSessionPerson.game_session_id).filter(
        GameSessionPerson.user_id == user_id, GameSessionPerson.signed_up_at.isnot(None)
    )
    sessions = (
        db.query(GameSession)
        .filter(
            GameSession.campaign_id.in_(campaign_ids),
            GameSession.status.in_((SCHEDULED, CANCELLED)),
            GameSession.session_date >= since,
            or_(GameSession.gm_id == user_id, GameSession.id.in_(joined)),
        )
        .order_by(GameSession.session_date, GameSession.id)
        .all()
    )
    people = people_of(db, [s.id for s in sessions])
    for s in sessions:
        if s.gm_id == user_id or user_id in players(s, people.get(s.id, ())):
            out.setdefault(s.campaign_id, []).append(s)
    return out


def people_of(db: Session, session_ids: list[str]) -> dict[str, list[GameSessionPerson]]:
    """Session id -> its rows, in one query."""
    out: dict[str, list[GameSessionPerson]] = {}
    if session_ids:
        for person in db.query(GameSessionPerson).filter(
            GameSessionPerson.game_session_id.in_(session_ids)
        ):
            out.setdefault(person.game_session_id, []).append(person)
    return out


def stop_running_sessions(db: Session, campaign_id: str, user_id: str) -> None:
    """Leave without a GM the sessions still ahead that ``user_id`` was to run.

    For a GM who stops being one. Those already played keep them. Does not commit.
    """
    for session in _open_sessions(db, campaign_id).filter(GameSession.gm_id == user_id):
        session.gm_id = None
        touch(session)


def leave_game_sessions(db: Session, campaign_id: str, user_id: str) -> None:
    """Take somebody leaving the campaign out of its sessions still ahead.

    What they played in stays in the campaign's record. Does not commit.
    """
    stop_running_sessions(db, campaign_id, user_id)
    for person, session in (
        db.query(GameSessionPerson, GameSession)
        .join(GameSession, GameSession.id == GameSessionPerson.game_session_id)
        .filter(
            GameSession.campaign_id == campaign_id,
            GameSession.status.in_(OPEN),
            GameSessionPerson.user_id == user_id,
        )
    ):
        db.delete(person)
        touch(session)


def merge_places(db: Session, source_id: str, target_id: str) -> None:
    """Fold the source's part in a session into the target's, where both have one.

    They were one person all along: the earlier sign-up counts, and either
    having come. Before the source's own rows there are dropped. Does not commit.
    """
    own = {
        p.game_session_id: p for p in db.query(GameSessionPerson).filter_by(user_id=target_id)
    }
    for person in db.query(GameSessionPerson).filter_by(user_id=source_id):
        mine = own.get(person.game_session_id)
        if mine is None:
            continue
        times = [t for t in (mine.signed_up_at, person.signed_up_at) if t is not None]
        mine.signed_up_at = min(times, default=None)
        mine.attended = mine.attended or person.attended
    db.flush()


def settle_after_merge(db: Session, user_id: str) -> None:
    """Take ``user_id`` out of the sessions ahead that came with a merged account
    but are not theirs to run or to play in. Does not commit."""
    db.flush()
    runs = campaign_ids_run_by(db, user_id)
    for (campaign_id,) in (
        db.query(GameSession.campaign_id)
        .filter(GameSession.gm_id == user_id, GameSession.status.in_(OPEN))
        .distinct()
        .all()
    ):
        if campaign_id not in runs:
            stop_running_sessions(db, campaign_id, user_id)
    at_table = db.query(CampaignMember.campaign_id).filter_by(user_id=user_id, status="accepted")
    for (campaign_id,) in (
        db.query(GameSession.campaign_id)
        .join(GameSessionPerson, GameSessionPerson.game_session_id == GameSession.id)
        .join(Campaign, Campaign.id == GameSession.campaign_id)
        .filter(
            GameSessionPerson.user_id == user_id,
            GameSession.status.in_(OPEN),
            Campaign.owner_id != user_id,
            GameSession.campaign_id.not_in(at_table),
        )
        .distinct()
        .all()
    ):
        leave_game_sessions(db, campaign_id, user_id)


def _open_sessions(db: Session, campaign_id: str) -> "Query[GameSession]":
    return db.query(GameSession).filter(
        GameSession.campaign_id == campaign_id, GameSession.status.in_(OPEN)
    )


def next_date(sessions: Iterable[GameSession]) -> Optional[str]:
    """The date of the first of ``sessions`` that is still on."""
    return next((s.session_date for s in sessions if s.status == SCHEDULED), None)
