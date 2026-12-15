"""Deciding where a book belongs on disk, from its system and category.

The scanner infers a book's system and category *from* its folder path, so
writing those fields from the UI only sticks if the file moves to match. These
helpers answer "which folder should this book live in", reusing the scanner's
own inference so a relocation lands somewhere that infers back to the same
values — otherwise the next scan would silently undo the edit. Performing the
move is :func:`..moves.relocate_book_for_category`; this module only decides.
"""
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from sqlalchemy.orm import Session

from ...config import logger
from ...indexer.categories import (
    UNCATEGORIZED,
    agnostic_category,
    detect_container_kind,
    folder_category_inference_disabled,
    guess_category,
    is_shared_library_folder,
    is_special_collection_folder,
    restricted_category_slugs,
    strip_container_suffix,
)
from ...indexer.system_slugs import SlugPair, find_system, folder_system_name, slug_pair
from ...indexer.constants import CONTAINER_AGNOSTIC, NO_AUTO_CATEGORY_MARKER
from ...indexer.factions import place_wargame_book
from ...models.game_types import GAME_TYPE_WARGAME, game_type_for_path
from ...models.library import GameSystem
from .constants import SCAFFOLD_CATEGORY_FOLDERS
from .paths import library_root, to_relative

def _system_folder_name(raw_name: str) -> str:
    """The system name the scanner would derive from a folder name.

    The scanner's own ``folder_system_name``, so a moved book lands on the same
    system row a rescan would have given it.
    """
    return folder_system_name(raw_name)[0]


def _system_depth_for(db: Session, parts: list[str]) -> int:
    """How many path segments precede the category folder.

    ``parts`` is the library-relative path split on "/", starting with ``books``
    (or ``armory``, which is laid out the same way).

    2 for the plain ``books/<system>/<category>/`` layout, and one more for every
    *container* stacked above the system: a family holding a parent-system
    holding editions puts the category folder at index 4 (issues #261/#262/#301).
    This mirrors ``_scan_container``, which recurses through containers with
    ``depth + 1`` and only reads categories in the first folder that is not one —
    so the walk has to continue past ``parts[1]`` rather than stopping there.
    Testing only that first folder capped the answer at 3, which is how a rename
    or move under two containers read the *system* folder as the category and
    reattached the book to the inner container (issue #413).

    A container declares itself by marker file or by name suffix; the DB is a
    fallback for the suffix form on rows written before the folder was read,
    asked about the systems of the path's own game type.
    """
    depth = 1
    # Walk down from books/ while each folder is a container. The first one that
    # is not is the system folder, and its children are the categories — so the
    # category folder sits at the index just past it.
    while depth + 1 < len(parts) and _is_container(db, parts, depth):
        depth += 1
    return max(depth + 1, 2)


def _is_container(db: Session, parts: list[str], depth: int) -> bool:
    """Whether the folder at ``parts[depth]`` holds systems rather than categories."""
    folder = library_root().joinpath(*parts[: depth + 1])
    # A name suffix (``(parent-system)``) is as authoritative as a marker file,
    # and unlike the marker it needs no disk read. A top-level agnostic folder is
    # the one exception, as in the scanner: its subfolders are categories, not
    # systems. Inside another container the scanner recurses into any kind.
    _, suffix_kind = strip_container_suffix(parts[depth])
    kind = suffix_kind or detect_container_kind(folder, parts[depth])
    if kind:
        return kind != CONTAINER_AGNOSTIC or depth > 1
    # A suffix-declared container that has since been renamed leaves nothing on
    # disk. Its child systems do carry ``parent_id``, so look the *nested* folder
    # up — but only believe it when that parent is this folder. In a standard
    # layout the next segment is the *category* folder, and a system elsewhere in
    # the library that happens to share its name ("Core") must not be mistaken
    # for a nested system here.
    if depth + 1 >= len(parts):
        return False
    nested = (
        db.query(GameSystem)
        .filter(
            GameSystem.name == _system_folder_name(parts[depth + 1]),
            GameSystem.game_type == game_type_for_path(parts[0]),
        )
        .first()
    )
    parent_id = getattr(nested, "parent_id", None) if nested is not None else None
    if not parent_id:
        return False
    parent = db.query(GameSystem).filter(GameSystem.id == parent_id).first()
    return parent is not None and parent.name == _system_folder_name(parts[depth])


