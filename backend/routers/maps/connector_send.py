"""Sending a map to another service through a connector add-on."""
import os
from functools import lru_cache
from pathlib import Path
from typing import Optional

from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session

from ...auth import CurrentUser, require_not_guest
from ...config import get_db
from ...indexer import is_vtt_data
from ...models import GenericMap
from ...services import variants
from ...services.connectors import ConnectorError, FilePart, SendItem, image_part
from ...services.connectors.content import image_format
from ...services.media.access import assert_media_access
from ...services.media.map_export import export_grid, has_single_raster, uvtt_export
from ...services.media.maps import vtt_image_bytes
from .._connector_send import ConnectorSendRequest, run_send
from .core import _load_accessible_map


def _geometry_source(db: Session, user: CurrentUser, m: GenericMap) -> GenericMap:
    """The map whose Universal VTT file to send: this picture's own ``.uvtt``, if it has one.

    A picture linked to a real Universal VTT file has its walls, doors and
    lights in that file, so that is the one worth sending - if the caller may
    read it too. Only a ``.uvtt`` linked as a variant *of this picture* counts:
    in a family with a day picture, a night picture and the day picture's
    ``.uvtt``, sending the night picture must not send the day one.
    """
    if is_vtt_data(m.filename) or m.variant_parent_id:
        return m
    for child in variants.variants_of(db, GenericMap, m.id):
        if (
            (child.variant_kind == "universal-vtt" or is_vtt_data(child.filename))
            and os.path.exists(child.filepath)
        ):
            try:
                assert_media_access(db, user, "map", child.id)
            except HTTPException:
                continue
            return child
    return m


def _uvtt_part(source: GenericMap) -> FilePart:
    try:
        data = uvtt_export(source)
    except ValueError as exc:
        raise ConnectorError(str(exc)) from None
    return FilePart(
        filename=f"{Path(source.filename).stem or 'map'}.uvtt",
        mime="application/json",
        format="json",
        data=data,
    )


def _image_part(source: GenericMap) -> Optional[FilePart]:
    if is_vtt_data(source.filename):
        try:
            data = vtt_image_bytes(source.filepath)
        except ValueError as exc:
            raise ConnectorError(str(exc)) from None
        fmt = image_format(data) or "png"
        return FilePart(
            filename=f"{Path(source.filename).stem}.{fmt}", mime=f"image/{fmt}", format=fmt, data=data
        )
    part = image_part(source.filepath, source.filename)
    if part is None:
        raise ConnectorError("This map's picture cannot be read")
    return part


def send_map(
    map_id: str,
    connector_id: str,
    data: ConnectorSendRequest,
    current_user: CurrentUser = Depends(require_not_guest),
    db: Session = Depends(get_db),
):
    """Send a map - its picture, grid, walls, doors and lights - to another service."""
    m = _load_accessible_map(map_id, current_user, db)
    if not has_single_raster(m):
        raise HTTPException(400, "Only picture maps can be sent")
    source = _geometry_source(db, current_user, m)

    # Measuring the picture is real work on a large map: only when a template
    # asks for the grid, and after the database connection is given back.
    @lru_cache(maxsize=1)
    def grid() -> dict:
        return export_grid(source, is_vtt_data(source.filename))[1]

    item = SendItem(
        kind="map",
        item_id=m.id,
        fields={
            "name": Path(m.filename).stem,
            "description": m.description or "",
            "grid_px": lambda: grid().get("px"),
            "width_cells": lambda: grid().get("width"),
            "height_cells": lambda: grid().get("height"),
        },
        # The picture is always the one opened; only the geometry may come
        # from its .uvtt.
        files={"uvtt": lambda: _uvtt_part(source), "image": lambda: _image_part(m)},
    )
    return run_send(db, current_user, connector_id, item, data)
