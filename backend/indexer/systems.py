"""Resolving books folders into ``GameSystem`` rows.

A folder under ``books/`` is not simply a system: its name encodes an ``(nsfw)``
suffix, an optional container suffix (``(parent-system)``, ``(one-page)``, …),
and a leading sort-order prefix, all of which are peeled off before the row is
matched or created. ``_register_system`` is the single place a system row is
created or re-adopted, so the slug-collision and rename-adoption rules live
together rather than being re-derived at each call site.

"""
import logging
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from ..filenames import display_name as safe_name
from ._context import _ScanContext
from .categories import (
    detect_container_kind,
    has_nsfw_marker,
    is_one_page_folder,
    is_system_agnostic_folder,
)
from .constants import (
    CONTAINER_AGNOSTIC,
    CONTAINER_ONE_PAGE,
)
from .metadata import _find_folder_artwork
from .system_slugs import (
    Claimant,
    SlugPair,
    Siblings,
    adopt_legacy_row,
    folder_system_name,
    hand_over,
    slug_pair,
)
from ._db import DatabaseBusyError, _db_call, end_read
from ..config import begin_write
from ..models import GameSystem
from ..models.game_types import GAME_TYPE_TTRPG

logger = logging.getLogger("grimoire.indexer")


@dataclass
class _SystemFolder:
    """A books folder resolved into the system row it should map to."""

    path: Path
    name: str
    is_nsfw: bool
    container_kind: str
    # The slug the row is found by, and the one an older scan gave it. See
    # ``system_slugs``.
    pair: SlugPair
    # The prefix the folder's slugs were namespaced under, when inside a container.
    prefix: Optional[SlugPair] = None
    # Where the system's books sit: the folder, or for a loose one-page file the
    # file's own path without its extension.
    books_under: str = ""

    @property
    def slug(self) -> str:
        return self.pair.slug


def _resolve_system_folder(
    system_dir: Path, parent: Optional[_SystemFolder] = None
) -> _SystemFolder:
    """Interpret a books folder name into the system it describes.

    Peels off, in order: the ``(nsfw)`` suffix (or ``.nsfw`` marker), the
    ``(parent-system)``/``(one-page)`` container suffix, and any leading
    sort-order prefix (``!$%``). A container's children are slugged under the
    container (``parent``), so two containers can both hold a ``core`` folder
    without colliding on the unique ``slug`` column.
    """
    raw_name = system_dir.name
    is_nsfw = bool(re.search(r"\(nsfw\)", raw_name, re.IGNORECASE)) or has_nsfw_marker(system_dir)
    # An explicit container marks all it holds.
    is_nsfw = is_nsfw or (parent is not None and parent.is_nsfw)
    # Must happen before slug/name/special-collection derivation.
    name, suffix_kind = folder_system_name(raw_name)
    container_kind = suffix_kind or detect_container_kind(system_dir, name)
    prefix = parent.pair if parent is not None else None
    return _SystemFolder(
        path=system_dir,
        name=name,
        is_nsfw=is_nsfw,
        container_kind=container_kind,
        pair=slug_pair(name, prefix),
        prefix=prefix,
        books_under=f"{system_dir}{os.sep}",
    )


def _adopt_existing_system(
    ctx: _ScanContext, name: str, new_slug: str, game_type: str = GAME_TYPE_TTRPG
) -> Optional[GameSystem]:
    """Claim a pre-existing flat system for a container, or return None.

    Reorganising ``books/Dungeons & Dragons 5e/`` into
    ``books/Dungeons & Dragons/5e/`` changes a system's derived slug but not the
    name the scanner generates for it. Rather than orphan the old row (and trip
    the unique ``name`` constraint inserting a new one), re-slug the existing
    system so its books, metadata, and tags follow it into the container.

    Only unclaimed systems are adopted: a row already sitting inside another
    container belongs to that one, and is left alone. Nor does a system cross
    sides: a wargame folder never adopts a role-playing row of the same name.
    """
    session = ctx.session
    existing = _db_call(
        lambda: session.query(GameSystem).filter_by(name=name, game_type=game_type).first(),
        f"query system by name '{name}'",
        session,
    )
    if existing is None or existing.parent_id or existing.container_kind:
        return None
    logger.info(f"Adopting existing system '{name}' into its container (slug -> {new_slug})")
    existing.slug = new_slug
    return existing


