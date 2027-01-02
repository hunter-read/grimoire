"""Campaign manager — registers all campaign routes on a single router.

The routes themselves are registered by area, one ``_routes_*`` module each.
FastAPI matches routes in registration order (a literal ``/x/new`` must come
before ``/x/{id}``), so the calls below keep one fixed order; an area whose
routes sit at two points in that order exposes a function for each.
"""

from fastapi import APIRouter, Depends

from ...auth import require_current_account, require_ttrpg_access
from . import (
    _routes_campaigns,
    _routes_files,
    _routes_game_sessions,
    _routes_gm_screen,
    _routes_sessions,
    _routes_wiki,
)
from ._writable import require_writable_campaign

# Every write under /campaigns/{campaign_id}/ goes through the read-only check
# for a locked campaign; see _writable.py for the few handlers marked to run anyway.
router = APIRouter(
    prefix="/campaigns",
    tags=["campaigns"],
    dependencies=[
        # Any account but a guest's can be a campaign's GM.
        Depends(require_current_account),
        # A guest invited to a league reaches only leagues and armies.
        Depends(require_ttrpg_access),
        Depends(require_writable_campaign),
    ],
)

# Calendar subscription feeds authenticate by the per-user token in the path, so
# they cannot sit under the JWT-guarded /api router — calendar apps have no way
# to send an Authorization header. Mounted separately in main.py, mirroring the
# public_router pattern the oidc package already uses.
public_router = APIRouter(prefix="/api/campaigns/calendar", tags=["campaigns"])
_routes_sessions.register_feeds(public_router)

_routes_campaigns.register(router)
_routes_files.register(router)
_routes_campaigns.register_eligible_members(router)
_routes_sessions.register(router)
_routes_wiki.register(router)
_routes_files.register_categories(router)
_routes_gm_screen.register(router)
_routes_game_sessions.register(router)
