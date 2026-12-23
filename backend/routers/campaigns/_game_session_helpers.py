"""Reading and checking game sessions for their endpoints (``game_sessions.py``)."""
import datetime
import zoneinfo
from typing import Any, Iterable, Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ...auth import CurrentUser
from ...models import Campaign, CampaignMember, GameSession, GameSessionReport, User, WikiPage
from ...models.game_sessions import PLAYED, PROPOSED
from ...services.campaigns.access import gm_ids, is_member
from ...services.campaigns.game_sessions import people_of, players, signed_up
from ...services.campaigns.schedule import in_custom_date_window, parse_clock, parse_iso_date
from ._helpers import can_view, get_campaign_or_404, runs_now
from ._wiki_helpers import PageAccess
from .schedule import _valid_zone


def campaign_for(db: Session, campaign_id: str, user: CurrentUser) -> Campaign:
    """The campaign, for somebody at its table. A personal one has no table."""
    c = get_campaign_or_404(db, campaign_id)
    if not can_view(c, user, db):
        raise HTTPException(403, "Not a member of this campaign")
    if not c.is_gm_campaign:
        raise HTTPException(400, "Sessions are only available on group campaigns")
    return c


def session_or_404(db: Session, campaign: Campaign, session_id: str) -> GameSession:
    session = db.query(GameSession).filter_by(id=session_id, campaign_id=campaign.id).first()
    if session is None:
        raise HTTPException(404, "Session not found")
    return session


def may_edit(session: GameSession, user_id: str, runs_it: bool) -> bool:
    """A GM may change any session; a player, their own while it is a proposal."""
    return runs_it or (session.status == PROPOSED and session.created_by_id == user_id)


def set_when(
    session: GameSession, date: Optional[str], time_local: Optional[str], zone: Optional[str]
) -> None:
    """Put a checked date, time and zone on ``session``; a time needs a date."""
    if date is not None:
        day = parse_iso_date(date)
        if day is None:
            raise HTTPException(400, "session_date must be YYYY-MM-DD")
        if not in_custom_date_window(day):
            raise HTTPException(400, "session_date must be within ten years of today")
    clock = parse_clock(time_local) if time_local is not None else None
    if time_local is not None and clock is None:
        raise HTTPException(400, "time_local must be a time as HH:MM")
    if zone is not None and not _valid_zone(zone):
        raise HTTPException(400, "timezone must be a valid IANA zone name")
    session.session_date = date
    session.time_local = f"{clock[0]:02d}:{clock[1]:02d}" if clock and date else None
    session.timezone = zone if session.time_local else None


def set_gm(db: Session, campaign: Campaign, session: GameSession, gm_id: Optional[str]) -> None:
    """Say who runs ``session``: one of the campaign's GMs, or nobody.

    They stop being one of its players. Whoever ran it before may be left as they
    are, though no longer a GM.
    """
    if gm_id == session.gm_id:
        return
    if gm_id is not None and gm_id not in gm_ids(db, campaign):
        raise HTTPException(400, "Only one of the campaign's GMs can run a session")
    session.gm_id = gm_id
    for person in list(session.people):
        if person.user_id == gm_id:
            session.people.remove(person)


def require_at_table(db: Session, campaign: Campaign, user_ids: Iterable[str]) -> None:
    """Refuse anybody who has not joined the campaign."""
    wanted = set(user_ids) - {campaign.owner_id}
    joined = {
        row[0]
        for row in db.query(CampaignMember.user_id).filter(
            CampaignMember.campaign_id == campaign.id,
            CampaignMember.status == "accepted",
            CampaignMember.user_id.in_(wanted),
        )
    }
    if wanted - joined:
        raise HTTPException(404, "No such member in this campaign")


def starts_at(session: GameSession) -> Optional[str]:
    """The session's start in UTC, when its date, time and zone are all known."""
    clock = parse_clock(session.time_local)
    day = parse_iso_date(session.session_date)
    if clock is None or day is None or not session.timezone:
        return None
    try:
        zone = zoneinfo.ZoneInfo(session.timezone)
    except (zoneinfo.ZoneInfoNotFoundError, ValueError, OSError):
        return None
    local = datetime.datetime(day.year, day.month, day.day, *clock, tzinfo=zone)
    return local.astimezone(datetime.timezone.utc).isoformat().replace("+00:00", "Z")


