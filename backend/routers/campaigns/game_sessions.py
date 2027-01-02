"""Game sessions: outings anybody proposes, players sign up for and a GM runs.

In a West Marches campaign the players say where they want to go and find each
other; one of the GMs then puts it on the calendar, and afterwards somebody
notes who came and whoever was there writes a report. A campaign with a fixed
group can skip to the end and just keep attendance.

Everybody at the table sees every session. Anybody may propose one and sign up;
scheduling, calling off and attendance are the GMs'.
"""
import datetime
from typing import Literal

from fastapi import Depends, HTTPException, Query
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ...auth import CurrentUser, get_current_user
from ...config import get_db
from ...models import (
    Campaign,
    CampaignMember,
    GameSession,
    GameSessionPerson,
    GameSessionReport,
    SessionAvailability,
    WikiPage,
)
from ...models.game_sessions import CANCELLED, PLAYED, PROPOSED, SCHEDULED, now
from ...services.campaigns.game_sessions import OPEN, touch
from ...services.campaigns.schedule import parse_iso_date
from ...text.wikilinks import MAX_TITLE_LENGTH, clean_title, slugify
from .._browse import MAX_OFFSET
from ._game_session_helpers import (
    campaign_for,
    joined,
    may_edit,
    may_report,
    require_at_table,
    serialize_sessions,
    session_or_404,
    set_gm,
    set_when,
)
from ._game_session_schemas import (
    AttendanceUpdate,
    GameSessionCreate,
    GameSessionPlayersUpdate,
    GameSessionUpdate,
)
from ._helpers import assert_can_manage, runs_now
from ._schemas import WikiPageCreate
from .wiki import add_page

# Proposed and scheduled sessions a campaign may have at once. The board shows
# them all, so it is kept to what people can read.
MAX_OPEN_SESSIONS = 200
# Proposals one player may have waiting, so that no one of them can fill it.
MAX_OWN_PROPOSALS = 10


def _one(db: Session, campaign: Campaign, user: CurrentUser, session: GameSession) -> dict:
    return serialize_sessions(db, campaign, user, [session])[0]


def _save(db: Session, campaign: Campaign, user: CurrentUser, session: GameSession) -> dict:
    touch(session)
    db.commit()
    return _one(db, campaign, user, session)