def _name_holder(
    ctx: _ScanContext, name: str, game_type: str, owner: Optional[GameSystem]
) -> Optional[GameSystem]:
    """The system of ``game_type`` already called ``name``, other than ``owner``."""
    session = ctx.session

    def query() -> Optional[GameSystem]:
        q = session.query(GameSystem).filter_by(name=name, game_type=game_type)
        if owner is not None:
            q = q.filter(GameSystem.id != owner.id)
        return q.first()

    return _db_call(query, f"query system by name '{name}'", session)


def _unique_system_name(
    ctx: _ScanContext,
    name: str,
    slug: str,
    game_type: str = GAME_TYPE_TTRPG,
    owner: Optional[GameSystem] = None,
) -> str:
    """Return ``name``, or a suffixed variant when the name is already taken.

    ``game_systems.name`` is unique within a game type. A folder layout can
    legitimately generate a name that collides with an unrelated existing system
    of the same game type, and a scan must not die on that — so disambiguate with the
    slug, then a counter.

    ``owner`` is the row the name is for, when it already exists: its own name
    is no clash. A rescan passes it, so a row registered as ``Game (shelf--game)``
    keeps that name for as long as another system holds ``Game``, rather than
    trying to take ``Game`` back and failing the unique constraint on every scan
    (issue #1017), and takes the plain name once it is free.
    """
    if _name_holder(ctx, name, game_type, owner) is None:
        return name
    candidate = f"{name} ({slug})"
    suffix = 2
    while _name_holder(ctx, candidate, game_type, owner) is not None:
        candidate = f"{name} ({slug}-{suffix})"
        suffix += 1
    if owner is None or owner.name != candidate:
        logger.warning(
            f"System name '{name}' is already in use; registering this folder as "
            f"'{candidate}'. Rename it in the UI to something clearer."
        )
    return candidate


def _register_system(
    ctx: _ScanContext,
    folder: _SystemFolder,
    *,
    display_name: str | None = None,
    parent: Optional[GameSystem] = None,
    edition: str = "",
    system_family: str = "",
    publisher: str = "",
    attribute_parent: bool = True,
    game_type: str = GAME_TYPE_TTRPG,
    siblings: Optional[Siblings] = None,
) -> Optional[GameSystem]:
    """Insert or update the GameSystem row for one folder. None on any failure.

    Runs in a savepoint so a folder the database rejects is skipped on its own.
    Every system is registered before any is committed, so an error escaping
    here used to roll back - or abort - the registration of every other folder
    in the library along with it (issue #547). That includes a locked database:
    ``_db_call`` rolls back only the savepoint, which closes it, so the steps
    inside let :class:`DatabaseBusyError` leave it rather than carry on.

    A busy database is tried once more, holding the write lock from the start.
    The first try reads before it writes, and SQLite does not let such a
    transaction wait for another writer: it is refused at once, whether that
    writer is still at work or has just committed
    (``DatabaseBusyError.stale_snapshot``). Taking the lock first does wait.
    The keyword arguments are :func:`_register_system_row`'s.
    """
    error: Exception | None = None
    for attempt in (1, 2):
        try:
            if attempt == 2:
                begin_write(ctx.session, immediate=True)
            with ctx.session.begin_nested():
                system = _register_system_row(
                    ctx,
                    folder,
                    display_name=display_name,
                    parent=parent,
                    edition=edition,
                    system_family=system_family,
                    publisher=publisher,
                    attribute_parent=attribute_parent,
                    game_type=game_type,
                    siblings=siblings,
                )
            if attempt == 2:
                # Let other writers in again before the next folder.
                _db_call(ctx.session.commit, f"commit system '{folder.name}'", ctx.session)
            return system
        except DatabaseBusyError as e:
            if attempt == 1:
                # Another connection was writing (a request, or a startup task
                # such as the session purge) while this savepoint had only
                # read. The savepoint is gone and nothing of its own was
                # written; ending the transaction gives the retry a current
                # view. A commit rather than a rollback: on SQLite each earlier
                # registration's savepoint was the outermost transaction and is
                # already committed, so committing keeps the ORM agreeing with
                # the database about those rows.
                end_read(ctx.session)
                continue
            error = e
        except Exception as e:
            error = e
        break
    if attempt == 2:
        end_read(ctx.session)
    logger.error(
        "Could not register the system folder '%s', skipping it: %s",
        safe_name(str(folder.path)),
        error,
    )
    ctx.stats["errors"] += 1
    return None


