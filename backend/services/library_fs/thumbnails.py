"""Cached thumbnails, keyed by the path of the file they show.

A thumbnail's filename embeds a hash of its record's file path, so a move or
rename has to carry the file to its new name (or the cover is lost until a
rescan) and a delete has to find every one of them (or they are stranded). A
move that is then undone carries them back again.
"""
import hashlib
import os
from pathlib import Path
from typing import Any, Optional, Sequence

from ...config import THUMB_DIR, logger
from ...indexer.categories import slugify
from .constants import COLLECTIONS


def _thumb_key(record: Any) -> str:
    """The name half of a record's thumbnail filename, as its indexer wrote it.

    The two thumbnailed collections key their files differently, and only the
    owning collection knows which: a book's thumbnail is named from its
    ``title``, while a map's is named from its filename stem with separators
    softened to spaces (see ``serve_map_thumbnail``). ``GenericMap`` has no
    ``title`` column at all, so reading one uniformly used to raise
    ``AttributeError`` and turn any delete or move touching a map into a 500.
    """
    from ...indexer._context import _title_from_filename

    # Presence of the *column*, not a truthy value: an untitled book is still
    # keyed by its (empty) title on disk, so falling back on the filename for it
    # would look for a thumbnail the indexer never wrote.
    if hasattr(type(record), "title"):
        return str(record.title or "")
    return _title_from_filename(record.filename or "")


def _thumb_file(section: str, title: str, filepath: str) -> Path:
    """The on-disk thumbnail for a record, keyed exactly as the scanner keys it."""
    return Path(THUMB_DIR) / section / (
        f"{slugify(title)}_{hashlib.md5(filepath.encode()).hexdigest()[:8]}.webp"
    )


def _slug_of(thumb: Path) -> str:
    """The name half of an existing thumbnail filename, ready to re-compose.

    ``{slug}_{hash}.webp`` splits at the *last* underscore, since a slug may
    contain none but the hash never does. ``slugify`` is idempotent, so feeding
    the result back through :func:`_thumb_file` reproduces the same name against
    a different path — which is what lets a re-home carry an index-time slug
    across a move untouched.
    """
    return thumb.stem.rsplit("_", 1)[0]


def _thumb_glob(section: str, filepath: str) -> list[Path]:
    """Every cached thumbnail written for ``filepath``, whatever title named it.

    Only the path hash actually identifies a record's file; the slug half is a
    snapshot of the title *at index time*. Editing a book's title does not
    rename the cached file (nothing needs it to — the cover route already falls
    back to this same glob), so from then on the title-derived name points at a
    file that never existed. Callers that must find the real file — a move that
    would otherwise drop the cover, a delete that would otherwise strand it —
    resolve through here.

    Returns matches sorted, so a stale thumbnail left beside a current one gives
    the same answer on every call instead of depending on directory order.
    """
    fhash = hashlib.md5(filepath.encode()).hexdigest()[:8]
    return sorted((Path(THUMB_DIR) / section).glob(f"*_{fhash}.webp"))


def _thumb_files_for(
    record: Any, section: str, filepath: str, *, every: bool = False
) -> list[Path]:
    """The thumbnails belonging to ``record`` at ``filepath``, best first.

    The exact composed name when it is on disk, otherwise whatever the path hash
    turns up. Both halves of a thumbnail's name can go stale, so both need the
    fallback: a book's is keyed by ``title``, which an edit changes (issue
    #421), and every other collection's is keyed by the filename stem, which a
    *rename* changes. The row carries its new name before this runs, so the
    composed name then points at a file that was never written while the real
    one sits beside it under the old stem — and the cover is dropped for an
    image that is right there.

    The glob costs a directory listing, taken only when the composed name misses,
    which is the case that would otherwise re-render.

    ``every`` returns all hash matches instead of stopping at the first hit, for
    the one caller that must not leave a straggler: a delete, where a stale
    thumbnail beside the current one becomes unreachable the moment the row is
    gone. A move wants the single best file — re-homing two names onto one
    destination would just delete one of them by overwrite.

    Always returns at least one path, so a caller can report the name it looked
    for when nothing is on disk.
    """
    exact = _thumb_file(section, _thumb_key(record), filepath)
    if every:
        found = _thumb_glob(section, filepath)
        # The composed name may be absent from the glob only when it is absent
        # from disk, in which case there is nothing to unlink but the caller
        # still wants a name for its warning.
        return found or [exact]
    if exact.is_file():
        return [exact]
    return _thumb_glob(section, filepath) or [exact]


def _rehome_thumbnail(
    record: Any,
    section: str,
    old_path: str,
    new_path: str,
    moved: Optional[list[tuple[Path, Path]]] = None,
) -> bool:
    """Move a record's cached thumbnail to its new path-derived name.

    Thumbnail filenames embed ``md5(filepath)``, so a move makes the existing file
    unreachable. Renaming it is much cheaper than dropping it and forcing a
    re-render of every moved item — a bulk reorganisation would otherwise
    re-render the whole library. Returns True when the record still has a
    thumbnail afterwards.

    The source is resolved by path hash rather than composed from the current
    title (issue #421). A book whose title was edited after indexing still has
    its cover on disk under the *old* slug, so composing the name would name a
    file that never existed and drop a cover that was there all along — the
    exact re-render this function exists to avoid, hitting hardest on a library
    reorganised after a metadata pass.

    The destination keeps the name the source actually had, so the file stays
    reachable by the cover route's identical fallback. ``moved``, when given,
    receives the ``(source, destination)`` of a file actually renamed, so an
    undo can put that exact file back.
    """
    if not getattr(record, "has_thumbnail", False):
        return False
    src = _thumb_files_for(record, section, old_path)[0]
    # Renamed to match its source, not to the current title: re-homing moves a
    # file, it does not re-key one. A book still carrying an index-time slug
    # keeps it here and is found by the same glob next time.
    dst = _thumb_file(section, _slug_of(src), new_path)
    if src == dst:
        return True
    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        os.replace(src, dst)
    except OSError as e:
        # Not fatal: the next scan regenerates it. Clearing the flag is what makes
        # that happen, so a failure here degrades to a re-render rather than a
        # permanently broken image.
        logger.warning("Could not move thumbnail %s -> %s: %s", src, dst, e)
        return False
    if moved is not None:
        moved.append((src, dst))
    return True


def _section_for_model(model: Any) -> str:
    for section, m in COLLECTIONS.items():
        if m is model:
            return section
    return ""


def _put_thumbnails_back(rehomed: Sequence[tuple[Path, Path]]) -> None:
    """Undo :func:`_rehome_thumbnail` for records whose move is being undone.

    ``rehomed`` holds each re-homed thumbnail's ``(where it was, where it
    went)``. The rows roll back to their old paths, still flagged as having a
    thumbnail, so each file goes back to exactly where it was, or the cover
    would be missing until a rescan. Never raises: this runs while a failure is
    already being reported.
    """
    for was, went in reversed(rehomed):
        try:
            os.replace(went, was)
        except OSError as e:
            logger.warning("Could not move thumbnail %s back to %s: %s", went, was, e)
