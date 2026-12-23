"""Game session routes (issue #138). Registered on the package's router by ``register``."""

from fastapi import APIRouter

from ._game_session_schemas import (
    AvailabilityOnDateOut,
    GameSessionListOut,
    GameSessionOut,
    GameSessionReportCreatedOut,
)
from .game_sessions import (
    choose_players,
    create_game_session,
    create_game_session_report,
    delete_game_session,
    get_availability_on,
    join_game_session,
    leave_game_session,
    list_game_sessions,
    record_attendance,
    update_game_session,
)

_ALL = "/{campaign_id}/game-sessions"
_ONE = f"{_ALL}/{{session_id}}"


def register(router: APIRouter) -> None:
    """Sessions proposed, scheduled and played, their players and reports."""
    router.add_api_route(
        _ALL,
        list_game_sessions,
        methods=["GET"],
        summary="List a campaign's sessions ahead, or its past ones",
        response_model=GameSessionListOut,
    )
    router.add_api_route(
        _ALL,
        create_game_session,
        methods=["POST"],
        summary="Propose a session, or as a GM schedule or record one",
        status_code=201,
        response_model=GameSessionOut,
    )
    router.add_api_route(
        _ONE,
        update_game_session,
        methods=["PATCH"],
        summary="Change, schedule or call off a session",
        response_model=GameSessionOut,
    )
    router.add_api_route(
        _ONE,
        delete_game_session,
        methods=["DELETE"],
        summary="Withdraw or remove a session",
        status_code=204,
    )
    router.add_api_route(
        f"{_ONE}/players",
        choose_players,
        methods=["PATCH"],
        summary="GM: sign several players up or off at once",
        response_model=GameSessionOut,
    )
    router.add_api_route(
        f"{_ONE}/players/{{user_id}}",
        join_game_session,
        methods=["PUT"],
        summary="Sign up for a session",
        response_model=GameSessionOut,
    )
    router.add_api_route(
        f"{_ONE}/players/{{user_id}}",
        leave_game_session,
        methods=["DELETE"],
        summary="Drop out of a session",
        response_model=GameSessionOut,
    )
    router.add_api_route(
        f"{_ONE}/attendance",
        record_attendance,
        methods=["PUT"],
        summary="GM: record who came to a session",
        response_model=GameSessionOut,
    )
    router.add_api_route(
        f"{_ONE}/reports",
        create_game_session_report,
        methods=["POST"],
        summary="Start a report on a session in the campaign's notes",
        status_code=201,
        response_model=GameSessionReportCreatedOut,
    )
    router.add_api_route(
        "/{campaign_id}/availability/{session_date}",
        get_availability_on,
        methods=["GET"],
        summary="Get everybody's availability for one date",
        response_model=AvailabilityOnDateOut,
    )