def _register_system_row(
    ctx: _ScanContext,
    folder: _SystemFolder,
    *,
    display_name: str | None = None,
    parent: Optional[GameSystem] = None,
    edition: str = "",
    system_family: str = "",
    publisher: str = "",
    attribute_parent: bool = True,
    game_type: str = GAME_TYPE_TTRPG,
    siblings: Optional[Siblings] = None,
) -> Optional[GameSystem]:
    """The body of :func:`_register_system`, outside its savepoint.

    ``display_name`` overrides the stored name for a container's children (e.g.
    "Dungeons & Dragons 5e" for the ``5e`` folder). It is only ever applied to a
    freshly created row or one whose ``name_is_custom`` is false, so a user's
    rename survives every subsequent rescan.

    ``system_family``/``publisher`` carry a family or publisher container's name
    down onto its children (issue #301), so the folder structure populates the
    metadata fields that already exist. Both follow the same rule as ``edition``:
    filled in only when the child has no value of its own, so metadata from an
    OPF sidecar, an add-on, or a manual edit is never overwritten by a rescan.

    ``attribute_parent`` is whether the container's name means "this child is a
    variant of X" — true only for a parent-system shelf. Family, publisher, and
    generic shelves hold independent systems, so they leave ``parent_system``
    empty rather than implying an edition relationship that isn't there.

    ``game_type`` is the collection the folder was found in: ``wargame`` under
    ``armory/``. Systems are matched within it, so a wargame and a
    role-playing game may share a folder name (BattleTech is both).

    ``siblings`` lists the other systems at the folder's level, for settling
    which folder a row written by an older scan belongs to (``system_slugs``).
    """
    session = ctx.session
    stats = ctx.stats
    name = display_name or folder.name
    logger.debug(f"DB: querying system '{folder.slug}'")
    system = _db_call(
        lambda: session.query(GameSystem)
        .filter_by(slug=folder.slug, game_type=game_type)
        .first(),
        f"query system '{folder.slug}'",
        session,
    )
    if folder.pair.slug == folder.pair.legacy:
        # A plain name: its slug never changed, so the row it finds may be one an
        # older scan let a punctuated folder beside it share.
        if system is not None and hand_over(
            session, system, folder.name, name, game_type, folder.prefix, siblings
        ):
            system = None
    elif system is None:
        claimant = Claimant(
            folder.name, name, folder.books_under, parent.id if parent is not None else None
        )
        system = adopt_legacy_row(session, folder.pair, game_type, claimant, siblings)

    if system is None and parent is not None:
        # Adopting an existing flat system into a container. Someone who
        # reorganised books/Dungeons & Dragons 5e/ into
        # books/Dungeons & Dragons/5e/ already has a "Dungeons & Dragons 5e" row
        # holding all their books, metadata, and tags; ``name`` is unique, so
        # inserting a second one would fail. Re-point the existing row at its new
        # container instead, keeping everything attached to it.
        system = _adopt_existing_system(ctx, name, folder.slug, game_type)

    if system is None:
        # ``name`` is unique and may still be taken by an unrelated system (or one
        # already owned by a different container), so fall back to a suffixed name
        # rather than crashing the whole scan.
        name = _unique_system_name(ctx, name, folder.slug, game_type)

    # The reserved folder names claim the collection implicitly; the explicit
    # container marker claims it for a folder named anything else. Either way the
    # row is the agnostic collection, so the library shows it in the special
    # strip rather than as an ordinary game system.
    is_agnostic = is_system_agnostic_folder(folder.name) or (
        folder.container_kind == CONTAINER_AGNOSTIC
    )
    # The one-page flag marks the *collection*, not its children: a child of a
    # one-page container is an ordinary small system and counts toward the
    # library's system total (issue #262).
    is_one_page = folder.container_kind == CONTAINER_ONE_PAGE or (
        parent is None and is_one_page_folder(folder.name)
    )
    if not system:
        system = GameSystem(
            name=name,
            slug=folder.slug,
            game_type=game_type,
            is_explicit=folder.is_nsfw,
            is_system_agnostic=is_agnostic,
            is_one_page=is_one_page,
            container_kind=folder.container_kind,
            parent_id=parent.id if parent else None,
            parent_system=parent.name if parent and attribute_parent else "",
            edition=edition,
            system_family=system_family,
            publishers=[{"name": publisher}] if publisher else [],
        )
        session.add(system)
        logger.debug(f"DB: flushing new system '{name}'")
        _db_call(session.flush, f"flush system '{name}'", session)
        stats["new_systems"] += 1
        ctx.created_system_ids.add(system.id)
        logger.info(f"Found a new game system: {name}" + (" (mature)" if folder.is_nsfw else ""))
    else:
        if folder.is_nsfw and not system.is_explicit:
            system.is_explicit = True
        # Both flags track the folder in *both* directions. They used to be
        # set-only, so re-typing a shelf — ``Fantasy (one-page)`` renamed to
        # ``Fantasy (publisher)`` — updated ``container_kind`` while leaving the
        # old flag set, and the row stayed pinned in the special-collections
        # strip claiming to be a collection it no longer was.
        if bool(system.is_system_agnostic) != is_agnostic:
            system.is_system_agnostic = is_agnostic
        if bool(system.is_one_page) != is_one_page:
            system.is_one_page = is_one_page
        if (system.container_kind or "") != folder.container_kind:
            system.container_kind = folder.container_kind
        if parent is not None and system.parent_id != parent.id:
            system.parent_id = parent.id
        # Folder-derived name/parentage refresh, unless the user has renamed it.
        if not system.name_is_custom and system.name != name:
            name = _unique_system_name(ctx, name, folder.slug, game_type, owner=system)
            if system.name != name:
                _rename_system(ctx, system, name)
        if parent is not None:
            # Only edition containers imply a parent_system; see the insert path.
            if not system.parent_system and attribute_parent:
                system.parent_system = parent.name
            if edition and not system.edition:
                system.edition = edition
        if system_family and not system.system_family:
            system.system_family = system_family
        if publisher and not system.publishers:
            system.publishers = [{"name": publisher}]

    # Folder cover convention: a cover.*/folder.* image at the system root
    # becomes the system's cover (precedence: folder > uploaded > book cover).
    # Stored library-relative so it survives moves of the whole library dir.
    artwork = _find_folder_artwork(str(folder.path))
    new_folder_cover = os.path.relpath(artwork, ctx.library_path) if artwork else ""
    if (system.folder_cover_path or "") != new_folder_cover:
        system.folder_cover_path = new_folder_cover
    # Written here rather than as the savepoint closes, so a refused write is
    # told apart like any other step's (see ``_register_system``).
    if session.is_modified(system):
        _db_call(session.flush, f"flush system '{system.name}'", session)
    # This folder exists, so the row is backed by something on disk.
    ctx.seen_system_ids.add(system.id)
    return system


def _rename_system(ctx: _ScanContext, system: GameSystem, name: str) -> None:
    """Give ``system`` the folder-derived ``name``, and its children with it.

    A parent-system shelf writes its name into each edition's ``parent_system``
    once, when the edition is first registered. When the scan later renames the
    shelf - most often to drop a clash suffix once the plain name is free - an
    edition still showing the old name would point at a name nothing has any
    more, so it follows. One the user changed to something else is left alone.
    """
    session = ctx.session
    old_name = system.name
    system.name = name
    _db_call(
        lambda: session.query(GameSystem)
        .filter(GameSystem.parent_id == system.id, GameSystem.parent_system == old_name)
        .update({GameSystem.parent_system: name}, synchronize_session="fetch"),
        f"rename children of system '{old_name}'",
        session,
    )
