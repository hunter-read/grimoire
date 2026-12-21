"""Symbolic links in the library (issue #978).

A library may be assembled from links: ``books/Pathfinder`` pointing at a folder
the admin already keeps elsewhere, or a category folder linked in from another
disk. Grimoire follows those links everywhere it *reads* - the scan, the file
manager, downloads, the watcher - and never writes through one. Moving,
renaming, deleting or uploading into a linked folder is refused (see
``services.library_fs.paths.assert_not_linked``), so the folders a link points
at keep the organization their owner chose for them.

Following links needs one guard the plain ``os.walk`` does not have: a link that
leads back to a folder the walk is already inside (``books/X/loop -> ..``, or
two folders linking to each other) would otherwise be walked forever. :func:`walk`
remembers the real folders on the way down and skips a link that leads back to
one of them or above. A link to a folder elsewhere in the library is *not* a
loop and is followed, so its books appear under both paths, as they would
through a hard-linked file.

Only someone with access to the library's filesystem can make a link: Grimoire
never creates one (uploads write regular files, and no archive is ever
extracted into the library). That is what makes following them safe - every
link is a choice the library's owner made.
"""
import logging
import os
from collections.abc import Callable, Iterator
from typing import Optional, Union

logger = logging.getLogger("grimoire.indexer")

StrPath = Union[str, "os.PathLike[str]"]
_Walked = tuple[str, list[str], list[str]]


def _at_or_below(path: str, folder: str) -> bool:
    """Whether ``path`` is ``folder`` or inside it. Both spelled alike."""
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


def _loops(target: str, chain: tuple[str, ...]) -> bool:
    """Whether walking ``target`` would lead back into a folder on ``chain``.

    ``chain`` is the real path of every folder from the walk's start down to the
    current one. A target that is one of them, or any folder above one, contains
    the current folder - and so the link that leads to it, again.
    """
    return any(_at_or_below(real, target) for real in chain)


def walk(top: StrPath) -> Iterator[_Walked]:
    """``os.walk(top)`` that follows links to folders, without going round a loop.

    Top-down, like ``os.walk``, and the caller may prune or reorder ``dirs`` in
    place the same way. A broken link, like any entry that is not a folder, is
    listed with the files, as ``os.walk`` lists it; a folder that cannot be read
    is skipped, as ``os.walk`` skips it.

    Listed with ``os.scandir``, as ``os.walk`` is, so an ordinary folder costs no
    more than it does there. Only a link costs a ``realpath``.
    """
    yield from _walk(top, None)


def _walk(top: StrPath, on_link: Optional[Callable[[str, str], bool]]) -> Iterator[_Walked]:
    start = os.fspath(top)
    real = os.path.realpath(start)
    yield from _walk_folder(start, real, (real,), on_link)


def _walk_folder(
    folder: str,
    real: str,
    chain: tuple[str, ...],
    on_link: Optional[Callable[[str, str], bool]],
) -> Iterator[_Walked]:
    try:
        with os.scandir(folder) as it:
            entries = list(it)
    except OSError:
        return
    dirs: list[str] = []
    files: list[str] = []
    reals: dict[str, str] = {}
    for entry in entries:
        try:
            is_dir = entry.is_dir()
        except OSError:
            is_dir = False
        if not is_dir:
            files.append(entry.name)
            continue
        if entry.is_symlink():
            target = os.path.realpath(entry.path)
            if _loops(target, chain):
                logger.warning(
                    "Skipping linked folder %s: it leads back to a folder above it.", entry.path
                )
                continue
            if on_link is not None and not on_link(entry.path, target):
                continue
            reals[entry.name] = target
        else:
            # Not a link, so its real path is its parent's plus its name: no
            # syscall needed to know it.
            reals[entry.name] = os.path.join(real, entry.name)
        dirs.append(entry.name)

    yield folder, dirs, files

    for name in dirs:
        child_real = reals.get(name)
        if child_real is None:  # added by the caller; os.walk would list it
            continue
        yield from _walk_folder(
            os.path.join(folder, name), child_real, chain + (child_real,), on_link
        )


def linked_dirs(top: StrPath) -> list[tuple[str, str]]:
    """Every link to a folder under ``top``: ``(the link's own path, its real target)``.

    For the filesystem watcher, whose native observers do not descend into a
    linked folder: each one found here is watched on its own. A link inside a
    linked folder is listed too. A second link to a folder already listed is
    left out, and not walked again - it would be the same watch - which also
    keeps a web of links to the same few folders from being walked once per path
    through it. Hidden folders are skipped, as the scanner skips them.
    """
    found: list[tuple[str, str]] = []
    seen: set[str] = set()

    def keep(path: str, target: str) -> bool:
        if target in seen:
            return False
        seen.add(target)
        found.append((path, target))
        return True

    for _root, dirs, _files in _walk(top, keep):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
    return found


