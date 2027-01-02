"""How much a tar or 7z comic may cost to open.

Both can hold far more than their size suggests. A compressed tar has no index,
so listing it means decompressing it from the start, and a page of a solid 7z
means decompressing what comes before it. Page images hardly compress at all, so
an archive that unpacks to hundreds of times its size is not a comic, and is
refused rather than worked through on every page a reader turns.
"""
import bz2
import gzip
import io
import lzma
import os
import tarfile
import time
from contextlib import contextmanager
from typing import IO, Any, Iterator

#: What an archive may unpack to: a flat allowance for small ones, and then this
#: many times its own size.
_ALLOWANCE = 64 * 1024 * 1024
_MAX_RATIO = 200
#: However well it compressed, nothing beyond this - or twice its own size, for
#: an archive that is simply that large.
_MAX_UNPACKED = 4 * 1024 * 1024 * 1024
#: Seconds of processor time one listing or one page may take.
_MAX_SECONDS = 20.0

_CHUNK = 1024 * 1024


class ArchiveTooCostly(ValueError):
    """Reading the archive would take far more than a comic of its size does."""


def unpacked_budget(filepath: str) -> int:
    """The most bytes the archive at ``filepath`` may unpack to."""
    size = os.path.getsize(filepath)
    return min(_ALLOWANCE + _MAX_RATIO * size, max(_MAX_UNPACKED, 2 * size))


class _Budgeted(io.RawIOBase):
    """A decompressed stream that stops past a position or a time.

    Seeking forward in a compressed file decompresses what is skipped, out of
    reach of any check, so it is read here in pieces instead.
    """

    def __init__(self, raw: IO[bytes], budget: int) -> None:
        self._raw = raw
        self._budget = budget
        # Of this thread's own work: a slow disk is no fault of the archive's.
        self._deadline = time.thread_time() + _MAX_SECONDS

    def _check(self, position: int) -> None:
        if position > self._budget:
            raise ArchiveTooCostly(f"unpacks to more than {self._budget} bytes")
        if time.thread_time() > self._deadline:
            raise ArchiveTooCostly(f"took more than {_MAX_SECONDS:g} seconds to unpack")

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self._raw.tell()

    def read(self, size: int = -1) -> bytes:
        parts: list[bytes] = []
        while size:
            self._check(self._raw.tell())
            part = self._raw.read(_CHUNK if size < 0 else min(size, _CHUNK))
            if not part:
                break
            parts.append(part)
            size -= len(part) if size > 0 else 0
        return b"".join(parts)

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        if whence == io.SEEK_CUR:
            offset += self._raw.tell()
        elif whence != io.SEEK_SET:
            raise io.UnsupportedOperation("can't seek from the end")
        self._check(offset)
        if offset < self._raw.tell():
            self._raw.seek(0)
        while (left := offset - self._raw.tell()) > 0:
            self._check(self._raw.tell())
            if not self._raw.read(min(left, _CHUNK)):
                break
        return self._raw.tell()

    def close(self) -> None:
        self._raw.close()
        super().close()


def _decompressed(filepath: str) -> "IO[bytes] | None":
    """The tar inside a compressed one, or None for a plain tar."""
    with open(filepath, "rb") as handle:
        magic = handle.read(262)
    if magic[257:] == b"ustar":
        # A plain one starts with its first file's name, which can read as any
        # of the marks below.
        return None
    if magic.startswith(b"\x1f\x8b"):
        return gzip.open(filepath, "rb")  # type: ignore[return-value]
    if magic.startswith(b"BZh"):
        return bz2.open(filepath, "rb")
    if magic.startswith((b"\xfd7zXZ\x00", b"\x5d\x00\x00")):
        return lzma.open(filepath, "rb")
    return None


@contextmanager
def open_tar(filepath: str) -> Iterator[tarfile.TarFile]:
    """Open a tar, compressed or not. Reading it raises :class:`ArchiveTooCostly`
    once a compressed one has gone past its budget."""
    raw = _decompressed(filepath)
    if raw is None:
        # Its members are found by seeking, so its size on disk is what it costs.
        with tarfile.open(filepath, "r:") as tf:
            yield tf
        return
    with _Budgeted(raw, unpacked_budget(filepath)) as stream:
        with tarfile.open(fileobj=stream, mode="r:") as tf:  # type: ignore[call-overload]
            yield tf


def check_7z(archive: Any, filepath: str) -> None:
    """Refuse an open py7zr archive that unpacks past its budget.

    Its index, which py7zr holds to a size of its own, says how large each
    member is; decompressing stops there whatever the data goes on to hold.
    """
    total = sum(entry.uncompressed or 0 for entry in archive.files)
    budget = unpacked_budget(filepath)
    if total > budget:
        raise ArchiveTooCostly(f"unpacks to {total} bytes, more than {budget}")
