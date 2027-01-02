"""The event stream handler."""
import time
from typing import AsyncIterator, Optional

from fastapi import Depends, HTTPException
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool

from ... import config
from ...auth import CurrentUser, get_current_user
from ...clock import utcnow_naive
from ...config import SessionLocal
from ...events import Event, hub
from ...events.hub import RECHECK
from ...events.relay import relay
from ...models import AuthSession, User
from ...services import duplicates
from ...services.guest_access import guest_still_invited
from ...services.library_scan import runner

#: Seconds of silence before a ping, which keeps a proxy from giving up on the
#: connection and lets the page notice one that died.
PING_SECONDS = 20.0
#: How often an open stream checks its session, besides whenever it is told to.
RECHECK_SECONDS = 60.0


class EventStreamResponse(StreamingResponse):
    media_type = "text/event-stream"


_HEADERS = {
    # no-transform: a proxy that compresses the stream would hold it back.
    "Cache-Control": "no-cache, no-transform",
    # nginx, and proxies that follow it, otherwise collect the response first.
    "X-Accel-Buffering": "no",
}


def _current_role(user: CurrentUser) -> Optional[str]:
    """The account's role now, or None once the stream should end.

    A stream outlives the access token it was opened with, so it goes by the
    login session behind it: signed out, expired or revoked ends it. So does
    whatever would keep a guest from signing in again.
    """
    db = SessionLocal()
    try:
        account = db.query(User).filter(User.id == user.id).first()
        if account is None:
            return None
        if account.role == "guest" and not guest_still_invited(db, account):
            return None
        if user.session_id:
            live = (
                db.query(AuthSession.id)
                .filter(
                    AuthSession.id == user.session_id,
                    AuthSession.revoked_at.is_(None),
                    AuthSession.expires_at > utcnow_naive(),
                )
                .first()
            )
            if live is None:
                return None
        return str(account.role or "player")
    finally:
        db.close()


def _job_statuses() -> list[Event]:
    """Each job's status, for a page that has seen none of its updates yet."""
    return [job.status_event(job.status_anywhere()) for job in (runner.SCAN_JOB, duplicates.JOB)]


def _message(event: Event) -> str:
    return f"data: {event.payload()}\n\n"


async def _follow(user: CurrentUser, role: str) -> AsyncIterator[str]:
    """The stream's text, until the page leaves or the session ends."""
    subscription = hub.subscribe(user.id, role)
    try:
        # Before the first message, so nothing after "hello" is missed.
        await run_in_threadpool(relay.listen)
        opened = checked = time.monotonic()
        yield _message(Event("hello"))
        if role == "admin":
            for status in await run_in_threadpool(_job_statuses):
                yield _message(status)
        while True:
            try:
                event = await subscription.next(PING_SECONDS)
            except TimeoutError:
                event = Event("ping")
            if event is None:
                return
            now = time.monotonic()
            if event.type == RECHECK or now - checked >= RECHECK_SECONDS:
                checked = now
                role_now = await run_in_threadpool(_current_role, user)
                # A token with no session behind it can't be checked, so its
                # stream lasts no longer than the token could have.
                unsessioned = now - opened > config.ACCESS_TOKEN_EXPIRE_MINUTES * 60
                if role_now != role or (not user.session_id and unsessioned):
                    return
                if role == "admin":
                    # Puts right a status the page missed the last word on.
                    for status in await run_in_threadpool(_job_statuses):
                        yield _message(status)
            if event.type != RECHECK:
                yield _message(event)
    finally:
        hub.unsubscribe(subscription)


async def stream_events(user: CurrentUser = Depends(get_current_user)):
    """Live updates for the signed-in user."""
    role = await run_in_threadpool(_current_role, user)
    if role is None:
        raise HTTPException(401, "Session has ended - please log in again")
    if not hub.has_room(user.id):
        raise HTTPException(429, "Too many live update connections are open")
    return EventStreamResponse(_follow(user, role), headers=_HEADERS)
