"""Personal tools: the caller's own theme.

Mostly for a companion app rather than a model: an app connected over MCP can
take on the colours its user picked in Grimoire (issue #1162).
"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from ... import api_keys
from ...services.theme_palettes import effective_palettes
from ._base import Tool, ToolContext


class GetThemeArgs(BaseModel):
    pass


def get_theme(args: GetThemeArgs, ctx: ToolContext) -> dict[str, Any]:
    from ...routers.themes.core import list_themes

    # No app mode asked for: the app itself always opens in the default one.
    found = list_themes(app_mode=None, current_user=ctx.user, db=ctx.db)
    theme_id = found["theme_id"]
    # Installed first, then built-in, as the app resolves an id. One that is
    # neither falls back to the default palette there, so it does here too.
    theme = next((t for t in found["installed"] if t["id"] == theme_id), None) or next(
        (t for t in found["built_in"] if t["id"] == theme_id), None
    )
    if theme is None:
        theme = next(t for t in found["built_in"] if t["id"] == "")
    return {
        "id": theme["id"],
        "name": theme["name"],
        "mode": found["mode"],
        "colors": effective_palettes(theme["app_mode"], theme.get("variants")),
    }


TOOLS = (
    Tool(
        name="get_theme",
        title="Get the user's theme",
        description=(
            "The theme the user picked in Grimoire, as JSON: its id and name, their color "
            "mode (light, dark or system, which follows their device), and every color as "
            "CSS values for both light and dark. Use it to make something match how the "
            "user's Grimoire looks."
        ),
        arguments=GetThemeArgs,
        permission="personal",
        level=api_keys.LEVEL_READ,
        run=get_theme,
    ),
)
