"""Campaign routes for play sessions: session notes, the schedule, availability,
and calendar subscriptions (including the public ICS feeds).

Registered by ``register`` (the main router) and ``register_feeds`` (the
token-authenticated public router); see ``__init__.py`` for the order.
"""

from fastapi import APIRouter
from fastapi.responses import Response

from ... import api_keys
from .._get_and_head import add_get_and_head_route

from .sessions import (
    list_sessions,
    create_session,
    get_session,
    update_session,
    delete_session,
    upsert_player_note,
    upsert_gm_note,
    search_session_notes,
)
from .schedule import (
    get_schedule,
    upsert_schedule,
    delete_schedule,
    get_availability,
    set_availability,
    cancel_session_date,
)
from .calendar import (
    all_campaigns_calendar_feed,
    campaign_calendar_feed,
    download_campaign_calendar,
    generate_calendar_token,
    get_calendar_subscription,
    revoke_calendar_token,
)
from ._response_schemas import (
    AvailabilityOut,
    AvailabilitySetOut,
    CalendarSubscriptionOut,
    GMNoteOut,
    PlayerNoteOut,
    ScheduleOut,
    SessionDateCancelOut,
    SessionDetailOut,
    SessionNoteSearchOut,
    SessionSummaryOut,
)


def register_feeds(public_router: APIRouter) -> None:
    """The token-authenticated ICS feeds, on ``public_router``."""
    # `.ics` is part of the literal path (not a format suffix): several calendar
    # clients refuse a subscription URL that doesn't end in it.
    #
    # HEAD is served alongside GET because Google Calendar's "From URL" flow probes
    # the feed with HEAD before it will accept the subscription; a 405 there makes it
    # reject the URL as invalid and silently import nothing. Starlette runs the same
    # handler and drops the body, so the probe sees the real status and Content-Type.
    add_get_and_head_route(
        public_router,
        "/{token}/all.ics",
        all_campaigns_calendar_feed,
        summary="ICS feed of every campaign the token's user belongs to",
        response_class=Response,
    )
    add_get_and_head_route(
        public_router,
        "/{token}/{campaign_id}.ics",
        campaign_calendar_feed,
        summary="ICS feed for a single campaign",
        response_class=Response,
    )


def register(router: APIRouter) -> None:
    """Sessions, schedule, availability and calendar subscription management."""
    # --- Sessions ---
    router.add_api_route(
        "/{campaign_id}/sessions",
        list_sessions,
        methods=["GET"],
        summary="List session notes",
        response_model=list[SessionSummaryOut],
    )
    router.add_api_route(
        "/{campaign_id}/sessions",
        create_session,
        methods=["POST"],
        summary="Create a session note",
        status_code=201,
        response_model=SessionSummaryOut,
    )
    router.add_api_route(
        "/{campaign_id}/sessions/search",
        search_session_notes,
        methods=["GET"],
        summary="Search session notes",
        response_model=SessionNoteSearchOut,
    )
    router.add_api_route(
        "/{campaign_id}/sessions/{session_id}",
        get_session,
        methods=["GET"],
        summary="Get a session note with all notes",
        response_model=SessionDetailOut,
    )
    router.add_api_route(
        "/{campaign_id}/sessions/{session_id}",
        update_session,
        methods=["PATCH"],
        summary="Update session title",
        response_model=SessionSummaryOut,
    )
    router.add_api_route(
        "/{campaign_id}/sessions/{session_id}",
        delete_session,
        methods=["DELETE"],
        summary="Delete a session note",
        status_code=204,
    )
    router.add_api_route(
        "/{campaign_id}/sessions/{session_id}/notes/player",
        upsert_player_note,
        methods=["PUT"],
        summary="Save own player note",
        response_model=PlayerNoteOut,
    )
    router.add_api_route(
        "/{campaign_id}/sessions/{session_id}/notes/gm",
        upsert_gm_note,
        methods=["PUT"],
        summary="Save GM notes (owner only)",
        response_model=GMNoteOut,
    )

    # --- Schedule ---
    router.add_api_route(
        "/{campaign_id}/schedule",
        get_schedule,
        methods=["GET"],
        summary="Get campaign schedule and next sessions",
        response_model=ScheduleOut,
    )
    router.add_api_route(
        "/{campaign_id}/schedule",
        upsert_schedule,
        methods=["PUT"],
        summary="Create or update campaign schedule",
        response_model=ScheduleOut,
    )
    router.add_api_route(
        "/{campaign_id}/schedule",
        delete_schedule,
        methods=["DELETE"],
        summary="Remove campaign schedule",
        status_code=204,
    )

    # --- Availability ---
    router.add_api_route(
        "/{campaign_id}/availability",
        get_availability,
        methods=["GET"],
        summary="Get availability chart for upcoming sessions",
        response_model=AvailabilityOut,
    )
    router.add_api_route(
        "/{campaign_id}/availability/{session_date}",
        set_availability,
        methods=["PUT"],
        summary="Set availability for a session date",
        response_model=AvailabilitySetOut,
    )
    router.add_api_route(
        "/{campaign_id}/availability/{session_date}/cancel",
        cancel_session_date,
        methods=["PUT"],
        summary="GM: cancel or uncancel a session date",
        response_model=SessionDateCancelOut,
    )

    # --- Calendar subscription (token management + one-off download) ---
    # Registered before "/{campaign_id}/..." patterns would be reached for the
    # literal "calendar" segment; FastAPI matches in registration order.
    router.add_api_route(
        "/calendar/subscription",
        get_calendar_subscription,
        methods=["GET"],
        summary="Get the caller's calendar subscription URLs",
        response_model=CalendarSubscriptionOut,
        # Mints or revokes a calendar feed credential: session only, never a key.
        openapi_extra=api_keys.EXCLUDED,
    )
    router.add_api_route(
        "/calendar/subscription",
        generate_calendar_token,
        methods=["POST"],
        summary="Mint or rotate the caller's calendar feed token",
        response_model=CalendarSubscriptionOut,
        # Mints or revokes a calendar feed credential: session only, never a key.
        openapi_extra=api_keys.EXCLUDED,
    )
    router.add_api_route(
        "/calendar/subscription",
        revoke_calendar_token,
        methods=["DELETE"],
        summary="Revoke the caller's calendar feed token",
        response_model=CalendarSubscriptionOut,
        # Mints or revokes a calendar feed credential: session only, never a key.
        openapi_extra=api_keys.EXCLUDED,
    )
    router.add_api_route(
        "/{campaign_id}/calendar.ics",
        download_campaign_calendar,
        methods=["GET"],
        summary="Download a campaign's schedule as an .ics file",
        response_class=Response,
    )