def first_link(path: StrPath, root: StrPath) -> Optional[str]:
    """The first link on the way from ``root`` down to ``path``, ``path`` included.

    None when there is none, or when ``path`` is not in the library at all. The
    root itself may be a link - a NAS mount, macOS ``/var`` - and is not
    counted. One ``lstat`` per path segment below the root.

    A path spelled some other way than the root (a stored path written before
    the root was reached through an alias, say) is not trusted to be outside:
    the folder on its way down that *is* the root on disk is found by resolving,
    and the segments below it are checked as usual. A write guard built on this
    must not pass a path just because it was spelled differently.
    """
    root_s = os.path.normpath(os.path.abspath(os.fspath(root)))
    path_s = os.path.normpath(os.path.abspath(os.fspath(path)))
    base = root_s if _at_or_below(path_s, root_s) else _root_on_the_way(path_s, root_s)
    if base is None or base == path_s:
        return None
    current = base
    for part in os.path.relpath(path_s, base).split(os.sep):
        current = os.path.join(current, part)
        if os.path.islink(current):
            return current
    return None


def _root_on_the_way(path: str, root: str) -> Optional[str]:
    """The deepest folder on ``path``'s way down that is ``root`` on disk, if any."""
    try:
        real_root = os.path.realpath(root)
    except (OSError, ValueError):
        return None
    found = None
    current = path
    while True:
        if os.path.realpath(current) == real_root:
            found = current
        parent = os.path.dirname(current)
        if parent == current:
            return found
        current = parent


def link_inside(folder: StrPath) -> Optional[str]:
    """The first link anywhere under ``folder``, without following any.

    Moving or renaming a folder carries the links in it along - a relative one
    then points somewhere else, and a move to another disk copies the link,
    which is Grimoire making one - so a folder holding a link is left where it
    is. One ``scandir`` per folder below, as a walk of it costs.
    """
    return entry_inside(folder, lambda entry: entry.is_symlink())


def entry_inside(folder: StrPath, match: Callable[[os.DirEntry[str]], bool]) -> Optional[str]:
    """The path of the first entry anywhere under ``folder`` that ``match`` picks.

    Walks without following links, one ``scandir`` per folder.
    """
    stack = [os.fspath(folder)]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                entries = list(it)
        except OSError:
            continue
        for entry in entries:
            if match(entry):
                return entry.path
            try:
                if entry.is_dir(follow_symlinks=False):
                    stack.append(entry.path)
            except OSError:
                continue
    return None


def _ancestor_reals(path: str) -> tuple[str, ...]:
    """The real path of ``path`` and of every folder above it, as spelled."""
    reals = []
    current = os.path.normpath(os.path.abspath(path))
    while True:
        reals.append(os.path.realpath(current))
        parent = os.path.dirname(current)
        if parent == current:
            return tuple(reals)
        current = parent


def leads_back(link: StrPath, ancestor_reals: Optional[tuple[str, ...]] = None) -> bool:
    """Whether the link at ``link`` leads back into a folder on its own way down.

    Asked of the folders *as spelled*, so a loop through other links (``A/toB ->
    B``, ``B/toA -> A``) is caught at the first repeat, not the OS link limit.
    ``ancestor_reals`` - the parent's :func:`_ancestor_reals` - saves recomputing
    them for each link in one folder.
    """
    path = os.fspath(link)
    if not os.path.islink(path):
        return False
    reals = ancestor_reals or _ancestor_reals(os.path.dirname(path))
    return _loops(os.path.realpath(path), reals)


def loop_safe_scandir(path: Optional[str]) -> Iterator["os.DirEntry[str]"]:
    """``os.scandir(path)`` without the links that lead back above ``path``.

    The polling watcher lists folders with this. It follows links (it ``stat``s
    every entry), and a link back to an ancestor would otherwise send each poll
    down the same folders again and again until the path grew too long.

    The poll's path is spelled through the links it came by, so every folder on
    it is checked, not just this one: two folders linking to each other are
    caught at the first repeat. Only a folder holding a link pays for that.
    """
    with os.scandir(path) as it:
        entries = list(it)
    if not any(e.is_symlink() for e in entries):
        return iter(entries)
    reals = _ancestor_reals(path or os.curdir)
    return iter([e for e in entries if not _leads_above(e, reals)])


def _leads_above(entry: "os.DirEntry[str]", reals: tuple[str, ...]) -> bool:
    if not entry.is_symlink():
        return False
    try:
        if not entry.is_dir():
            return False
    except OSError:
        return False
    return _loops(os.path.realpath(entry.path), reals)


def contained(candidate: StrPath, root: StrPath) -> bool:
    """Whether ``candidate`` lies in the library at ``root``, links in it followed.

    ``candidate`` is absolute, or relative to ``root``. It is inside when its
    path *as spelled* stays under ``root`` - any link it then passes through
    lives in the library, so its target is the library owner's choice - and that
    spelling leads where the path itself does. The second test is what stops
    ``books/link/../..``: on paper that collapses to ``books``, on disk it climbs
    out of wherever the link points.

    A path that arrived already resolved (``/private/var/...`` for a library
    configured as ``/var/...``) is accepted when its resolved form is under the
    resolved root.
    """
    root_s = os.fspath(root)
    full = os.path.join(root_s, os.fspath(candidate))
    lexical = os.path.normpath(full)
    try:
        real = os.path.realpath(full)
        if os.path.realpath(lexical) != real:
            return False
        if _at_or_below(lexical, os.path.normpath(root_s)):
            return True
        return _at_or_below(real, os.path.realpath(root_s))
    except (OSError, ValueError):
        return False
