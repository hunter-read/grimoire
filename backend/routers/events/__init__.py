"""Events package - the stream of live updates (issue #1155)."""
from fastapi import APIRouter

from ._schemas import LiveEvent
from .core import EventStreamResponse, stream_events

router = APIRouter(tags=["events"])
router.add_api_route(
    "/events",
    stream_events,
    methods=["GET"],
    summary="Live updates",
    response_class=EventStreamResponse,
    responses={
        200: {
            "model": LiveEvent,
            "description": "A `text/event-stream` whose messages are each one event.",
        },
        401: {"description": "Not signed in, or the session has ended."},
        429: {"description": "The account has too many streams open."},
    },
    description=(
        "A Server-Sent Events stream telling the signed-in user what changed, so a "
        "page can ask for it again. Each message's `data` is a JSON object with a "
        "`type`, and an `id` and `campaign_id` where they apply. Only events about "
        "things the user can open are sent. Starts with `hello`, then (for an admin) "
        "the current scan statuses; `ping` follows every 20 seconds of silence. "
        "Events missed while disconnected are not replayed: after reconnecting, or "
        "on `resync`, ask again for what is on screen. Ends when the session does. "
        "Needs a session: an API key polls the ordinary endpoints instead."
    ),
)