def _is_shared_shelf(parts: list[str], depth: int) -> bool:
    """Whether the folder at ``parts[depth - 1]`` is a container's ``shared-library/``.

    ``depth`` is what :func:`_system_depth_for` returned, so that folder stands
    in the system slot, just inside the last container on the path.
    """
    if depth < 3:
        return False
    container = library_root().joinpath(*parts[: depth - 1])
    return is_shared_library_folder(parts[depth - 1], _container_kind_at(container))


def _container_kind_at(folder: Path) -> str:
    """The container kind a books folder declares, by marker, suffix, or name."""
    _, suffix_kind = strip_container_suffix(folder.name)
    return suffix_kind or detect_container_kind(folder, folder.name)


def _reads_folder_names(system_dir: Path) -> bool:
    """Whether the scanner files books in ``system_dir`` by subfolder name.

    The special collections do (``agnostic_category``) - by reserved name, or
    for the agnostic one by marker file or suffix too, the same test the
    scanner's ``_scan_system_folder`` makes. Only a top-level folder can be one:
    the scanner never reads a container's child that way. Every other system
    infers from keywords (``guess_category``).
    """
    return len(to_relative(system_dir).split("/")) == 2 and (
        is_special_collection_folder(_system_folder_name(system_dir.name))
        or _container_kind_at(system_dir) == CONTAINER_AGNOSTIC
    )


def _container_child_slug(parts: list[str], depth: int) -> SlugPair:
    """The slugs ``_register_system`` gives the system folder at ``parts[depth - 1]``.

    A container's children are slugged under it — ``_resolve_system_folder`` is
    handed the container's folder — and that nests, so an edition two containers
    down is ``family--parent--5e``. Rebuilding the chain from the path is what
    lets a nested system be found at all: its own folder name alone slugifies to
    something no row carries.
    """
    pair: Optional[SlugPair] = None
    for segment in parts[1:depth]:
        pair = slug_pair(_system_folder_name(segment), pair)
    assert pair is not None
    return pair


def _match_system(
    db: Session, folder_name: str, *, game_type: str, slug: Optional[SlugPair] = None
) -> Optional[GameSystem]:
    """The system row a books folder maps to, matched by slug then name.

    Only systems of ``game_type`` - the side of the library the folder is on -
    are candidates. Names and slugs are unique per game type, so BattleTech the
    wargame and BattleTech the role-playing game can share a folder name, and a
    book moved into ``armory/BattleTech`` must never land on the RPG's shelf.

    ``slug`` is the scanner's own namespaced slug for a container's child, and
    is tried first because it is the only identifier that survives everything
    the display name does not: ``_register_system`` names an edition
    "{container} {folder}", prettifies a one-page child, uniquifies a name
    collision with a suffix, and leaves a hand-renamed system alone forever
    after (``name_is_custom``). Matching on the bare folder name found none of
    those, so every renamed or moved book under a container silently fell back
    to the container row (issue #434).
    """
    if slug is not None:
        row = find_system(db, slug, game_type)
        if row is not None:
            return row
    name = _system_folder_name(folder_name)
    return find_system(db, slug_pair(name), game_type, name)


@dataclass
class BookPlacement:
    """What a book's path says about it, as the scanner would read it.

    ``system`` is None when no registered system of ``game_type`` matches the
    path. ``factions`` is the wargame faction chain the folders name, outermost
    first - always empty in ``books/``.
    """

    system: Optional[GameSystem]
    category: str
    game_type: str
    factions: list[str] = field(default_factory=list)


def resolve_book_placement(db: Session, dest_file: Path) -> tuple[Optional[str], str]:
    """Return ``(game_system_id, category)`` for a book at ``dest_file``.

    The two-value form of :func:`read_book_placement`.
    """
    placement = read_book_placement(db, dest_file)
    return (placement.system.id if placement.system else None), placement.category


