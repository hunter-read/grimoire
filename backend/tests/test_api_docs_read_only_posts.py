"""docs/api.md lists every route an API key's Read level reaches with POST."""
import re
from pathlib import Path

from backend import api_keys
from backend.main import app
from backend.route_table import endpoint_routes

DOC = Path(__file__).resolve().parents[2] / "docs" / "api.md"
HEADING = "**Read-only `POST`s.**"


def _shape(path: str) -> str:
    """A route path with its parameters unnamed: `{id}` and `{book_id}` read alike."""
    return re.sub(r"\{[^}]*\}", "{}", path)


def _documented() -> set[str]:
    text = DOC.read_text(encoding="utf-8")
    assert HEADING in text, f"docs/api.md no longer has the {HEADING} paragraph"
    start = text.index(HEADING)
    paragraph = text[start : text.index("\n\n", start)]
    return {_shape(p) for p in re.findall(r"`(?:POST )?(/api/[^`]+)`", paragraph)}


def _read_level_writes() -> set[str]:
    """Every non-GET route a key holding Read on its area may call."""
    found = set()
    for route in endpoint_routes(app.routes):
        if api_keys.route_permission(route) is None:
            continue
        for method in set(route.methods) - {"GET", "HEAD"}:
            if api_keys.required_level(route, method) == api_keys.LEVEL_READ:
                found.add(_shape(route.path))
    return found


def test_the_docs_list_every_read_only_post():
    reachable = _read_level_writes()
    assert reachable, "found no read-only POSTs: the route walk is broken"
    assert _documented() == reachable
