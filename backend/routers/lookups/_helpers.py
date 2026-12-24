"""Shared helpers for the lookups router."""
from typing import Any

from sqlalchemy.orm import Session

from ...models import (
    Book,
    DiceMaterial,
    GameSystem,
    Genre,
    License,
    ParentSystem,
    SystemFamily,
)


def serialize_genre(g: Genre) -> dict[str, Any]:
    return {
        "id": g.id,
        "name": g.name,
        "parent_id": g.parent_id,
        "is_default": bool(g.is_default),
        "sort_order": g.sort_order or 0,
    }


def serialize_family(f: SystemFamily) -> dict[str, Any]:
    return {
        "id": f.id,
        "name": f.name,
        "is_default": bool(f.is_default),
        "sort_order": f.sort_order or 0,
    }


def serialize_parent_system(p: ParentSystem) -> dict[str, Any]:
    return {
        "id": p.id,
        "name": p.name,
        "is_default": bool(p.is_default),
        "sort_order": p.sort_order or 0,
    }


def serialize_license(lic: License) -> dict[str, Any]:
    return {
        "id": lic.id,
        "name": lic.name,
        "is_default": bool(lic.is_default),
        "sort_order": lic.sort_order or 0,
    }


def serialize_dice_material(d: DiceMaterial) -> dict[str, Any]:
    return {
        "id": d.id,
        "name": d.name,
        "group": d.group or "Custom",
        "is_default": bool(d.is_default),
        "sort_order": d.sort_order or 0,
    }


# Rows changed per query when a name is taken off them.
LOOKUP_BATCH = 500


def _matches(field: Any, name: str) -> bool:
    """Case-insensitive test whether a JSON list / scalar column holds ``name``."""
    if field is None:
        return False
    wanted = name.strip().lower()
    if isinstance(field, list):
        return any(str(v).strip().lower() == wanted for v in field)
    return str(field).strip().lower() == wanted


def _detach_text(db: Session, column: Any, name: str) -> None:
    """Empty ``column`` on every row naming ``name``."""
    held = {value for (value,) in db.query(column).distinct() if _matches(value, name)}
    if held:
        db.query(column.class_).filter(column.in_(held)).update(
            {column: ""}, synchronize_session=False
        )


def _detach_list(db: Session, column: Any, name: str) -> None:
    """Take ``name`` out of the JSON list ``column`` of every row holding it."""
    model = column.class_
    held = [row_id for row_id, values in db.query(model.id, column) if _matches(values, name)]
    for start in range(0, len(held), LOOKUP_BATCH):
        for row in db.query(model).filter(model.id.in_(held[start : start + LOOKUP_BATCH])):
            kept = [v for v in getattr(row, column.key) if not _matches(v, name)]
            setattr(row, column.key, kept)


def detach_genres(db: Session, names: list[str]) -> None:
    for name in names:
        _detach_list(db, GameSystem.genres, name)
        _detach_list(db, Book.genres, name)


def detach_family(db: Session, name: str) -> None:
    _detach_text(db, GameSystem.system_family, name)


def detach_parent_system(db: Session, name: str) -> None:
    _detach_text(db, GameSystem.parent_system, name)


def detach_license(db: Session, name: str) -> None:
    _detach_text(db, GameSystem.license, name)
    _detach_text(db, Book.license, name)


def detach_dice_material(db: Session, name: str) -> None:
    _detach_list(db, GameSystem.dice_materials, name)


def genre_and_descendants(genre: Genre) -> list[str]:
    """The names that go when ``genre`` is deleted: its own and all those nested under it."""
    names = [genre.name]
    for child in genre.children:
        names.extend(genre_and_descendants(child))
    return names


def count_genre_usage(db: Session, names: list[str]) -> int:
    """Count systems + books whose ``genres`` list contains any of ``names``.

    JSON membership isn't portable in SQLite without json1 filtering, so this
    loads the (small) candidate columns and checks in Python. Genre lists are
    tiny and the lookup-management screens are admin-only, so the cost is fine.
    """
    count = 0
    for (genres,) in db.query(GameSystem.genres).all():
        if any(_matches(genres, name) for name in names):
            count += 1
    for (genres,) in db.query(Book.genres).all():
        if any(_matches(genres, name) for name in names):
            count += 1
    return count


def count_family_usage(db: Session, name: str) -> int:
    """Count systems whose ``system_family`` equals ``name`` (case-insensitive)."""
    count = 0
    for (fam,) in db.query(GameSystem.system_family).all():
        if _matches(fam, name):
            count += 1
    return count


def count_parent_system_usage(db: Session, name: str) -> int:
    """Count systems whose ``parent_system`` equals ``name`` (case-insensitive)."""
    count = 0
    for (parent,) in db.query(GameSystem.parent_system).all():
        if _matches(parent, name):
            count += 1
    return count


def count_license_usage(db: Session, name: str) -> int:
    """Count systems + books whose ``license`` equals ``name`` (case-insensitive)."""
    count = 0
    for (lic,) in db.query(GameSystem.license).all():
        if _matches(lic, name):
            count += 1
    for (lic,) in db.query(Book.license).all():
        if _matches(lic, name):
            count += 1
    return count


def count_dice_material_usage(db: Session, name: str) -> int:
    """Count systems whose ``dice_materials`` list contains ``name``."""
    count = 0
    for (materials,) in db.query(GameSystem.dice_materials).all():
        if _matches(materials, name):
            count += 1
    return count
