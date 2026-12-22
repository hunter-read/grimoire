"""Small copies of a track's artwork, for lists, the queue and the player bar.

A track's cover is whatever the library holds: often a several-megabyte scan in
the album's folder, or a picture inside the audio file itself, which takes a
read of the file to get at. A list of an album's tracks showed that same picture
once per track, at full size.

The copy is cached under what it was made from rather than the track, so an
album's tracks share one, and a cover that changes gets a new one. They are kept
with the rendered pages and previews, whose size limit removes the ones no
longer used (``content_cache.sweep_page_cache``).
"""
import hashlib
import io
import os
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Callable, Literal, Optional

from ...config import PAGE_CACHE_DIR, logger
from ...indexer import _extract_embedded_art
from ...indexer.thumbnails import thumbnail_bytes
from ..render_cache import CachedRender, get_or_render

#: The sizes that can be asked for: named, so a request cannot fill the cache
#: with one copy per pixel.
ArtworkSize = Literal["thumb"]
_PIXELS: dict[ArtworkSize, tuple[int, int]] = {"thumb": (320, 320)}


@dataclass(frozen=True)
class SmallArtwork:
    """A small copy that may still have to be made: ``etag`` is known without it."""

    etag: str
    _key: str
    _size: ArtworkSize
    _source: Callable[[], Any]

    def render(self) -> Optional[CachedRender]:
        """The WebP image, or None when the artwork is not a readable image."""

        def make() -> bytes:
            try:
                return thumbnail_bytes(self._source(), _PIXELS[self._size])
            except Exception as e:
                raise _Unreadable(str(e)) from e

        name = f"art_{self._key}_{self._size}"
        try:
            # Not counted against the page render limit: a gallery asks for a
            # screen of these at once, and a refused one would show as no cover.
            return get_or_render(
                f"audioart:{name}", os.path.join(PAGE_CACHE_DIR, f"{name}.webp"), make, limited=False
            )
        except _Unreadable as e:
            logger.warning("Could not make a small copy of audio artwork: %s", e)
            return None


class _Unreadable(Exception):
    """The artwork could not be decoded."""


def _artwork(key: str, size: ArtworkSize, source: Callable[[], Any]) -> SmallArtwork:
    return SmallArtwork(etag=f'"{key}-{size}"', _key=key, _size=size, _source=source)


def small_cover(path: str, size: ArtworkSize) -> Optional[SmallArtwork]:
    """A small copy of an image file, or None when the file is gone."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    key = hashlib.sha1(f"{path}:{st.st_size}:{st.st_mtime_ns}".encode("utf-8", "surrogateescape"))
    return _artwork(key.hexdigest()[:16], size, lambda: path)


@lru_cache(maxsize=20_000)
def _embedded_key(filepath: str, size: int, mtime_ns: int) -> Optional[str]:
    """A digest of the picture inside an audio file; None when there is none to
    shrink (an SVG is served as it is).

    Remembered per version of the file, so asking whether a copy is still
    current does not read the whole picture out of the track every time.
    """
    art = _extract_embedded_art(filepath)
    if art is None or "svg" in (art[1] or "").lower():
        return None
    return hashlib.sha1(art[0]).hexdigest()[:16]


def small_embedded(filepath: str, size: ArtworkSize) -> Optional[SmallArtwork]:
    """A small copy of the picture inside an audio file, or None when there is
    none to shrink."""
    try:
        st = os.stat(filepath)
    except OSError:
        return None
    key = _embedded_key(filepath, st.st_size, st.st_mtime_ns)
    if key is None:
        return None

    def source() -> io.BytesIO:
        art = _extract_embedded_art(filepath)
        return io.BytesIO(art[0] if art else b"")

    return _artwork(key, size, source)
