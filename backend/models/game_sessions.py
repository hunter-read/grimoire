"""Game sessions: outings proposed, scheduled and played (issue #138).

A campaign's recurring schedule says when the whole table usually meets. A West
Marches game has no such table: twenty people share a world, and a few of them
at a time agree to go somewhere. One of these is such an outing, from "who's up
for the Sunken Keep?" to who was there in the end - and a campaign with a fixed
group can use it for the last part alone, to keep attendance.
"""
import datetime
from typing import Optional

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, _utcnow, _uuid


def now() -> datetime.datetime:
    """The time as the database gives it back - UTC, without a zone - so that one
    just set and one just read can be compared."""
    return _utcnow().replace(tzinfo=None)


PROPOSED = "proposed"
SCHEDULED = "scheduled"
PLAYED = "played"
CANCELLED = "cancelled"


class GameSession(Base):
    """One outing of a campaign."""

    __tablename__ = "game_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    campaign_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    # Markdown, read by the whole table: where to, and what for.
    details: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # proposed | scheduled | played | cancelled
    status: Mapped[str] = mapped_column(String(20), nullable=False, default=PROPOSED)
    # A local date and clock, and the zone they are in, as a schedule's are: a
    # proposal may have none yet, and a session may have a date but no time.
    session_date: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    time_local: Mapped[Optional[str]] = mapped_column(String(5), nullable=True)
    timezone: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    # How many players fit; null for as many as like. More may sign up, and wait.
    seats: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # Which of the campaign's GMs runs it. Null while nobody does, and once
    # their account is gone.
    gm_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    created_by_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=True
    )
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime, default=now)
    # Set by any change, sign-ups included: calendars and open pages go by it.
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime, default=now)

    people: Mapped[list["GameSessionPerson"]] = relationship(
        "GameSessionPerson", cascade="all, delete-orphan"
    )
    reports: Mapped[list["GameSessionReport"]] = relationship(
        "GameSessionReport", cascade="all, delete-orphan"
    )


class GameSessionPerson(Base):
    """A player's part in a session: whether they signed up, and whether they came."""

    __tablename__ = "game_session_people"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    game_session_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("game_sessions.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False, index=True
    )
    # Seats go in this order. Null for somebody who came without signing up.
    signed_up_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, nullable=True)
    attended: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    __table_args__ = (UniqueConstraint("game_session_id", "user_id"),)


class GameSessionReport(Base):
    """A wiki page written about a session.

    The page id is not a foreign key: a page in the trash is not in
    ``wiki_pages``, and is the session's report again once it is restored.
    """

    __tablename__ = "game_session_reports"

    page_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    game_session_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("game_sessions.id", ondelete="CASCADE"), nullable=False, index=True
    )
