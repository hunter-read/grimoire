"""Schemas for books shown on more than one system's shelf (issue #446).

Shared by the books router (a book's links) and the systems router (a shelf's
linked books), so both name a system the same way.
"""
from typing import Optional

from pydantic import BaseModel, Field, field_validator

from ..services.library_fs import is_category_name

# The width of ``book_system_links.category``, as of ``books.category``.
LINK_CATEGORY_MAX_LENGTH = 100


class LinkedSystemRef(BaseModel):
    """A system a book is linked to, or the system a linked book lives in."""

    id: str
    name: str
    # "ttrpg" (books/) or "wargame" (armory/), for the link to the system page.
    game_type: str = "ttrpg"
    # One-page games keep raw folder names, which the client prettifies.
    is_one_page: bool = False


class BookSystemLinkRef(LinkedSystemRef):
    """A system a book is linked onto, and the category it stands under there."""

    # Null: the book's own category (issue #1062).
    category: Optional[str] = None


def _link_category(v: Optional[str]) -> Optional[str]:
    """A category for a linked shelf: trimmed, and blank meaning the book's own.

    Held to the rules of a book's own category, which names a folder, so a
    category picked for a link is one a book could be filed under too.
    """
    if v is None:
        return None
    v = v.strip()
    if not v:
        return None
    if len(v) > LINK_CATEGORY_MAX_LENGTH:
        raise ValueError(f"category can be at most {LINK_CATEGORY_MAX_LENGTH} characters")
    if not is_category_name(v):
        raise ValueError(
            "category can't contain /, \\, .. or control characters, or start with a dot"
        )
    return v


class BookSystemLinkCreate(BaseModel):
    """Link a book onto another system's shelf."""

    system_id: str = Field(..., min_length=1, max_length=36)
    # The category it stands under on that shelf; null or blank for its own.
    category: Optional[str] = None

    _check_category = field_validator("category")(_link_category)


class BookSystemLinkUpdate(BaseModel):
    """Change the category a linked book stands under on that shelf."""

    # Null or blank puts it back under the book's own category. Required, so a
    # body that names no category is refused rather than read as a reset.
    category: Optional[str] = Field(...)

    _check_category = field_validator("category")(_link_category)
