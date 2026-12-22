"""The systems list as the Library's grid draws it: ``GET /systems?fields=card``.

A library of a few thousand systems is one response of several megabytes, and
the grid reads about half of each row. These rows hold that half, read as plain
columns: building an ORM object per system, and validating a response model over
them, was most of the time the listing took.

A row's fields are named and valued as in ``SystemSummary``, with two
differences: ``publishers`` holds names only, and a field with nothing to say
(empty, false, zero or null) is left out, since most rows have a dozen of them.
"""
from typing import Any, Optional

from ...models import GameSystem
from .._json_list_coercion import coerce_publisher_list, coerce_str_list
from .covers import has_cover_file

# What a card row, the listing's filters and its helpers read of a system.
CARD_COLUMNS = (
    GameSystem.id,
    GameSystem.name,
    GameSystem.description,
    GameSystem.publishers,
    GameSystem.cover_image,
    GameSystem.folder_cover_path,
    GameSystem.cover_book_id,
    GameSystem.genres,
    GameSystem.dice_materials,
    GameSystem.system_family,
    GameSystem.parent_system,
    GameSystem.edition,
    GameSystem.license,
    GameSystem.year,
    GameSystem.is_explicit,
    GameSystem.is_system_agnostic,
    GameSystem.is_one_page,
    GameSystem.container_kind,
    GameSystem.parent_id,
)


def serialize_system_card(
    system: Any,
    description: Optional[str],
    book_count: int,
    total_page_count: int,
    cover_book_id: Optional[str],
    tags: list[str],
    child_count: int,
    parent_id: Optional[str],
    parent_is_one_page: bool,
    collection: Optional[tuple[int, int]],
) -> dict[str, Any]:
    """One card row from a ``CARD_COLUMNS`` row and its ``description`` to show.

    ``parent_id`` is the container as the reader sees it (None when it is
    hidden from them). The rest is as in ``serialize_system_summary``. The JSON
    columns are normalised here, since no response model does it for these.
    """
    row = {
        "id": system.id,
        "name": system.name,
        "description": description,
        "publishers": [
            {"name": p.get("name") or ""} for p in coerce_publisher_list(system.publishers)
        ],
        "tags": tags,
        "genres": coerce_str_list(system.genres),
        "dice_materials": coerce_str_list(system.dice_materials),
        "system_family": system.system_family or "",
        "parent_system": system.parent_system or "",
        "edition": system.edition or "",
        "year": system.year,
        "book_count": book_count,
        "total_page_count": total_page_count,
        "collection_book_count": collection[0] if collection else book_count,
        "collection_page_count": collection[1] if collection else total_page_count,
        "cover_book_id": cover_book_id,
        "has_cover": has_cover_file(system),
        "is_explicit": bool(system.is_explicit),
        "is_system_agnostic": bool(system.is_system_agnostic),
        "is_one_page": bool(system.is_one_page),
        "container_kind": system.container_kind or "",
        "parent_id": parent_id,
        "parent_is_one_page": parent_is_one_page,
        "child_count": child_count,
    }
    # A name is always sent, even a blank one: the list is sorted on it.
    return {field: value for field, value in row.items() if value or field == "name"}
