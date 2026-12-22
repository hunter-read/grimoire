"""Pydantic schemas for the saved-filters API."""
import json
from typing import Any, Optional

from pydantic import BaseModel, field_validator

from ...services import untrusted_yaml

# Browsable content areas a saved filter can belong to. The Armory's systems
# and books have scopes of their own, so a default set in the Library is not
# applied to the Armory, nor the other way round.
VALID_SCOPES = {
    "systems", "books", "armory-systems", "armory-books", "maps", "tokens", "audio", "models",
}

# A filter's state is a page's handful of filter values. These bound what one
# can hold, so a state that could not be sent back is never stored: nested too
# deep, it would fail every later read of the user's filters.
STATE_MAX_DEPTH = 10
STATE_MAX_BYTES = 64 * 1024


def _bounded_state(v: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
    if v is None:
        return v
    if untrusted_yaml.too_deep(v, STATE_MAX_DEPTH):
        raise ValueError(f"state is nested more than {STATE_MAX_DEPTH} levels deep")
    if len(json.dumps(v, default=str).encode()) > STATE_MAX_BYTES:
        raise ValueError("state is too large")
    return v


class SavedFilterCreate(BaseModel):
    scope: str
    name: str
    state: dict[str, Any] = {}
    is_default: bool = False

    _state = field_validator("state")(_bounded_state)

    @field_validator("scope")
    @classmethod
    def valid_scope(cls, v: str) -> str:
        if v not in VALID_SCOPES:
            raise ValueError(f"scope must be one of: {', '.join(sorted(VALID_SCOPES))}")
        return v

    @field_validator("name")
    @classmethod
    def name_not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("name must not be blank")
        return v


class SavedFilterUpdate(BaseModel):
    name: Optional[str] = None
    state: Optional[dict[str, Any]] = None
    is_default: Optional[bool] = None

    _state = field_validator("state")(_bounded_state)

    @field_validator("name")
    @classmethod
    def name_not_blank(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        v = v.strip()
        if not v:
            raise ValueError("name must not be blank")
        return v


class SavedFilterOut(BaseModel):
    """One preset, as built by `core._serialize`.

    `scope` and `name` are NOT NULL columns; `state` and `is_default` are
    coalesced by the serializer (`f.state or {}`, `bool(f.is_default)`), so all
    four stay required even though the columns only carry a `default=`.
    """

    id: str
    scope: str
    name: str
    state: dict[str, Any]
    is_default: bool


class SavedFiltersResponse(BaseModel):
    filters: list[SavedFilterOut]


class StatusResponse(BaseModel):
    status: str
