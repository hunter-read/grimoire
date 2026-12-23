"""The part of a map page its players have not discovered yet (issue #138).

A GM lays a grid of hexes or squares over a map page and reveals its cells as
the party explores. Everyone else gets a picture drawn here, on the server, with
the rest painted over: what is hidden never reaches their browser, so it can't be
dug out of it. ``routers/campaigns/_wiki_fog.py`` decides who that is.

Lengths are fractions of the picture's *width*, both across and down, so a cell
is as wide as it is tall whatever the picture's shape, and the grid stays put
when the map is swapped for a copy at another resolution. ``size`` is the
distance between the middles of two neighbouring cells. Cells are numbered by
column and row, from the one centred on ``(offset_x, offset_y)``; every second
row of hexes is set half a cell along (every second column, for ``hex_flat``).

``frontend/src/components/campaigns/wikiMap/fogGeometry.ts`` does the same sums
to draw the grid a GM paints on. The two must agree.
"""
import io
import math
import os
import threading
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Iterable, Optional

from ..media.maps import render_map_preview

HEX = "hex"  # points up, in rows
HEX_FLAT = "hex_flat"  # flat side up, in columns
SQUARE = "square"
SHAPES = (HEX, HEX_FLAT, SQUARE)

MIN_SIZE = 0.0125
MAX_SIZE = 0.5
# More cells than the smallest size puts on a picture twice as tall as it is wide.
MAX_CELLS = 20_000
MAX_INDEX = 2_000

# How wide the picture is drawn; the reader zooms into it (``MAX_SCALE``).
WIDTH = 3000
# The largest campaign image drawn. A library map is held to MAX_IMAGE_PIXELS
# instead, which the administrator sets for files they put there.
_MAX_PIXELS = 100_000_000
# What covers the hidden part. Solid: anything see-through would show the map.
_COVER = (24, 22, 28)

_ROW = math.sqrt(3) / 2  # between two rows of hexes, as a share of ``size``
_RADIUS = 1 / math.sqrt(3)  # from a hex's middle to its points, likewise

Cell = tuple[int, int]


class FogError(ValueError):
    """The map can't be drawn."""


@dataclass(frozen=True)
class Grid:
    shape: str
    size: float
    offset_x: float
    offset_y: float

    def centre(self, cell: Cell) -> tuple[float, float]:
        column, row = cell
        x: float = column
        y: float = row
        if self.shape == HEX:
            x, y = column + (0.5 if row % 2 else 0), row * _ROW
        elif self.shape == HEX_FLAT:
            x, y = column * _ROW, row + (0.5 if column % 2 else 0)
        return self.offset_x + x * self.size, self.offset_y + y * self.size

    def cell_at(self, x: float, y: float) -> Cell:
        """The cell holding a point: the one whose middle is nearest."""
        u, v = (x - self.offset_x) / self.size, (y - self.offset_y) / self.size
        if self.shape == HEX:
            v /= _ROW
        elif self.shape == HEX_FLAT:
            u /= _ROW
        near = (math.floor(u + 0.5), math.floor(v + 0.5))
        if self.shape == SQUARE:
            return near
        around = [
            (near[0] + across, near[1] + down) for across in (-1, 0, 1) for down in (-1, 0, 1)
        ]
        return min(around, key=lambda cell: (math.dist(self.centre(cell), (x, y)), cell))

    def corners(self, cell: Cell) -> list[tuple[float, float]]:
        x, y = self.centre(cell)
        if self.shape == SQUARE:
            half = self.size / 2
            return [(x - half, y - half), (x + half, y - half), (x + half, y + half), (x - half, y + half)]
        radius = self.size * _RADIUS
        turn = math.pi / 6 if self.shape == HEX else 0.0
        return [
            (x + radius * math.cos(turn + k * math.pi / 3), y + radius * math.sin(turn + k * math.pi / 3))
            for k in range(6)
        ]


def clean_cells(raw: Any) -> list[Cell]:
    """Stored or imported cells, sorted and without duplicates or anything that isn't one."""
    cells: set[Cell] = set()
    for item in raw if isinstance(raw, (list, tuple)) else ():
        if (
            isinstance(item, (list, tuple))
            and len(item) == 2
            and all(type(n) is int and abs(n) <= MAX_INDEX for n in item)
        ):
            cells.add((item[0], item[1]))
        if len(cells) >= MAX_CELLS:
            break
    return sorted(cells)


def _version(path: str) -> int:
    try:
        return os.stat(path).st_mtime_ns
    except OSError as exc:
        raise FogError("The map's file is missing") from exc


def aspect(path: str, upright: bool) -> Optional[float]:
    """The picture's height over its width as a browser shows it, or None if it can't be read."""
    try:
        return _aspect(path, _version(path), upright)
    except FogError:
        return None


@lru_cache(maxsize=512)
def _aspect(path: str, version: int, upright: bool) -> Optional[float]:
    from PIL import Image

    try:
        with Image.open(path) as img:
            width, height = img.size
            # A sideways photo, which the browser turns: see ``fogged_picture``.
            if upright and img.getexif().get(0x0112, 1) in (5, 6, 7, 8):
                width, height = height, width
    except Exception:  # noqa: BLE001 - an unreadable picture has no shape
        return None
    return height / width if width else None


# One at a time: a map can be a hundred megapixels, and a reveal sends everyone
# at the table for the new picture at once.
_render_lock = threading.Lock()


def fogged_picture(path: str, grid: Grid, revealed: Iterable[Cell], *, upright: bool) -> bytes:
    """The map as WebP with only the ``revealed`` cells showing. Raises :class:`FogError`.

    ``upright`` turns a picture the way its EXIF says, as a browser does with a
    campaign's own image. A library map is shown from a render that has no EXIF
    left, so it is not turned.
    """
    cells = tuple(sorted(set(revealed)))
    version = _version(path)
    with _render_lock:
        return _render(path, version, grid, cells, upright)


# Kept in memory, not in the page cache on disk: every reveal is another picture,
# and the old ones are never asked for again.
@lru_cache(maxsize=16)
def _render(path: str, version: int, grid: Grid, cells: tuple[Cell, ...], upright: bool) -> bytes:
    from PIL import Image, ImageDraw

    try:
        with _picture(path, upright) as picture:
            width, height = picture.size
            shown = Image.new("L", picture.size, 0)
            draw = ImageDraw.Draw(shown)
            for cell in cells:
                draw.polygon([(x * width, y * width) for x, y in grid.corners(cell)], fill=255)
            out = io.BytesIO()
            covered = Image.composite(picture, Image.new("RGB", (width, height), _COVER), shown)
            covered.save(out, format="WEBP", quality=82, method=0)
        return out.getvalue()
    except FogError:
        raise
    except Exception as exc:
        raise FogError("The map could not be read") from exc


def _picture(path: str, upright: bool) -> Any:
    """The whole map as an RGB image no wider than ``WIDTH``."""
    from PIL import Image, ImageOps

    if not upright:
        return Image.open(io.BytesIO(render_map_preview(path, WIDTH))).convert("RGB")
    with Image.open(path) as source:
        if source.width * source.height > _MAX_PIXELS:
            raise FogError("The map is too large to draw")
        # Shrunk first, turned after, so a large photo is only decoded once.
        source.thumbnail((WIDTH, WIDTH), Image.Resampling.LANCZOS)
        return ImageOps.exif_transpose(source).convert("RGB")