def list_game_sessions(
    campaign_id: str,
    state: Literal["open", "past"] = Query(
        "open", description="Those still ahead, or those played or called off"
    ),
    limit: int = Query(50, ge=1, le=MAX_OPEN_SESSIONS),
    offset: int = Query(0, ge=0, le=MAX_OFFSET),
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """A campaign's sessions: scheduled ones by date, then proposals, newest
    first; or the past ones, latest first."""
    c = campaign_for(db, campaign_id, current_user)
    found = db.query(GameSession).filter_by(campaign_id=c.id)
    newest = (GameSession.created_at.desc(), GameSession.id)
    if state == "open":
        found = found.filter(GameSession.status.in_(OPEN)).order_by(
            GameSession.status != SCHEDULED,
            GameSession.session_date.is_(None),
            GameSession.session_date,
            *newest,
        )
    else:
        found = found.filter(GameSession.status.in_((PLAYED, CANCELLED))).order_by(
            GameSession.session_date.is_(None), GameSession.session_date.desc(), *newest
        )
    total = found.order_by(None).count()
    sessions = found.offset(offset).limit(limit).all()
    return {"sessions": serialize_sessions(db, c, current_user, sessions), "total": total}


def create_game_session(
    campaign_id: str,
    data: GameSessionCreate,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Propose a session or, as a GM, schedule one or write down one already played."""
    c = campaign_for(db, campaign_id, current_user)
    if data.status != PROPOSED or data.gm_id is not None or data.attended:
        assert_can_manage(c, current_user, db)
    if data.status != PROPOSED and data.session_date is None:
        raise HTTPException(400, "A session needs a date")
    if data.attended and data.status != PLAYED:
        raise HTTPException(400, "Only a session that was played has attendance")
    if data.status != PLAYED:
        already = (
            db.query(GameSession.id)
            .filter(GameSession.campaign_id == c.id, GameSession.status.in_(OPEN))
            .count()
        )
        if already >= MAX_OPEN_SESSIONS:
            raise HTTPException(409, f"A campaign can have {MAX_OPEN_SESSIONS} sessions ahead")
        if not runs_now(db, c, current_user):
            own = (
                db.query(GameSession.id)
                .filter_by(campaign_id=c.id, created_by_id=current_user.id, status=PROPOSED)
                .count()
            )
            if own >= MAX_OWN_PROPOSALS:
                raise HTTPException(409, f"You can have {MAX_OWN_PROPOSALS} proposals at once")

    session = GameSession(
        campaign_id=c.id,
        title=data.title,
        details=data.details,
        status=data.status,
        seats=data.seats,
        created_by_id=current_user.id,
    )
    set_when(session, data.session_date, data.time_local, data.timezone)
    set_gm(db, c, session, data.gm_id)
    db.add(session)
    if data.join and data.status in OPEN and current_user.id != session.gm_id:
        session.people.append(GameSessionPerson(user_id=current_user.id, signed_up_at=now()))
    if data.attended:
        _set_attended(db, c, session, data.attended)
    return _save(db, c, current_user, session)


def update_game_session(
    campaign_id: str,
    session_id: str,
    data: GameSessionUpdate,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Change a session, or move it on: schedule it, call it off, or back.

    Whoever proposed it may rewrite it until it is scheduled. The rest is a
    GM's. One that was played goes back to being ahead without its attendance.
    """
    c = campaign_for(db, campaign_id, current_user)
    session = session_or_404(db, c, session_id)
    sent = data.model_fields_set
    if not may_edit(session, current_user.id, runs_now(db, c, current_user)):
        raise HTTPException(403, "Only a GM can change this session")
    if sent & {"status", "gm_id"}:
        assert_can_manage(c, current_user, db)

    if data.title is not None:
        session.title = data.title
    if data.details is not None:
        session.details = data.details
    if "seats" in sent:
        session.seats = data.seats
    if sent & {"session_date", "time_local", "timezone"}:
        set_when(
            session,
            data.session_date if "session_date" in sent else session.session_date,
            data.time_local if "time_local" in sent else session.time_local,
            data.timezone if "timezone" in sent else session.timezone,
        )
    if "gm_id" in sent:
        set_gm(db, c, session, data.gm_id)
    if data.status is not None and data.status != session.status:
        if session.status == PLAYED:
            _forget_attendance(session)
        session.status = data.status
    if session.status in (SCHEDULED, PLAYED) and session.session_date is None:
        raise HTTPException(400, "A session needs a date")
    return _save(db, c, current_user, session)


def delete_game_session(
    campaign_id: str,
    session_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Withdraw a proposal, or as a GM remove any session. Its reports stay in the wiki."""
    c = campaign_for(db, campaign_id, current_user)
    session = session_or_404(db, c, session_id)
    if not may_edit(session, current_user.id, runs_now(db, c, current_user)):
        raise HTTPException(403, "Only a GM can remove this session")
    db.delete(session)
    db.commit()


def _signup_target(
    db: Session, campaign: Campaign, session: GameSession, user_id: str, user: CurrentUser
) -> None:
    """Check that ``user`` may sign ``user_id`` up for the session, or take them off it."""
    if user_id != user.id and not runs_now(db, campaign, user):
        raise HTTPException(403, "Only a GM can sign somebody else up")
    if session.status not in OPEN:
        raise HTTPException(409, "This session is no longer taking players")


def join_game_session(
    campaign_id: str,
    session_id: str,
    user_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Sign up for a session, or as a GM sign a player up. Past its seats, they wait."""
    c = campaign_for(db, campaign_id, current_user)
    session = session_or_404(db, c, session_id)
    _signup_target(db, c, session, user_id, current_user)
    if not joined(db, c, user_id):
        raise HTTPException(404, "No such member in this campaign")
    if user_id == session.gm_id:
        raise HTTPException(400, "Whoever runs the session isn't one of its players")
    if any(p.user_id == user_id for p in session.people):
        return _one(db, c, current_user, session)
    session.people.append(GameSessionPerson(user_id=user_id, signed_up_at=now()))
    try:
        return _save(db, c, current_user, session)
    except IntegrityError:
        # A second click got there first: they are signed up all the same.
        db.rollback()
        return _one(db, c, current_user, session_or_404(db, c, session_id))


def leave_game_session(
    campaign_id: str,
    session_id: str,
    user_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Drop out of a session, or as a GM take a player off it. The next waiting is in."""
    c = campaign_for(db, campaign_id, current_user)
    session = session_or_404(db, c, session_id)
    _signup_target(db, c, session, user_id, current_user)
    person = next((p for p in session.people if p.user_id == user_id), None)
    if person is None:
        return _one(db, c, current_user, session)
    session.people.remove(person)
    return _save(db, c, current_user, session)


def choose_players(
    campaign_id: str,
    session_id: str,
    data: GameSessionPlayersUpdate,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Sign several players up and take others off at once (GMs).

    Sent as changes, so that somebody signing up in the meantime stays.
    """
    c = campaign_for(db, campaign_id, current_user)
    session = session_or_404(db, c, session_id)
    assert_can_manage(c, current_user, db)
    if session.status not in OPEN:
        raise HTTPException(409, "This session is no longer taking players")
    for person in [p for p in session.people if p.user_id in set(data.remove)]:
        session.people.remove(person)
    known = {p.user_id for p in session.people} | {session.gm_id}
    # In the order given: it is the order of the seats.
    new = [user_id for user_id in dict.fromkeys(data.add) if user_id not in known]
    require_at_table(db, c, new)
    start = now()
    for place, user_id in enumerate(new):
        at = start + datetime.timedelta(microseconds=place)
        session.people.append(GameSessionPerson(user_id=user_id, signed_up_at=at))
    try:
        return _save(db, c, current_user, session)
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Somebody signed up just now. Try again") from None


def _set_attended(
    db: Session, campaign: Campaign, session: GameSession, user_ids: list[str]
) -> None:
    """Make ``user_ids`` the people who came. Whoever signed up and didn't stays listed."""
    came = set(user_ids) - {session.gm_id}
    known = {p.user_id: p for p in session.people}
    # Somebody who has left the campaign since can stay on the record.
    require_at_table(db, campaign, came - known.keys())
    for person in list(session.people):
        person.attended = person.user_id in came
        if not person.attended and person.signed_up_at is None:
            session.people.remove(person)
    for user_id in sorted(came - known.keys()):
        session.people.append(GameSessionPerson(user_id=user_id, attended=True))


def _forget_attendance(session: GameSession) -> None:
    for person in list(session.people):
        person.attended = False
        if person.signed_up_at is None:
            session.people.remove(person)


def record_attendance(
    campaign_id: str,
    session_id: str,
    data: AttendanceUpdate,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Record who came and who ran it, which makes the session one that was played (GMs)."""
    c = campaign_for(db, campaign_id, current_user)
    session = session_or_404(db, c, session_id)
    assert_can_manage(c, current_user, db)
    if session.session_date is None:
        raise HTTPException(400, "A session needs a date")
    if "gm_id" in data.model_fields_set:
        set_gm(db, c, session, data.gm_id)
    _set_attended(db, c, session, data.user_ids)
    session.status = PLAYED
    return _save(db, c, current_user, session)


def create_game_session_report(
    campaign_id: str,
    session_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Start a report on a session: a wiki page the whole table reads.

    For whoever was there, and the GMs. Several may write their own; asking
    again gives the one already started.
    """
    c = campaign_for(db, campaign_id, current_user)
    session = session_or_404(db, c, session_id)
    came = {p.user_id for p in session.people if p.attended}
    if session.status != PLAYED:
        raise HTTPException(409, "Record who came first")
    if not may_report(session, current_user.id, runs_now(db, c, current_user), came):
        raise HTTPException(403, "Only those who were there can write a report")
    started = (
        db.query(WikiPage.id)
        .join(GameSessionReport, GameSessionReport.page_id == WikiPage.id)
        .filter(
            GameSessionReport.game_session_id == session.id,
            WikiPage.created_by_id == current_user.id,
        )
        .order_by(WikiPage.created_at)
        .first()
    )
    if started:
        return {"page_id": started[0]}
    # The page and the row naming it a report are saved together, or neither is:
    # asking again looks for that row, and would start a second page without it.
    page = add_page(
        db,
        c.id,
        WikiPageCreate(
            title=_report_title(db, session, current_user),
            body="",
            page_type="session",
            session_date=session.session_date,
            visibility="group",
        ),
        current_user,
    )
    db.add(GameSessionReport(page_id=page.id, game_session_id=session.id))
    touch(session)
    db.commit()
    return {"page_id": page.id}


def _report_title(db: Session, session: GameSession, user: CurrentUser) -> str:
    """The session and its date; the author too when that page is taken.

    The session's own title is what gives way when they don't all fit.
    """
    date = f" - {session.session_date}"
    title = clean_title(session.title[:200] + date)
    taken = (
        db.query(WikiPage.id)
        .filter_by(campaign_id=session.campaign_id, slug=slugify(title))
        .first()
    )
    if not taken:
        return title
    rest = f"{date} ({user.username[:40]})"
    return clean_title(session.title[: min(200, MAX_TITLE_LENGTH - len(rest))] + rest)


def get_availability_on(
    campaign_id: str,
    session_date: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """What everybody answered for one date of the regular schedule, past ones too:
    who to expect on it, when recording who came."""
    c = campaign_for(db, campaign_id, current_user)
    if parse_iso_date(session_date) is None:
        raise HTTPException(400, "session_date must be YYYY-MM-DD")
    rows = db.query(SessionAvailability).filter_by(campaign_id=c.id, session_date=session_date)
    # An answer outlives its author's membership.
    here = {c.owner_id} | {
        row[0]
        for row in db.query(CampaignMember.user_id).filter_by(campaign_id=c.id, status="accepted")
    }
    return {
        "session_date": session_date,
        "answers": [{"user_id": r.user_id, "status": r.status} for r in rows if r.user_id in here],
    }
