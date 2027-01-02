"""Archive cover extraction and thumbnail generation.

Covers comic-book archive cover images (CBZ/CBR/CB7/CBT) and the timeout-guarded
thumbnail worker used during a scan for plain images, comic covers, and animated
battlemaps (.webm/.mp4). Fitz-backed documents (PDF/EPUB/DjVu) are handed to the
scan's helper process instead (see ``isolation``).
"""
import io
import os
import logging
import threading
from pathlib import Path
from typing import Any, Callable, Optional

from PIL import Image, ImageOps

from .constants import (
    ARCHIVE_EXTS,
    IMAGE_EXTS,
    MAP_VIDEO_EXTS,
    VTT_DATA_EXTS,
    _ARCHIVE_MEMBER_SIZE_CAP,
    _ARCHIVE_MIME,
    _COMIC_ARCHIVE_EXTS,
    _THUMBNAIL_TIMEOUT,
)
from .. import config
from . import quarantine
from .formats import FITZ_EXTS
from .models3d import THUMBNAILABLE_EXTS as MODEL_THUMBNAIL_EXTS

logger = logging.getLogger("grimoire.indexer")


# Pillow refuses to decode an image above twice ``MAX_IMAGE_PIXELS`` as a
# possible decompression bomb, a ceiling sized for untrusted web uploads. A
# 60x60in battlemap scanned at 300 DPI is 324 MP and entirely legitimate, so
# maps that size index with no thumbnail and only an error in the log.
#
# Applied only when the operator sets it: unset leaves Pillow's own default in
# place, so this changes nothing for anyone who has not opted in. See
# ``config.MAX_IMAGE_PIXELS`` for why it is off by default.
if config.MAX_IMAGE_PIXELS:
    Image.MAX_IMAGE_PIXELS = config.MAX_IMAGE_PIXELS


def archive_ext(filename: str) -> str:
    """Return the archive extension for *filename* (lowercased), or "".

    Handles two-part suffixes like ``.tar.gz``/``.tar.bz2`` that
    ``Path.suffix`` cannot, falling back to the single suffix otherwise.
    """
    lower = filename.lower()
    for ext in (".tar.gz", ".tar.bz2"):
        if lower.endswith(ext):
            return ext
    suffix = Path(lower).suffix
    return suffix if suffix in ARCHIVE_EXTS else ""


def archive_mime(arc_ext: str) -> str:
    """Return a MIME type for a known archive extension (falls back to octet-stream)."""
    return _ARCHIVE_MIME.get(arc_ext, "application/octet-stream")


def _extract_7z_member(zf: Any, name: str) -> Optional[bytes]:
    """Read a single member out of an open py7zr archive as bytes.

    Tolerant of the py7zr 0.x/1.x API split: 1.x removed ``SevenZipFile.read()``
    in favour of extracting through a ``BytesIOFactory``, while 0.x still has
    ``read()``. Try the factory path first, fall back to ``read()``, so the cover
    extraction works whichever version is installed. Returns None on any failure.
    """
    # py7zr 1.x: extract the chosen member into memory via BytesIOFactory.
    try:
        from py7zr.io import BytesIOFactory

        factory = BytesIOFactory(limit=_ARCHIVE_MEMBER_SIZE_CAP)
        zf.extract(targets=[name], factory=factory)
        bio = factory.get(name)
        if bio is not None:
            bio.seek(0)
            return bio.read()
        return None
    except ImportError:
        # py7zr < 1.0 has no py7zr.io.BytesIOFactory; fall through to the
        # 0.x read() API below. Any other error propagates.
        pass

    # py7zr 0.x: SevenZipFile.read() returns {name: BytesIO}.
    zf.reset()
    data = zf.read([name])
    bio = data.get(name) if data else None
    if bio is not None:
        bio.seek(0)
        return bio.read()
    return None


def _first_image_from_archive(filepath: str, arc_ext: str) -> Optional[bytes]:
    """Return the raw bytes of the first image inside a comic-book archive.

    The cover is simply page 1, so this delegates to the comic pager rather than
    keeping a second, subtly different ordering. That shared ordering is what
    skips macOS ``__MACOSX`` resource forks and dotfiles — packaging noise that
    sorts before the real first page and used to be picked as the cover, failing
    the thumbnail for archives created on a Mac.

    Returns None if the archive can't be opened or holds no image.  Never
    raises — callers treat a None as "no cover available".
    """
    from . import comics

    page = comics.read_page(filepath, arc_ext, 1)
    return page[0] if page is not None else None


