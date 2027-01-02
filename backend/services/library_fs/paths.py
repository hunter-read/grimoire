"""Path resolution, containment, and sidecar identification.

The foundation layer every other module in this package builds on. Two rules
live here and are not re-derived anywhere else: a caller-supplied path is only
ever turned into a real one by :func:`safe_join` (which resolves both sides
before the containment check), and the library root is deliberately *not*
symlink-resolved, so the paths produced here match the ``filepath`` values the
scanner stored.
"""
import errno
import os
import unicodedata
from pathlib import Path
from typing import Optional

from ... import library_links
from ...config import LIBRARY_PATH
from ...hidden_chars import NAME_JOINERS, strip_ignorable
from ...indexer.constants import (
    ARCHIVE_EXTS,
    AUDIO_EXTS,
    DOC_EXTS,
    IMAGE_EXTS,
    MAP_IMAGE_EXTS,
)
from ...metadata.formats import COVER_SUFFIX, SIDECAR_SUFFIXES
from ...models.game_types import ARMORY_FOLDER_NAMES, ARMORY_SECTION
from .constants import ASIDE_PREFIX, BOOK_SECTIONS, COLLECTIONS, LibraryFSError

# The longest name one folder entry may have, in bytes: ext4, btrfs, XFS, APFS
# and NTFS all stop at 255.
MAX_SEGMENT_BYTES = 255

_ROOT_HOLDS_NO_FILES = (
    "The library root cannot hold files directly - choose a collection "
    "folder such as books/ or maps/, or a folder inside one."
)


def library_root() -> Path:
    """The library root exactly as configured, *without* resolving symlinks.

    Deliberately unresolved. The scanner builds every stored ``filepath`` by
    joining onto ``LIBRARY_PATH`` verbatim, so a library reached through a
    symlink (``/var`` on macOS, a symlinked media mount on a NAS) is recorded in
    the DB under the symlinked form. Resolving here would make every path this
    module produces fail to match those rows — the move would succeed on disk and
    silently relink nothing.

    Traversal safety does not depend on this: ``safe_join`` resolves both sides
    when it performs the containment check.
    """
    return Path(LIBRARY_PATH)


def safe_join(relative: str, *, must_exist: bool = False, as_listed: bool = False) -> Path:
    """Resolve a caller-supplied library-relative path, or raise.

    This is the only way caller input becomes a filesystem path in this module.
    It rejects anything that escapes the library root: ``..`` segments and
    absolute paths. A link *in* the library is followed wherever it points (issue
    #978) - only someone with access to the library's filesystem can make one,
    and the folder it leads to is one they linked in on purpose. What a link may
    not do is help a ``..`` climb out: the path as spelled must lead where the
    resolved path does. Writing through a link is a separate question, answered
    by :func:`assert_not_linked`.

    A backslash is read as a separator, as somebody on Windows would type it.
    ``as_listed`` is for a path Grimoire itself read from the disk, where one can
    be part of a name.

    The value returned is the **unresolved** join, so it stays comparable with the
    ``filepath`` values the scanner stored. Only the safety check resolves.
    """
    root = library_root()
    cleaned = (relative or "").strip()
    if not as_listed or os.sep == "\\":
        cleaned = cleaned.replace("\\", "/")
    if not cleaned.strip("/"):
        # The library root itself. Worth naming, because the empty path is how
        # the browse API represents the root, so this is reached by asking to
        # write *there* rather than by sending a malformed path — and "Path is
        # empty" left the user staring at a valid file wondering what was wrong
        # with it.
        raise LibraryFSError(_ROOT_HOLDS_NO_FILES, code="invalid")
    if "\x00" in cleaned:
        raise LibraryFSError("Path contains an invalid character", code="invalid")
    # An absolute path is never a valid library-relative path. Silently
    # reinterpreting it as relative would turn "/etc/passwd" into a real library
    # path and hide the caller's mistake.
    if cleaned.startswith("/"):
        raise LibraryFSError("Path must be relative to the library root", code="forbidden")
    # No filesystem holds a longer name, and asking one about it fails with
    # ENAMETOOLONG rather than answering "no such file". ``fsencode`` measures
    # it as it would reach the disk, a non-UTF-8 name's original bytes included.
    try:
        sizes = [len(os.fsencode(segment)) for segment in cleaned.split("/")]
    except UnicodeError as e:
        # A lone surrogate: text no filesystem name can be written as.
        raise LibraryFSError("Path contains an invalid character", code="invalid") from e
    if any(size > MAX_SEGMENT_BYTES for size in sizes):
        raise LibraryFSError(
            f"A file or folder name can be at most {MAX_SEGMENT_BYTES} bytes long", code="invalid"
        )

    candidate = root / cleaned
    # Interior "." / ".." are normalised away so the result is a clean path that
    # still matches stored filepaths. A ".." after a symlinked folder collapses
    # differently on paper than on disk, so the lexical form is only accepted
    # when it sits under the configured root and names the resolved location.
    lexical = Path(os.path.normpath(str(candidate)))
    try:
        resolved = candidate.resolve()
        lexical_resolved = lexical.resolve()
        # Asked here, whether or not the caller needs it, so a path the
        # filesystem cannot even look up (too long as a whole, say) is invalid
        # input now rather than an OSError from whatever touches it next.
        exists = candidate.exists()
    except RuntimeError as e:
        # A link that leads back to itself, before Python 3.13 (later ones
        # resolve it as they find it, and ``exists`` says no). Nothing is there,
        # as for any broken link.
        raise LibraryFSError(f"Path does not exist: {cleaned}", code="not_found") from e
    except (OSError, UnicodeError) as e:
        if isinstance(e, OSError) and e.errno == errno.ENAMETOOLONG:
            raise LibraryFSError(
                "That path is too long for the filesystem - use shorter folder names",
                code="invalid",
            ) from e
        raise LibraryFSError(f"Path is not valid: {cleaned}", code="invalid") from e
    if not lexical.is_relative_to(os.path.normpath(str(root))) or lexical_resolved != resolved:
        raise LibraryFSError("Path escapes the library root", code="forbidden")
    if must_exist and not exists:
        raise LibraryFSError(f"Path does not exist: {cleaned}", code="not_found")
    return lexical