def read_book_placement(db: Session, dest_file: Path) -> BookPlacement:
    """The system, category, game type and factions for a book at ``dest_file``.

    A move across systems has to answer the same question the scanner answers
    during a walk, but without a walk: which system row owns this path, and what
    category does the folder structure imply? Both are re-derived from the
    destination path so the record matches what the next rescan would produce —
    if they disagreed, the rescan would silently rewrite the move.

    The system is matched against existing rows rather than created: creating
    systems is ``create_folder``'s job, and a move should never invent one as a
    side effect. Under a container that match is made on the scanner's own
    namespaced slug, since a child's display name is derived rather than equal
    to its folder name (issue #434).

    In the armory the system is matched among wargames, and the category and
    factions are read the way the scanner reads a wargame book
    (``indexer.factions.place_wargame_book``): ``Factions/Necrons/Codex.pdf``
    is an army book of the Necrons.
    """
    rel = to_relative(dest_file)
    parts = rel.split("/")
    game_type = game_type_for_path(rel)
    # parts: books/<system>/[...]/<file>  — anything shorter has no system folder.
    if len(parts) < 3:
        return BookPlacement(None, UNCATEGORIZED, game_type)

    system_folder = parts[1]

    # Every container above the system shifts the subsequent segments right by
    # one; the scanner expresses that as `system_depth`. Shared with
    # ``system_root_for`` so both agree on where the category folder starts —
    # asking whether the row at ``parts[1]`` has a parent got this wrong for a
    # marker-declared container, whose own row has no parent (issue #395).
    depth = _system_depth_for(db, parts)
    # The system folder is the last segment before the category folder, so it
    # walks right with the depth: `parts[1]` unnested, `parts[2]` inside one
    # container, `parts[3]` inside two (issue #413). A container's
    # `shared-library/` stands where a system folder would, but its books belong
    # to the container itself (issue #446).
    owner_depth = depth - 1 if _is_shared_shelf(parts, depth) else depth
    system = _match_system(
        db,
        parts[owner_depth - 1],
        game_type=game_type,
        slug=_container_child_slug(parts, owner_depth) if owner_depth > 2 else None,
    )
    if system is None and depth > 2:
        # An unregistered nested folder should still land on the container row
        # rather than orphaning the book, as it did before containers nested.
        system = _match_system(db, system_folder, game_type=game_type)

    # The folder the categories sit in: the system's own, or a container's
    # ``shared-library/``, which the scanner reads with keywords like any shelf.
    if _reads_folder_names(library_root().joinpath(*parts[:depth])):
        kept = restricted_category_slugs(db)
        return BookPlacement(system, agnostic_category(rel, depth, kept), game_type)
    if game_type == GAME_TYPE_WARGAME:
        # The armory's paths have the same depth as books/'s, so the scanner's
        # ``system_depth`` is the same number here.
        category, chain = place_wargame_book(rel, depth, str(library_root()))
        return BookPlacement(system, category, game_type, chain)
    return BookPlacement(system, guess_category(rel, system_depth=depth), game_type)


# The folder name to create for a canonical category that has no folder yet.
# Derived from SCAFFOLD_CATEGORY_FOLDERS so a category relocation and the
# scaffold button produce the same shelf rather than two spellings of it.
CATEGORY_FOLDER_NAMES = {
    guess_category(f"books/system/{name}/x.pdf"): name for name in SCAFFOLD_CATEGORY_FOLDERS
}


def system_root_for(db: Session, book_path: Path) -> Optional[Path]:
    """The system folder a book sits under, or None when it is not in one.

    The category folder is a *child* of this, so relocating a book means finding
    this root first. Depth mirrors ``resolve_book_placement``: a system nested in
    a container folder pushes everything one segment right.
    """
    rel = to_relative(book_path)
    parts = rel.split("/")
    if len(parts) < 3:
        return None

    depth = _system_depth_for(db, parts)
    if len(parts) <= depth:
        return None
    return library_root().joinpath(*parts[:depth])


def folder_categories_off(db: Session, book_path: Path) -> bool:
    """Whether a book at ``book_path`` keeps a category set by hand (issue #1112).

    True when folder-name category inference is off, for the whole library or
    for this book's system through a ``.no-auto-category`` marker in its folder:
    the same test the scanner makes. Then the category is metadata only. No
    rescan reads it back from the folders, so a category edit leaves the file
    where it is, and a move leaves the category as it was.
    """
    if folder_category_inference_disabled(db):
        return True
    root = system_root_for(db, book_path)
    if root is None:
        return False
    if (root / NO_AUTO_CATEGORY_MARKER).exists():
        return True
    # A container's ``shared-library/`` holds the container's own books, and the
    # scanner honours a marker on the container as well as on the shelf.
    parts = to_relative(book_path).split("/")
    depth = _system_depth_for(db, parts)
    return _is_shared_shelf(parts, depth) and (root.parent / NO_AUTO_CATEGORY_MARKER).exists()