def _vtt_embedded_image(filepath: str) -> Optional[bytes]:
    """Raw bytes of the battlemap image embedded in a Universal VTT file.

    Thin wrapper over the maps router's parser so the envelope is read one way
    only. Returns None rather than raising — a malformed file just means no
    thumbnail, exactly like an archive with no readable cover.
    """
    from ..services.media.maps import vtt_image_bytes

    try:
        return vtt_image_bytes(filepath)
    except (ValueError, OSError) as e:
        logger.warning(f"Could not read Universal VTT image from {filepath}: {e}")
        return None


def _video_frame(filepath: str) -> Optional[bytes]:
    """Raw PNG bytes of one frame from an animated battlemap, or None.

    Thin wrapper over the video_frames module so the thumbnail worker treats a
    missing decoder or an unreadable clip exactly like an archive with no cover.
    """
    from .video_frames import video_first_frame

    return video_first_frame(filepath)


# The most pixels an image is decoded whole at: four bytes each, and twice that
# while it is converted. An RGB or greyscale JPEG decodes at a reduced size instead,
# and has Pillow's ceiling.
# A higher ``MAX_IMAGE_PIXELS`` raises it, as it says those images are wanted.
MAX_DECODE_PIXELS = max(100_000_000, config.MAX_IMAGE_PIXELS)


def check_decode_size(img: Image.Image) -> None:
    """Refuse an image too large to decode whole, before any of it is."""
    pixels = img.width * img.height
    if pixels > MAX_DECODE_PIXELS:
        raise Image.DecompressionBombError(
            f"Image has {pixels} pixels, more than the {MAX_DECODE_PIXELS} decoded at once."
        )


def thumbnail_bytes(source: Any, size: tuple, *, as_shown: bool = False) -> bytes:
    """The image at ``source`` (a path or a file object), shrunk into a WebP thumbnail.

    An RGB or greyscale image is shrunk as it is decoded: ``thumbnail`` lets a
    JPEG decoder scale by 2, 4 or 8 on the way in, so an 8,000-pixel battlemap
    never exists in memory at full size. Converting it to RGB first, as this
    used to, forced that full decode - 192 MB for the bitmap alone. Other modes
    are still converted first: shrinking a palette image resamples it nearest-
    neighbour, and an alpha one premultiplied, so neither would look the same.

    Decompression-bomb checks still happen at open, before any of this, and
    anything but an RGB or greyscale JPEG is held to ``MAX_DECODE_PIXELS`` as well.

    ``as_shown`` keeps what a browser shows of the original: a photo turned the
    way its EXIF orientation says, and transparency rather than black.
    """
    with Image.open(source) as img:
        if img.format not in ("JPEG", "MPO") or img.mode not in ("RGB", "L"):
            check_decode_size(img)
        mode = "RGBA" if as_shown and img.has_transparency_data else "RGB"
        shrunk: Image.Image = img if img.mode in ("RGB", "L") else img.convert(mode)
        shrunk.thumbnail(size, Image.Resampling.LANCZOS)
        if as_shown:
            shrunk = ImageOps.exif_transpose(shrunk)
        if shrunk.mode != mode:
            shrunk = shrunk.convert(mode)
        out = io.BytesIO()
        shrunk.save(out, "WEBP", quality=80)
        return out.getvalue()


def _write_thumbnail(source: Any, output_path: str, size: tuple) -> None:
    """Write ``thumbnail_bytes`` to ``output_path``."""
    data = thumbnail_bytes(source, size)
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    with open(output_path, "wb") as f:
        f.write(data)


def _generate_thumbnail_task(
    filepath: str, output_path: str, size: tuple, result: list, exc: list
) -> None:
    """Worker executed in a daemon thread by generate_thumbnail."""
    try:
        ext = Path(filepath).suffix.lower()
        arc_ext = archive_ext(filepath)
        source: Any
        if arc_ext in _COMIC_ARCHIVE_EXTS:
            source = _first_image_from_archive(filepath, arc_ext)
        elif ext in VTT_DATA_EXTS:
            # A Universal VTT file carries its battlemap as base64 inside the
            # JSON envelope, so a real cover can be produced without decoding
            # anything.
            source = _vtt_embedded_image(filepath)
        elif ext in MAP_VIDEO_EXTS:
            # Animated battlemaps decode to a single frame via the bundled
            # decode-only ffmpeg; from there they are an ordinary still image.
            source = _video_frame(filepath)
        elif ext in MODEL_THUMBNAIL_EXTS:
            # A 3D mesh has no decoder to borrow, but STL is a bare triangle
            # list, so it is rasterised in-process to a plain RGB buffer — no
            # GPU, no new dependency. See indexer/stl_render.py.
            from .stl_render import render_stl

            raw = render_stl(filepath, size[0], size[0])
            if raw is None:
                result[0] = False
                return
            img = Image.frombytes("RGB", (size[0], size[0]), raw)
            img.thumbnail(size, Image.Resampling.LANCZOS)
            os.makedirs(os.path.dirname(output_path), exist_ok=True)
            img.save(output_path, "WEBP", quality=80)
            result[0] = True
            return
        elif ext in IMAGE_EXTS:
            source = filepath
        else:
            result[0] = False
            return
        if source is None:
            result[0] = False
            return
        _write_thumbnail(source if isinstance(source, str) else io.BytesIO(source), output_path, size)
        result[0] = True
    except Exception as e:
        exc[0] = e