def safe_destination(relative: str) -> Path:
    """``safe_join`` for an existing folder something is about to be put in.

    The root by another spelling (``.``, ``books/..``) is refused as the empty path
    is. Other callers have their own words for the root, so this is not theirs.
    """
    dest = safe_join(relative, must_exist=True)
    if str(dest) == os.path.normpath(str(library_root())):
        raise LibraryFSError(_ROOT_HOLDS_NO_FILES, code="invalid")
    return dest


#: What ends or garbles a line wherever a name is written: C0 controls, DEL and
#: the three Unicode line ends.
_LINE_BREAKERS = frozenset(map(chr, [*range(0x20), 0x7F, 0x85, 0x2028, 0x2029]))


def assert_name_usable(name: str, *, typed: bool = True, had: str = "") -> None:
    """Refuse a name the library should not hold, for one file or folder.

    A control character, such as a line break, splits the name in every listing
    and log, and a name a delete gives what it is still removing (``set_aside``)
    would be taken for one. A ``typed`` name - chosen here, rather than brought
    along by an upload - may not gain invisible characters either: it would read
    the same as another. The joiners some scripts and emoji need are allowed, and
    so is what the name it replaces, ``had``, holds already: nobody can see what
    they would have to take out.
    """
    if not _LINE_BREAKERS.isdisjoint(name):
        raise LibraryFSError(
            "A name cannot contain control characters or line breaks", code="invalid"
        )
    if name.startswith(ASIDE_PREFIX):
        raise LibraryFSError(
            f"Names starting with '{ASIDE_PREFIX}' are kept for files being deleted",
            code="invalid",
        )
    if typed and (
        strip_ignorable(name, keep=NAME_JOINERS | frozenset(had)) != name
        or any(unicodedata.category(ch) == "Cc" and ch not in had for ch in name)
    ):
        raise LibraryFSError("A name cannot contain invisible characters", code="invalid")


def os_reason(exc: OSError) -> str:
    """What went wrong, without the absolute paths ``str(exc)`` carries."""
    return exc.strerror or type(exc).__name__


def to_relative(path: Path) -> str:
    """Express an absolute library path as a forward-slashed relative path.

    Falls back to the resolved forms when the direct comparison fails, so a path
    that arrived symlink-resolved (or a root that is itself a symlink) still
    relativises instead of raising.
    """
    root = library_root()
    try:
        return str(path.relative_to(root)).replace("\\", "/")
    except ValueError:
        return str(path.resolve().relative_to(root.resolve())).replace("\\", "/")


