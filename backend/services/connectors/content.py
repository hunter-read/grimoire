"""What is sent: an item's fields and files, and whether the service takes them.

Each area of Grimoire (maps, tokens, audio, wiki pages, characters) builds a
``SendItem`` for something the user may read, after its own access checks.
Files are built only when a step uses them, so sending a map's picture never
pays for its Universal VTT export.
"""
import io
import os
from dataclasses import dataclass, field
from typing import IO, Any, Callable, Optional

from PIL import Image

from ...addons.connector_manifest import AcceptSpec
from .errors import ConnectorError

_MB = 1024 * 1024

#: Audio formats by file extension. Audio is never converted, only checked.
AUDIO_FORMATS = {
    ".mp3": "mp3",
    ".ogg": "ogg",
    ".oga": "ogg",
    ".wav": "wav",
    ".flac": "flac",
    ".m4a": "m4a",
    ".m4b": "m4a",
    ".aac": "m4a",
    ".opus": "opus",
    ".webm": "webm",
}

_IMAGE_MIME = {"png": "image/png", "jpeg": "image/jpeg", "webp": "image/webp", "gif": "image/gif"}
_PIL_SAVE = {"png": "PNG", "jpeg": "JPEG", "webp": "WEBP"}

#: How far an image is scaled down, at most, to fit a size limit.
_MIN_SCALE_SIDE = 256


@dataclass
class FilePart:
    """One file to upload: on disk (``path``) or in memory (``data``)."""

    filename: str
    mime: str
    format: str
    path: Optional[str] = None
    data: Optional[bytes] = None

    def size(self) -> int:
        if self.data is not None:
            return len(self.data)
        return os.path.getsize(self.path) if self.path else 0

    def open(self) -> IO[bytes]:
        if self.data is not None:
            return io.BytesIO(self.data)
        assert self.path is not None
        return open(self.path, "rb")

    def read(self) -> bytes:
        with self.open() as fh:
            return fh.read()


FileBuilder = Callable[[], Optional[FilePart]]


@dataclass
class SendItem:
    """Something to send. ``files`` are builders, called only when used."""

    kind: str
    item_id: str
    fields: dict[str, Any]
    files: dict[str, FileBuilder] = field(default_factory=dict)


def image_format(data: bytes) -> Optional[str]:
    """An image's format as the connector schema names it, or None."""
    try:
        with Image.open(io.BytesIO(data)) as img:
            fmt = (img.format or "").lower()
    except Exception:  # noqa: BLE001 - Pillow raises many types for a bad file
        return None
    return {"jpg": "jpeg", "mpo": "jpeg"}.get(fmt, fmt) or None


def image_part(path: str, filename: str) -> Optional[FilePart]:
    """An image on disk as a file part, or None if it cannot be read."""
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError:
        return None
    fmt = image_format(data)
    if fmt is None:
        return None
    return FilePart(filename=filename, mime=_IMAGE_MIME.get(fmt, "application/octet-stream"),
                    format=fmt, data=data)


def audio_part(path: str, filename: str, mime: str) -> FilePart:
    ext = os.path.splitext(filename)[1].lower()
    return FilePart(filename=filename, mime=mime, format=AUDIO_FORMATS.get(ext, ext.lstrip(".")),
                    path=path)


def _stem(filename: str) -> str:
    return os.path.splitext(filename)[0] or "file"


def _encode(img: Image.Image, fmt: str) -> bytes:
    out = io.BytesIO()
    if fmt == "jpeg" and img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    options: dict[str, Any] = {"quality": 85} if fmt in ("webp", "jpeg") else {"optimize": True}
    img.save(out, _PIL_SAVE[fmt], **options)
    return out.getvalue()


def _convert(part: FilePart, fmt: str, max_bytes: Optional[int]) -> FilePart:
    """``part`` re-encoded as ``fmt``, scaled down until it fits ``max_bytes``."""
    try:
        with Image.open(io.BytesIO(part.read())) as source:
            source.load()
            img = source.copy()
    except Exception:  # noqa: BLE001
        raise ConnectorError(f"{part.filename} is not a picture Grimoire can convert") from None
    if img.mode not in ("RGB", "RGBA", "L", "LA"):
        img = img.convert("RGBA")
    data = _encode(img, fmt)
    while max_bytes is not None and len(data) > max_bytes:
        width, height = img.size
        if max(width, height) <= _MIN_SCALE_SIDE:
            break
        img = img.resize((max(1, int(width * 0.8)), max(1, int(height * 0.8))), Image.Resampling.LANCZOS)
        data = _encode(img, fmt)
    return FilePart(
        filename=f"{_stem(part.filename)}.{'jpg' if fmt == 'jpeg' else fmt}",
        mime=_IMAGE_MIME[fmt],
        format=fmt,
        data=data,
    )


def _describe_formats(formats: list[str]) -> str:
    names = [f.upper() if len(f) <= 4 else f for f in formats]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " or " + names[-1]


def fit(part: FilePart, accept: Optional[AcceptSpec], service: str) -> FilePart:
    """``part`` as the service will take it: converted if allowed, else refused."""
    if accept is None:
        return part
    max_bytes = int(accept.max_mb * _MB) if accept.max_mb else None
    fits_format = part.format in accept.formats
    fits_size = max_bytes is None or part.size() <= max_bytes
    if fits_format and fits_size:
        return part
    if accept.convert is not None and part.mime.startswith("image/"):
        converted = _convert(part, accept.convert, max_bytes)
        if max_bytes is None or converted.size() <= max_bytes:
            return converted
        fits_format = True
    if not fits_format:
        raise ConnectorError(
            f"{service} takes {_describe_formats(list(accept.formats))} files, "
            f"and {part.filename} is {part.format.upper() or 'another format'}"
        )
    raise ConnectorError(
        f"{part.filename} is {part.size() / _MB:.1f} MB, over the {accept.max_mb:g} MB "
        f"{service} takes"
    )