def serialize_sessions(
    db: Session, campaign: Campaign, user: CurrentUser, sessions: list[GameSession]
) -> list[dict[str, Any]]:
    """``sessions`` as ``user`` sees them. The same few queries however many there are."""
    ids = [s.id for s in sessions]
    people = people_of(db, ids)
    reports = _reports(db, campaign, user, ids)
    wanted = {p.user_id for rows in people.values() for p in rows}
    wanted |= {uid for s in sessions for uid in (s.gm_id, s.created_by_id) if uid}
    names = {
        u.id: u.display_name or u.username
        for u in db.query(User).filter(User.id.in_(wanted))
    }
    characters = {
        user_id: name
        for user_id, name in db.query(
            CampaignMember.user_id, CampaignMember.character_name
        ).filter(CampaignMember.campaign_id == campaign.id, CampaignMember.user_id.in_(wanted))
    }

    def person(user_id: Optional[str]) -> Optional[dict[str, Any]]:
        if not user_id or user_id not in names:
            return None
        return {
            "user_id": user_id,
            "name": names[user_id],
            "character_name": characters.get(user_id),
        }

    runs_it = runs_now(db, campaign, user)
    out = []
    for s in sessions:
        rows = people.get(s.id, [])
        queue = signed_up(s, rows)
        seated = players(s, rows)
        came = {p.user_id for p in rows if p.attended}
        others = sorted(
            (p for p in rows if p.attended and p.signed_up_at is None and p.user_id != s.gm_id),
            key=lambda p: names.get(p.user_id, "").lower(),
        )
        out.append(
            {
                "id": s.id,
                "title": s.title,
                "details": s.details,
                "status": s.status,
                "session_date": s.session_date,
                "time_local": s.time_local,
                "timezone": s.timezone,
                "starts_at": starts_at(s),
                "seats": s.seats,
                "gm": person(s.gm_id),
                "created_by": person(s.created_by_id),
                "players": [
                    {
                        **(person(p.user_id) or {"user_id": p.user_id, "name": ""}),
                        "signed_up": p.signed_up_at is not None,
                        "waiting": p.signed_up_at is not None and p.user_id not in seated,
                        "attended": p.attended,
                    }
                    for p in [*queue, *others]
                ],
                "reports": reports.get(s.id, []),
                "can_edit": may_edit(s, user.id, runs_it),
                "can_report": may_report(s, user.id, runs_it, came),
            }
        )
    return out


def may_report(session: GameSession, user_id: str, runs_it: bool, came: set[str]) -> bool:
    """Whoever was there writes about a session, and any GM may."""
    return session.status == PLAYED and (runs_it or user_id == session.gm_id or user_id in came)


def _reports(
    db: Session, campaign: Campaign, user: CurrentUser, session_ids: list[str]
) -> dict[str, list[dict[str, Any]]]:
    """Session id -> the reports on it ``user`` may read, oldest first."""
    rows = (
        db.query(GameSessionReport.game_session_id, WikiPage)
        .join(WikiPage, WikiPage.id == GameSessionReport.page_id)
        .filter(GameSessionReport.game_session_id.in_(session_ids))
        .order_by(WikiPage.created_at, WikiPage.id)
        .all()
        if session_ids
        else []
    )
    if not rows:
        return {}
    access = PageAccess(db, campaign, user, campaign_checked=True)
    authors = {page.created_by_id for _, page in rows if page.created_by_id}
    names = {
        u.id: u.display_name or u.username for u in db.query(User).filter(User.id.in_(authors))
    }
    out: dict[str, list[dict[str, Any]]] = {}
    for session_id, page in rows:
        if access.can_view(page):
            out.setdefault(session_id, []).append(
                {
                    "page_id": page.id,
                    "title": page.title,
                    "author_name": names.get(page.created_by_id or ""),
                }
            )
    return out


def joined(db: Session, campaign: Campaign, user_id: str) -> bool:
    """Whether ``user_id`` is at the campaign's table."""
    return user_id == campaign.owner_id or is_member(db, campaign.id, user_id)