def collection_of(path: Path) -> Optional[str]:
    """The collection (``books``/``armory``/``maps``/…) a library path belongs to, if any.

    Matched case-insensitively on the first path segment, mirroring
    ``resolve_collection_dir`` — a library root may hold ``Books`` rather than
    ``books`` on a case-sensitive filesystem. The armory's British spelling,
    ``Armoury``, is the same collection and reported as ``armory``.
    """
    try:
        rel = to_relative(path)
    except ValueError:
        return None
    head = rel.split("/")[0].lower()
    if head in ARMORY_FOLDER_NAMES:
        return ARMORY_SECTION
    return head if head in COLLECTIONS else None


def in_book_section(path: Path) -> bool:
    """Whether ``path`` is in ``books/`` or the armory: the trees of system folders."""
    return collection_of(path) in BOOK_SECTIONS


def is_armory(path: Path) -> bool:
    """Whether ``path`` is in the armory, the library's wargame books."""
    return collection_of(path) == ARMORY_SECTION


# Everything export can write beside a content file. The cover's compound
# ``.cover.jpg`` is what lets it be listed here at all: a bare ``.jpg`` could
# not be told apart from ordinary library content (a map, a token, an image
# book), so hiding it would risk hiding the content itself.
_COMPANION_SUFFIXES = (*SIDECAR_SUFFIXES, COVER_SUFFIX)

# Content a sidecar can belong to. A sidecar is only recognised as one when it
# sits beside a file the library actually indexes, so an orphaned ``.opf`` stays
# visible and manageable rather than silently disappearing.
_CONTENT_EXTS = DOC_EXTS | IMAGE_EXTS | AUDIO_EXTS | MAP_IMAGE_EXTS | ARCHIVE_EXTS


def sidecar_stem(name: str) -> Optional[str]:
    """The content stem a sidecar filename belongs to, or ``None``.

    Compound suffixes are why this cannot be ``os.path.splitext``: that would
    reduce ``Guide.grimoire.json`` to ``Guide.grimoire`` and the pairing check
    would never find ``Guide.pdf``. Suffixes are tested longest-first for the
    same reason - ``.cover.jpg`` must win over ``.jpg``.
    """
    lowered = name.lower()
    for suffix in sorted(_COMPANION_SUFFIXES, key=len, reverse=True):
        if lowered.endswith(suffix) and len(name) > len(suffix):
            return name[: -len(suffix)]
    return None


def _has_content_sibling(directory: Path, stem: str, names: set[str]) -> bool:
    """Whether ``stem`` names an indexable file in this directory.

    ``names`` is the directory listing the caller already has, so a folder of
    n entries costs one scan rather than one stat per candidate.
    """
    lowered = {n.lower() for n in names}
    return any(f"{stem}{ext}".lower() in lowered for ext in _CONTENT_EXTS)


def is_sidecar(path: Path, *, siblings: Optional[set[str]] = None) -> bool:
    """Whether ``path`` is metadata *about* library content rather than content.

    True only for a file that both carries a companion suffix **and** sits next
    to content with the same stem. The pairing requirement is deliberate: it is
    what keeps a hand-maintained ``.opf`` whose book has been deleted from
    vanishing out of the file manager.
    """
    stem = sidecar_stem(path.name)
    if stem is None:
        return False

    directory = path.parent
    if siblings is None:
        try:
            siblings = {e.name for e in os.scandir(directory)}
        except OSError:
            return False
    return _has_content_sibling(directory, stem, siblings)


def sidecars_for(content: Path) -> list[Path]:
    """Every sidecar file that belongs to ``content``, on disk now.

    Used to carry them along on a move or rename. Only files that exist are
    returned, so a book exported in one format does not drag phantom paths.
    """
    stem = content.name[: -len(content.suffix)] if content.suffix else content.name
    directory = content.parent
    candidates = (directory / f"{stem}{suffix}" for suffix in _COMPANION_SUFFIXES)
    # ``os.path.isfile`` answers False for a name too long to exist, where
    # ``Path.is_file`` raises: a long stem with a long suffix can pass the limit.
    return [p for p in candidates if os.path.isfile(p)]


def library_writable() -> bool:
    """Whether the library root can be written to at all.

    A cheap probe of the root, used to decide whether the UI offers destructive
    file actions anywhere outside the file manager. Deliberately root-level: a
    per-folder answer would need a stat per row, and a read-only *mount* is the
    case this exists to detect. Individual operations still check their own
    target, so a folder made read-only on its own is caught where it matters.
    """
    root = library_root()
    return root.is_dir() and os.access(root, os.W_OK | os.X_OK)