# The longest file name most filesystems allow (ext4, APFS, NTFS), in bytes.
_MAX_FOLDER_NAME_BYTES = 255

# Unicode categories a folder name may not hold: control characters, line and
# paragraph separators, and invisible format characters.
_NOT_IN_A_NAME = frozenset({"Cc", "Cf", "Zl", "Zp"})


def is_category_name(category: str) -> bool:
    """Whether ``category`` can name a single folder inside a system folder.

    A category becomes a folder name when a book is moved into it, so it may not
    hold a path separator, ``..``, a control character (a NUL, or a line break
    that would split the folder name in every listing), a Unicode line or
    paragraph separator, an invisible format character (zero-width spaces and
    joiners, direction marks, a byte-order mark - a folder that reads the same
    as another but isn't) or a leading dot (hidden
    folders are skipped by the scanner, so a book there would vanish from the
    library). Nor may it be blank or start or end with whitespace - a folder
    named " " or "core " looks like no folder or like "core" - or run past what
    a filesystem takes as one name, since a folder that can't be made leaves the
    book where it was and the next rescan puts the old category back.
    """
    return bool(category.strip()) and not (
        any(c in category for c in ("/", "\\"))
        or any(unicodedata.category(c) in _NOT_IN_A_NAME for c in category)
        or ".." in category
        or category.startswith(".")
        or category != category.strip()
        or len(category.encode("utf-8", "surrogatepass")) > _MAX_FOLDER_NAME_BYTES
    )


def _within(root: Path, target: Path) -> bool:
    """True when ``target`` is a folder strictly inside ``root`` once both are resolved.

    Stricter than ``safe_join``, which follows a link in the library (issue
    #978): a symlinked category folder never leads a book out of its system,
    since Grimoire does not write through a link.
    """
    try:
        resolved_root, resolved = root.resolve(), target.resolve()
    except (OSError, RuntimeError):
        return False
    return resolved != resolved_root and resolved.is_relative_to(resolved_root)


def category_folder_for(
    db: Session, book_path: Path, category: str, *, create: bool = True
) -> Optional[Path]:
    """The folder under a book's system that holds ``category``, creating it if asked.

    Matched on the *inferred category* of each existing child rather than on the
    folder's name, for the same reason ``scaffold_categories`` does: a user whose
    core books live in "Rulebooks" should have a re-categorised book join them,
    not gain a second "Core" folder splitting one category across two shelves.

    Returns None when there is no system folder to hang a category off, or when
    the folder is absent and ``create`` is False.
    """
    if not is_category_name(category):
        return None
    root = system_root_for(db, book_path)
    if root is None or not root.is_dir():
        return None

    # The category folder sits right inside ``root``, however deep that is: a
    # system in a container, or a container's ``shared-library/`` (issue #446).
    root_depth = len(to_relative(root).split("/"))
    # Read each folder the way the scanner will read the book once it is there:
    # in a special collection "OSR Zines" is its own heading, not a magazine
    # shelf (issue #1013).
    agnostic = _reads_folder_names(root)
    kept = restricted_category_slugs(db) if agnostic else frozenset()
    try:
        for child in sorted(root.iterdir(), key=lambda c: c.name.lower()):
            if not child.is_dir() or child.name.startswith("."):
                continue
            probe = f"{to_relative(child)}/x.pdf"
            read = (
                agnostic_category(probe, root_depth, kept)
                if agnostic
                else guess_category(probe, system_depth=root_depth)
            )
            if read == category:
                return child if _within(root, child) else None
    except OSError as e:
        logger.warning("Could not read %s while resolving a category folder: %s", root, e)
        return None

    if not create:
        return None
    # No folder covers this category. Use the canonical spelling when the
    # category is one of the standard set; otherwise title-case the slug, which
    # is what the scanner would infer straight back to a custom category.
    name = CATEGORY_FOLDER_NAMES.get(category) or category.replace("-", " ").title()
    target = root / name
    if target.parent != root:
        return None
    if target.exists():
        # The canonical folder is there but reads as another category: in a
        # special collection, ``Maps/`` while ``maps`` is restricted (see
        # ``agnostic_category``'s ``kept``). Moving the book into it would not
        # file it as ``category``, so it stays where it is.
        return None
    try:
        target.mkdir()
    except OSError as e:
        logger.warning("Could not create category folder %s: %s", target, e)
        return None
    return target if _within(root, target) else None

