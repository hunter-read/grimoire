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
import errno
import hashlib
import io
import os
import threading
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Callable, Literal, Optional

from ...config import PAGE_CACHE_DIR, logger
from ...indexer import _extract_embedded_art
from ...indexer.thumbnails import thumbnail_bytes
from ..render_cache import get_or_render

#: The sizes that can be asked for: named, so a request cannot fill the cache
#: with one copy per pixel.
ArtworkSize = Literal["thumb"]
_PIXELS: dict[ArtworkSize, int] = {"thumb": 320}

# Copies being made at once. A gallery asks for a screen of covers together, and
# a large PNG takes seconds and hundreds of megabytes to decode; the rest wait.
_making = threading.BoundedSemaphore(3)

# Artwork that turned out not to be a readable image, so an album's tracks do not
# each try it again. The keys change with the artwork, so a mended one is tried.
_unreadable: set[str] = set()
_UNREADABLE_LIMIT = 10_000


@dataclass(frozen=True)
class SmallArtwork:
    """A small copy that may still have to be made: ``etag`` is known without it."""

    #: What it is made from and how large, in a name safe for a file.
    name: str
    _pixels: int
    #: The file it is made from.
    _of: str
    _source: Callable[[], Any]

    @property
    def etag(self) -> str:
        return f'"{self.name}"'

    def render(self) -> Optional[bytes]:
        """The WebP image, or None when the artwork is not a readable image."""

        def make() -> bytes:
            if self.name in _unreadable:  # found out while this one waited
                raise _Unreadable
            try:
                with _making:
                    return thumbnail_bytes(
                        self._source(), (self._pixels, self._pixels), as_shown=True
                    )
            except Exception as e:
                logger.warning("Could not make a small copy of the artwork of %s: %s", self._of, e)
                # A disk or memory error may pass, and says nothing about the image.
                if not getattr(e, "errno", None) and not isinstance(e, MemoryError):
                    if len(_unreadable) >= _UNREADABLE_LIMIT:
                        _unreadable.clear()
                    _unreadable.add(self.name)
                raise _Unreadable from e

        if self.name in _unreadable:
            return None
        key = f"audioart:{self.name}"
        path = os.path.join(PAGE_CACHE_DIR, f"art_{self.name}.webp")
        try:
            # Not counted against the page render limit: a refused cover would
            # show as no cover, where one that waits its turn just comes later.
            try:
                return get_or_render(key, path, make, limited=False).read()
            except FileNotFoundError:  # swept away between being found and read
                return get_or_render(key, path, make, limited=False).read()
        except _Unreadable:
            return None


class _Unreadable(Exception):
    """The artwork could not be decoded."""


class _NoArt(Exception):
    """There is no picture in the audio file, or none to shrink."""


def _artwork(
    key: str, size: ArtworkSize, path: str, source: Callable[[], Any]
) -> SmallArtwork:
    pixels = _PIXELS[size]
    return SmallArtwork(name=f"{key}_{pixels}", _pixels=pixels, _of=path, _source=source)


def small_cover(path: str, size: ArtworkSize) -> Optional[SmallArtwork]:
    """A small copy of an image file, or None when the file is gone."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    key = hashlib.sha1(f"{path}:{st.st_size}:{st.st_mtime_ns}".encode("utf-8", "surrogateescape"))
    return _artwork(key.hexdigest()[:16], size, path, lambda: path)


@lru_cache(maxsize=20_000)
def _embedded_key(filepath: str, size: int, mtime_ns: int) -> str:
    """A digest of the picture inside an audio file. Raises _NoArt when there is
    none to shrink: no picture, one that could not be read just now, or an SVG,
    which is served as it is.

    Remembered per version of the file, so asking whether a copy is still
    current does not read the whole picture out of the track every time.
    """
    art = _extract_embedded_art(filepath)
    if art is None or "svg" in (art[1] or "").lower():
        raise _NoArt
    return hashlib.sha1(art[0]).hexdigest()[:16]


def small_embedded(filepath: str, size: ArtworkSize) -> Optional[SmallArtwork]:
    """A small copy of the picture inside an audio file, or None when there is
    none to shrink."""
    try:
        st = os.stat(filepath)
    except OSError:
        return None
    try:
        key = _embedded_key(filepath, st.st_size, st.st_mtime_ns)
    except _NoArt:
        return None

    def source() -> io.BytesIO:
        art = _extract_embedded_art(filepath)
        if art is None:  # there a moment ago: a read that failed, not a bad picture
            raise OSError(errno.EIO, "could not read the picture in the file")
        return io.BytesIO(art[0])

    return _artwork(key, size, filepath, source)
