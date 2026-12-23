"""Requests and responses of the game sessions (issue #138)."""
from typing import List, Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from ...text.gm_secrets import strip_secrets

# Far past any table; they only stop a runaway client.
MAX_SEATS = 100
MAX_ATTENDED = 500

_DATE = Field(default=None, max_length=10, description="YYYY-MM-DD")
_TIME = Field(default=None, max_length=8, description="HH:MM, in `timezone`")
_ZONE = Field(default=None, max_length=64, description="IANA zone name")
_MAX_DETAILS = 10_000
_ABOUT_DETAILS = "Markdown, read by the whole table"


def _title(value: Optional[str]) -> Optional[str]:
    if value is None or not value.strip():
        raise ValueError("Give the session a title")
    return value.strip()


def _open_details(value: Optional[str]) -> Optional[str]:
    """Refuse a ``||secret||``: unlike a note, everybody reads this as it is."""
    if value and strip_secrets(value) != value:
        raise ValueError("Everyone reads a session's details. Put a || secret || in a note instead")
    return value


class GameSessionCreate(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    details: str = Field(default="", max_length=_MAX_DETAILS, description=_ABOUT_DETAILS)
    # A player's is always a proposal. A GM may put one straight on the
    # calendar, or write down one already played.
    status: Literal["proposed", "scheduled", "played"] = "proposed"
    session_date: Optional[str] = _DATE
    time_local: Optional[str] = _TIME
    timezone: Optional[str] = _ZONE
    seats: Optional[int] = Field(default=None, ge=1, le=MAX_SEATS)
    gm_id: Optional[str] = None
    # Sign the proposer up as well.
    join: bool = False
    # Who came, for a session already played.
    attended: List[str] = Field(default_factory=list, max_length=MAX_ATTENDED)

    _check_title = field_validator("title")(_title)
    _check_details = field_validator("details")(_open_details)


class GameSessionUpdate(BaseModel):
    """Only what is sent changes; null clears a date, time, seats or GM."""

    title: Optional[str] = Field(default=None, max_length=255)
    details: Optional[str] = Field(
        default=None, max_length=_MAX_DETAILS, description=_ABOUT_DETAILS
    )
    # Recording who came is what makes a session played.
    status: Optional[Literal["proposed", "scheduled", "cancelled"]] = None
    session_date: Optional[str] = _DATE
    time_local: Optional[str] = _TIME
    timezone: Optional[str] = _ZONE
    seats: Optional[int] = Field(default=None, ge=1, le=MAX_SEATS)
    gm_id: Optional[str] = None

    _check_title = field_validator("title")(_title)
    _check_details = field_validator("details")(_open_details)

    @model_validator(mode="after")
    def _status_not_null(self) -> "GameSessionUpdate":
        if "status" in self.model_fields_set and self.status is None:
            raise ValueError("status can't be null")
        return self


class GameSessionPlayersUpdate(BaseModel):
    """Who to sign up and who to take off; everybody else stays as they are."""

    add: List[str] = Field(default_factory=list, max_length=MAX_ATTENDED)
    remove: List[str] = Field(default_factory=list, max_length=MAX_ATTENDED)


class AttendanceUpdate(BaseModel):
    """Who was there: the whole list, replacing the last one."""

    user_ids: List[str] = Field(max_length=MAX_ATTENDED)
    # Which GM ran it. Left as it was unless sent; null for nobody.
    gm_id: Optional[str] = None


class GameSessionPersonOut(BaseModel):
    user_id: str
    name: str
    character_name: Optional[str] = None


class GameSessionPlayerOut(GameSessionPersonOut):
    signed_up: bool
    # Signed up after the seats were gone: in as soon as somebody drops out.
    waiting: bool
    attended: bool


class GameSessionReportOut(BaseModel):
    page_id: str
    title: str
    author_name: Optional[str] = None


class GameSessionOut(BaseModel):
    id: str
    title: str
    details: str
    status: Literal["proposed", "scheduled", "played", "cancelled"]
    session_date: Optional[str] = None
    time_local: Optional[str] = None
    timezone: Optional[str] = None
    # The same moment in UTC, once there is a date, a time and a zone.
    starts_at: Optional[str] = None
    seats: Optional[int] = None
    gm: Optional[GameSessionPersonOut] = None
    created_by: Optional[GameSessionPersonOut] = None
    # Those signed up in order, then those who came without signing up.
    players: List[GameSessionPlayerOut]
    # The ones the viewer may read.
    reports: List[GameSessionReportOut]
    # Whether the viewer may change or withdraw it, and write a report on it.
    can_edit: bool
    can_report: bool


class GameSessionListOut(BaseModel):
    sessions: List[GameSessionOut]
    total: int


class GameSessionReportCreatedOut(BaseModel):
    page_id: str


class AvailabilityAnswerOut(BaseModel):
    user_id: str
    status: Optional[str] = None


class AvailabilityOnDateOut(BaseModel):
    session_date: str
    answers: List[AvailabilityAnswerOut]