def assert_writable(path: Path) -> None:
    """Raise a clear error when ``path``'s filesystem cannot be written.

    A read-only bind mount is a supported way to run Grimoire, and the failure it
    produces (``EROFS`` deep inside a rename) is opaque. Checking up front turns
    it into an actionable message instead of a 500. The directory itself is
    probed, since write permission on the *parent* is what a create/move needs.
    """
    probe = path if path.is_dir() else path.parent
    assert_not_linked(probe)
    if not os.access(probe, os.W_OK | os.X_OK):
        raise not_writable(probe)


def _shown(path: str) -> str:
    """``path`` as the library names it, or its own name when it cannot.

    A link reached through another spelling of the root resolves outside the
    library, so it has no library-relative path to show.
    """
    try:
        return to_relative(Path(path))
    except ValueError:
        return os.path.basename(path)


def assert_not_linked(*paths: Path) -> None:
    """Refuse to change anything at or under a link in the library (issue #978).

    A linked folder is the admin's own library, kept in the organization they
    chose and only *shown* through Grimoire's. Moving, renaming or deleting in
    it, or uploading into it, would rearrange that - so the file manager reads
    through links and never writes through one. The link itself counts too:
    renaming or deleting it is a change to the library's filesystem that belongs
    to whoever made it.
    """
    root = library_root()
    for path in paths:
        link = library_links.first_link(path, root)
        if link is not None:
            raise LibraryFSError(
                f"'{_shown(link)}' is a link to a folder outside Grimoire's "
                "own layout, so Grimoire only reads it. Change it on the host instead.",
                code="read_only",
            )


def assert_holds_no_link(path: Path, *, pending_deletes: bool = False) -> None:
    """Refuse to move, rename or delete a folder that has a link somewhere in it.

    The link would go along: a relative one would then point somewhere else, a
    move to another disk would copy it - Grimoire making a link - and a delete
    would remove it. Links are the admin's to manage on the host (issue #978).
    A file, or a link itself, is :func:`assert_not_linked`'s question.

    ``pending_deletes`` also refuses a folder holding something a delete has
    set aside and not finished removing (``set_aside``): moved along, it would
    be stranded where the next scan never looks for it. Checked in the same
    walk.
    """
    if path.is_symlink() or not path.is_dir():
        return

    def blocks(entry: os.DirEntry[str]) -> bool:
        return entry.is_symlink() or (pending_deletes and entry.name.startswith(ASIDE_PREFIX))

    link = library_links.entry_inside(path, blocks)
    if link is not None and not os.path.islink(link):
        raise LibraryFSError(
            f"A delete is still being finished in '{_shown(str(path))}' - try again after "
            "the next library scan",
            code="conflict",
        )
    if link is not None:
        raise LibraryFSError(
            f"'{_shown(str(path))}' holds a link ('{_shown(link)}'), so "
            "Grimoire leaves it where it is. Remove or move the link on the host first.",
            code="read_only",
        )


def _on_read_only_mount(path: Path) -> bool:
    statvfs = getattr(os, "statvfs", None)  # absent on Windows
    if statvfs is None:
        return False
    try:
        return bool(statvfs(path).f_flag & os.ST_RDONLY)
    except OSError:
        return False


def not_writable(path: Path) -> LibraryFSError:
    """The error for a library folder Grimoire can't write to, naming the cause.

    Both share the ``read_only`` code (callers only need "can't write here"), but
    the fixes differ: a read-only mount needs remounting, while a folder the
    container's user lacks permission on - common since the image stopped
    running as root - needs that user given access, or ``PUID``/``PGID`` set.
    """
    if _on_read_only_mount(path):
        return LibraryFSError(
            "The library is mounted read-only, so it cannot be modified. "
            "Remount it read-write to manage files from Grimoire.",
            code="read_only",
        )
    try:
        relative = to_relative(path)
        where = f"'{relative}'" if relative not in ("", ".") else "the library folder"
    except ValueError:
        where = "this folder"
    getuid = getattr(os, "getuid", None)
    who = f"the user it runs as (uid {getuid()})" if getuid else "the user it runs as"
    return LibraryFSError(
        f"Grimoire doesn't have permission to write to {where}: {who} can't write "
        "there. Give that user write access on the host, or set PUID and PGID to "
        "the owner of your library files.",
        code="read_only",
    )


# ---------------------------------------------------------------------------
# Re-deriving a book's system and category after a move
# ---------------------------------------------------------------------------

