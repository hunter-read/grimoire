"""Who a map page's fog hides things from, and what (issue #138).

The campaign's GMs see the whole map. While a page's fog is on, everyone else -
the page's author too, if they are a player - sees only the revealed cells: the
picture comes from ``wiki_fog.get_fogged_map`` instead of the library or the
campaign's files, whose id and name they aren't given, and a pin in a hidden
cell is not there at all. Anything that can't be worked out counts as hidden.

Turning the fog on is what shares the revealed part, so it shows even where the
map itself is linked to the campaign as GM only. A map players can still open
some other way gives the rest away; ``open_resource_id`` finds the usual one.
"""
import hashlib
import json
import os
from typing import Any, Optional

from sqlalchemy.orm import Session

from ...models import CampaignFile, CampaignResource, GenericMap, WikiMapFog, WikiPage
from ...services.campaigns.map_copies import FILES_DIR
from ...services.campaigns.map_fog import Cell, Grid, aspect, clean_cells

_FOG_FIELDS = ("enabled", "shape", "size", "offset_x", "offset_y")


def map_file(db: Session, page: WikiPage) -> Optional[tuple[str, bool]]:
    """The file of a map page's picture, and whether it is one a browser turns by
    its EXIF (a campaign image, shown as it is). None when it has none to show."""
    if page.map_id:
        m = db.query(GenericMap).filter_by(id=page.map_id).first()
        if m is not None and not m.is_missing:
            return m.filepath, False
    if page.map_file_id:
        cf = (
            db.query(CampaignFile)
            .filter_by(id=page.map_file_id, campaign_id=page.campaign_id)
            .first()
        )
        if cf is not None:
            return os.path.join(FILES_DIR, os.path.basename(cf.stored_path)), True
    return None


class Fog:
    """A page's fog, for somebody it hides things from."""

    def __init__(self, row: WikiMapFog, picture: Optional[tuple[str, bool]]) -> None:
        self.grid = grid_of(row)
        self.cells: frozenset[Cell] = frozenset(clean_cells(row.revealed))
        self.picture = picture
        self._aspect = aspect(*picture) if picture else None

    def hides(self, x: float, y: float) -> bool:
        """Whether a spot, given like a pin's as fractions of the picture, is hidden."""
        if self._aspect is None:
            return True
        return self.grid.cell_at(x, y * self._aspect) not in self.cells

    @property
    def version(self) -> str:
        """Changes whenever the picture does, for the URL it is fetched by."""
        path = self.picture[0] if self.picture else ""
        try:
            stamp = os.stat(path).st_mtime_ns
        except OSError:
            stamp = 0
        grid = self.grid
        told = [path, stamp, grid.shape, grid.size, grid.offset_x, grid.offset_y, sorted(self.cells)]
        return hashlib.sha256(json.dumps(told).encode()).hexdigest()[:16]


def grid_of(row: WikiMapFog) -> Grid:
    return Grid(row.shape, row.size, row.offset_x, row.offset_y)


def fog_over(db: Session, page: WikiPage) -> Optional[Fog]:
    """The fog that hides part of ``page``'s map from whoever isn't a GM, if it is on."""
    if page.page_type != "map":
        return None
    row = page.map_fog
    if row is None or not row.enabled:
        return None
    return Fog(row, map_file(db, page))


def fog_columns(row: Optional[WikiMapFog]) -> Optional[dict[str, Any]]:
    """A page's fog as plain values, to keep in the trash or an export."""
    if row is None:
        return None
    values = {field: getattr(row, field) for field in _FOG_FIELDS}
    return {**values, "revealed": [list(cell) for cell in clean_cells(row.revealed)]}


def open_resource_id(db: Session, page: WikiPage) -> Optional[str]:
    """The campaign resource through which players can open the whole map, if any."""
    kind, item = ("map", page.map_id) if page.map_id else ("file", page.map_file_id)
    if not item:
        return None
    row = (
        db.query(CampaignResource.id)
        .filter(
            CampaignResource.campaign_id == page.campaign_id,
            CampaignResource.resource_type == kind,
            CampaignResource.resource_id == item,
            CampaignResource.visibility != "gm",
        )
        .first()
    )
    return row[0] if row else None


def fog_out(db: Session, page: WikiPage) -> Optional[dict[str, Any]]:
    """The fog as a GM works on it: the grid and every revealed cell."""
    columns = fog_columns(page.map_fog)
    if columns is None or page.page_type != "map":
        return None
    return {**columns, "open_resource_id": open_resource_id(db, page)}
