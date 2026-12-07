"""Serve a rendered WebP through the Valkey and on-disk render caches.

Shared by whole-page renders (pages.py) and zoom tiles (tiles.py). The caching,
single-flight and RENDER_QUEUE_LIMIT admission live in
``services/render_cache.py``, which the MCP ``view_page`` tool uses too; this
module only turns what it finds into a response. A disk hit is streamed from
the file rather than read whole.
"""
import io
from typing import Callable

from fastapi.responses import Response, StreamingResponse

from .._user_files import serve_user_file
from ...services.render_cache import get_or_render


def serve_cached_render(
    valkey_key: str,
    cache_path: str,
    headers: dict[str, str],
    render: Callable[[], bytes],
) -> Response:
    """The cached WebP for ``valkey_key``/``cache_path``, rendering it on a miss."""
    found = get_or_render(valkey_key, cache_path, render)
    if found.path is not None:
        return serve_user_file(found.path, "image/webp", headers=headers)
    return StreamingResponse(io.BytesIO(found.read()), media_type="image/webp", headers=headers)