def generate_thumbnail(
    filepath: str,
    output_path: str,
    size: tuple = (300, 400),
    should_stop: Optional[Callable[[], bool]] = None,
    timeout: Optional[float] = None,
) -> bool:
    """Generate a thumbnail from a document's first page, an image, or a comic cover.

    A PDF, EPUB or DjVu page is rendered in the scan's helper process (see
    ``isolation``): PyMuPDF holds the GIL while it works, which froze the whole
    server on a heavy document. Everything else runs in a daemon thread here,
    with a timeout so a corrupt or pathologically large file cannot hang the scan
    indefinitely, and during a library scan is skipped for a file that stopped
    earlier scans (see ``quarantine``). If `should_stop` is provided the wait is
    also interrupted when it returns True.

    ``timeout`` overrides the default budget. The deferred thumbnail queue passes
    a longer one: a heavy mesh is rasterised in Python and legitimately needs
    more than the scan-time budget, but only once the fast phases are done.
    """
    budget = _THUMBNAIL_TIMEOUT if timeout is None else timeout
    if Path(filepath).suffix.lower() in FITZ_EXTS:
        return _document_thumbnail(filepath, output_path, size, budget, should_stop)
    if quarantine.skip_thumbnail(filepath):
        return False
    with quarantine.making_thumbnail(filepath):
        return _thumbnail_in_thread(filepath, output_path, size, budget, should_stop)


def _document_thumbnail(
    filepath: str,
    output_path: str,
    size: tuple,
    budget: float,
    should_stop: Optional[Callable[[], bool]],
) -> bool:
    """First-page thumbnail of a PDF, EPUB or DjVu file, rendered in the scan helper."""
    from . import isolation

    try:
        return isolation.render_thumbnail(filepath, output_path, size, budget, should_stop)
    except TimeoutError:
        if should_stop and should_stop():
            logger.warning(f"Thumbnail generation aborted by stop request for {filepath}")
        else:
            logger.error(f"Thumbnail generation timed out after {budget}s for {filepath}")
    except isolation.HelperCrashError as e:
        logger.error(f"Thumbnail generation crashed for {filepath}: {e}")
    except Exception as e:
        logger.error(f"Thumbnail generation failed for {filepath}: {e}")
    return False


def _thumbnail_in_thread(
    filepath: str,
    output_path: str,
    size: tuple,
    budget: float,
    should_stop: Optional[Callable[[], bool]],
) -> bool:
    """Any other thumbnail, made on a daemon thread under ``budget`` seconds."""
    result = [None]
    exc = [None]
    t = threading.Thread(
        target=_generate_thumbnail_task,
        args=(filepath, output_path, size, result, exc),
        daemon=True,
    )
    t.start()
    poll_interval = 0.5
    elapsed = 0.0
    while t.is_alive() and elapsed < budget:
        t.join(poll_interval)
        elapsed += poll_interval
        if should_stop and should_stop():
            logger.warning(f"Thumbnail generation aborted by stop request for {filepath}")
            return False
    if t.is_alive():
        logger.error(f"Thumbnail generation timed out after {budget}s for {filepath}")
        return False
    if exc[0] is not None:
        if isinstance(exc[0], Image.DecompressionBombError):
            # Not a corrupt file: a legitimate image larger than Pillow's guard
            # allows. Say so, and name the setting — a limit nobody knows to
            # raise is indistinguishable from a thumbnail that simply failed.
            current = config.MAX_IMAGE_PIXELS or "Pillow's default"
            logger.error(
                f"Thumbnail skipped for {filepath}: {exc[0]} "
                f"This is the decompression-bomb guard, not a damaged file. "
                f"Raise MAX_IMAGE_PIXELS (currently {current}) to index images this large."
            )
            return False
        logger.error(f"Thumbnail generation failed for {filepath}: {exc[0]}")
        return False
    return bool(result[0])
