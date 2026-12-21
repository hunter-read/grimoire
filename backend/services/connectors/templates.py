"""Filling in a connector's templates.

See ``backend/addons/connector_manifest.py`` for the syntax. Rendering only
looks values up and writes them in: there is no expression, no call and no
loop, so a definition can do nothing a template could not spell out.
"""
import json
from typing import Any, Callable, Optional
from urllib.parse import quote

from ...addons.connector_manifest import PLACEHOLDER
from .errors import ConnectorError

#: Anything that is not plain data stays as it is when it is the whole value - a
#: file part, which the request builder recognises - and is refused as text.
Lookup = Callable[[str], Any]


def lookup_in(context: dict[str, Any]) -> Lookup:
    """A lookup over ``context``: ``a.b.c`` walks nested dicts; missing is None.

    A value may be a function, worked out only when a template asks for it
    (a map's grid, which means measuring the picture).
    """

    def find(name: str) -> Any:
        value: Any = context
        for part in name.split("."):
            if isinstance(value, dict):
                value = value.get(part)
            else:
                return None
            if callable(value):
                value = value()
            if value is None:
                return None
        return value

    return find


def as_text(value: Any) -> str:
    """A value written into text: JSON for structures, lower-case booleans."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float, str)):
        return str(value)
    if isinstance(value, (dict, list)):
        return json.dumps(value, separators=(",", ":"))
    raise ConnectorError("A file can only be sent as a whole multipart field", status=500)


def _whole(template: str) -> Optional[str]:
    match = PLACEHOLDER.fullmatch(template)
    return match.group(1) if match else None


def render(value: Any, find: Lookup) -> Any:
    """A JSON template filled in. A string that is one placeholder keeps its type."""
    if isinstance(value, str):
        whole = _whole(value)
        if whole is not None:
            return find(whole)
        return PLACEHOLDER.sub(lambda m: as_text(find(m.group(1))), value)
    if isinstance(value, list):
        return [render(item, find) for item in value]
    if isinstance(value, dict):
        return {as_text(render(key, find)): render(item, find) for key, item in value.items()}
    return value


def render_text(template: str, find: Lookup) -> str:
    """A template filled in as text."""
    return PLACEHOLDER.sub(lambda m: as_text(find(m.group(1))), template)


def render_path(template: str, find: Lookup) -> str:
    """A request path filled in, every value escaped as one URL segment.

    A value with a slash cannot add a segment, and one that is empty, ``.`` or
    ``..`` is refused rather than sent: either would make the path name
    something other than what the definition wrote.
    """

    def segment(match: Any) -> str:
        text = as_text(find(match.group(1)))
        if text in ("", ".", ".."):
            raise ConnectorError(f"Nothing to send for {{{match.group(1)}}}: pick one first")
        return quote(text, safe="")

    return PLACEHOLDER.sub(segment, template)
