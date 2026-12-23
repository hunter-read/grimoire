"""What an event stream sends."""
from typing import Any, Literal, Optional

from pydantic import BaseModel


class LiveEvent(BaseModel):
    """One event: the JSON in a message's ``data``. Says what changed, not to what."""

    # hello          the stream is open, and what follows is live
    # ping           nothing happened; the connection still works
    # resync         events were missed: ask again for whatever is on screen
    # scan.status    the library scan's status, as GET /scan-status (admin)
    # duplicates.status  the same for the duplicate scan (admin)
    # logs.changed   there are new log lines (admin)
    # library.updated    a scan finished, having found or changed something
    # character.removed  no longer in this campaign: moved out, or deleted
    # note.deleted   deleted, or no longer shared with this user
    type: Literal[
        "hello",
        "ping",
        "resync",
        "scan.status",
        "duplicates.status",
        "logs.changed",
        "library.updated",
        "character.updated",
        "character.removed",
        "note.updated",
        "note.deleted",
        "gm_screen.updated",
        "game_sessions.updated",
    ]
    # The character or note. Null on a note event when many changed at once.
    id: Optional[str] = None
    campaign_id: Optional[str] = None
    # Job progress, the one event that carries its content.
    status: Optional[dict[str, Any]] = None
    # The X-Client-Id of the request that made the change, if it sent one.
    origin: Optional[str] = None
