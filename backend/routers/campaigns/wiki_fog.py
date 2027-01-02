"""Fog on a map page: laying the grid, revealing it, and the picture players get.

A GM who can edit the page works the fog. ``_wiki_fog.py`` says who it hides
things from, ``services/campaigns/map_fog.py`` draws it.
"""

from fastapi import Depends, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ...auth import CurrentUser, get_current_user
from ...clock import utcnow_naive
from ...config import get_db, release_connection
from ...file_cache import etag_matches
from ...models import WikiMapFog, WikiPage
from ...services.campaigns.map_fog import MAX_CELLS, FogError, clean_cells, fogged_picture
from ._helpers import assert_not_archived, get_campaign_or_404, runs_now
from ._schemas import WikiMapFogCells, WikiMapFogUpdate
from ._wiki_fog import fog_out, fog_over
from ._wiki_helpers import _rebuild_link_rows, can_edit_page, can_view_page
from ._wiki_maps import resolve_page_map

_GRID = ("shape", "size", "offset_x", "offset_y")
# The URL names the version of the picture, but who may see it can change.
_CACHE = {"Cache-Control": "private, no-cache"}


def _map_page(db: Session, campaign_id: str, page_id: str, user: CurrentUser):
    c = get_campaign_or_404(db, campaign_id)
    page = db.query(WikiPage).filter_by(id=page_id, campaign_id=campaign_id).first()
    if page is None or not can_view_page(page, c, user, db):
        raise HTTPException(404, "Page not found")
    if page.page_type != "map":
        raise HTTPException(400, "Only a map page can have fog")
    return c, page


def _gm_map_page(db: Session, campaign_id: str, page_id: str, user: CurrentUser) -> WikiPage:
    c, page = _map_page(db, campaign_id, page_id, user)
    if not runs_now(db, c, user) or not can_edit_page(page, c, user, db):
        raise HTTPException(403, "Only a GM who can edit this page can change what is revealed")
    assert_not_archived(c)
    if not c.is_gm_campaign:
        raise HTTPException(400, "A personal campaign has nobody to hide the map from")
    # Revealing a map shows it to everyone who can read the page, so it takes a
    # GM whose own account may open it.
    if (resolve_page_map(db, page, c, user) or {}).get("source") == "hidden":
        raise HTTPException(403, "Your account can't open this map, so you can't reveal it")
    return page


def _saved(db: Session, campaign_id: str, page: WikiPage):
    # A pin counts as a link to its page only once its spot is revealed.
    db.flush()
    db.refresh(page, ["map_fog"])
    _rebuild_link_rows(db, campaign_id, page)
    db.commit()
    db.refresh(page)
    return fog_out(db, page)


def _fog_row(db: Session, page_id: str) -> WikiMapFog:
    """The page's fog, laid down if it never had any."""
    found = db.query(WikiMapFog).filter_by(page_id=page_id).with_for_update()
    row = found.first()
    if row is not None:
        return row
    row = WikiMapFog(
        page_id=page_id,
        enabled=True,
        shape="hex",
        size=0.05,
        offset_x=0.0,
        offset_y=0.0,
        revealed=[],
    )
    db.add(row)
    try:
        db.flush()
    except IntegrityError:
        # Another GM turned it on at the same moment.
        db.rollback()
        return found.one()
    return row


def update_fog(
    campaign_id: str,
    page_id: str,
    data: WikiMapFogUpdate,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Turn a map page's fog on or off, or change its grid.

    Changing the grid hides everything again: a cell of the new one would
    otherwise show ground that no cell of the old one did.
    """
    page = _gm_map_page(db, campaign_id, page_id, current_user)
    row = _fog_row(db, page.id)
    changes = {name: getattr(data, name) for name in _GRID if getattr(data, name) is not None}
    if any(getattr(row, name) != value for name, value in changes.items()):
        for name, value in changes.items():
            setattr(row, name, value)
        row.revealed = []
    if data.enabled is not None:
        row.enabled = data.enabled
    return _saved(db, campaign_id, page)


def paint_fog(
    campaign_id: str,
    page_id: str,
    data: WikiMapFogCells,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Reveal some cells and hide others, leaving the rest as they are.

    Sent as changes rather than as the whole map, so two GMs painting at once
    don't undo each other.
    """
    page = _gm_map_page(db, campaign_id, page_id, current_user)
    # Written before it is read, which is what makes a second painter wait their
    # turn on SQLite; the lock is PostgreSQL's way to the same end.
    db.query(WikiMapFog).filter_by(page_id=page.id).update(
        {"updated_at": utcnow_naive()}, synchronize_session=False
    )
    row = (
        db.query(WikiMapFog)
        .filter_by(page_id=page.id)
        .with_for_update()
        .populate_existing()
        .first()
    )
    if row is None:
        raise HTTPException(409, "Turn the fog on first")
    if data.grid and any(getattr(row, name) != getattr(data.grid, name) for name in _GRID):
        # The same numbers would be other ground.
        raise HTTPException(409, "Another GM has changed the grid. Try again on the new one")
    hidden = set(clean_cells(data.hide))
    revealed = (set(clean_cells(row.revealed)) - hidden) | set(clean_cells(data.reveal))
    if len(revealed) > MAX_CELLS:
        raise HTTPException(400, f"A map can have at most {MAX_CELLS} revealed cells")
    row.revealed = [list(cell) for cell in sorted(revealed)]
    return _saved(db, campaign_id, page)


def get_fogged_map(
    campaign_id: str,
    page_id: str,
    request: Request,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """The page's map as its players see it, as WebP. 404 while its fog is off."""
    _c, page = _map_page(db, campaign_id, page_id, current_user)
    fog = fog_over(db, page)
    if fog is None or fog.picture is None:
        raise HTTPException(404, "This map has no fog")
    etag = f'"{fog.version}"'
    headers = {**_CACHE, "ETag": etag}
    if etag_matches(request, etag):
        return Response(status_code=304, headers=headers)
    path, upright = fog.picture
    # Drawing a large map takes a moment, and needs nothing from the database.
    release_connection(db)
    try:
        data = fogged_picture(path, fog.grid, fog.cells, upright=upright)
    except FogError as exc:
        raise HTTPException(404, str(exc)) from None
    return Response(content=data, media_type="image/webp", headers=headers)
