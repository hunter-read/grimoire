"""Folding an old ``shared-library`` child system into its container.

Before ``shared-library/`` was reserved as a container's own shelf (issue #446)
the folder scanned as a child system like any other. The scan now re-homes its
books onto the container row and the emptied row is pruned. What an admin set on
that old row has to follow the books: its access level, the grants that opened
it to particular users, and its explicit-content flag.
"""
import logging
import os
from pathlib import Path
from typing import Optional

from ._context import _ScanContext
from .systems import _SystemFolder, _resolve_system_folder
from ..models import Book, FolderAccessRule, GameSystem, UserAccessGrant
from ..models.access import RESTRICTED_LEVELS, SCOPE_SYSTEM, most_restrictive, rank

logger = logging.getLogger("grimoire.indexer")


def _old_system(
    ctx: _ScanContext, container: GameSystem, shared_dir: Path, container_folder: _SystemFolder
) -> Optional[GameSystem]:
    """The child system an earlier release made for ``shared_dir``, if it has books."""
    pair = _resolve_system_folder(shared_dir, parent=container_folder).pair
    session = ctx.session
    old: Optional[GameSystem] = None
    for slug in dict.fromkeys((pair.slug, pair.legacy)):
        old = session.query(GameSystem).filter_by(slug=slug, parent_id=container.id).first()
        if old is not None:
            break
    if old is None:
        return None
    # Once its books have moved there is nothing left to carry, so a row kept
    # for its description or a campaign does not re-apply its level every scan.
    if session.query(Book.id).filter(Book.game_system_id == old.id).first() is None:
        return None
    return old


def _keep_level(ctx: _ScanContext, old: GameSystem, shared_dir: Path) -> None:
    """Hold the shelf's books to ``old``'s level with a folder rule on the shelf."""
    level = old.access_level or ""
    if level not in RESTRICTED_LEVELS:
        return
    rel = os.path.relpath(shared_dir, ctx.library_path).replace(os.sep, "/")
    session = ctx.session
    rule = session.query(FolderAccessRule).filter_by(path=rel).first()
    if rule is None:
        session.add(FolderAccessRule(path=rel, level=level))
    else:
        rule.level = most_restrictive(rule.level, level)
    logger.info(
        f"System '{old.name}' is now its container's shared shelf: "
        f"its access level ({level}) is kept as a folder restriction on '{rel}'"
    )


def _keep_explicit(ctx: _ScanContext, old: GameSystem) -> None:
    """Mark ``old``'s books explicit when it was, so they stay hidden on the shelf.

    The flag hid them through their system. The container need not carry it, so
    each book carries it itself; the scan never clears a book's own flag.
    """
    if not old.is_explicit:
        return
    moved = (
        ctx.session.query(Book)
        .filter(Book.game_system_id == old.id, Book.is_explicit.isnot(True))
        .update({"is_explicit": True}, synchronize_session=False)
    )
    if moved:
        logger.info(f"Marked {moved} book(s) from '{old.name}' as explicit")


def _move_grants(ctx: _ScanContext, old: GameSystem, container: GameSystem) -> None:
    """Re-point ``old``'s system grants at ``container``, which now holds its books."""
    session = ctx.session
    held = {
        g.user_id: g
        for g in session.query(UserAccessGrant).filter_by(
            scope_type=SCOPE_SYSTEM, scope_id=container.id
        )
    }
    grants = (
        session.query(UserAccessGrant).filter_by(scope_type=SCOPE_SYSTEM, scope_id=old.id).all()
    )
    for grant in grants:
        keeper = held.get(grant.user_id)
        if keeper is None:
            grant.scope_id = container.id
            held[grant.user_id] = grant
            continue
        # A user granted on both keeps the grant that reaches more.
        if rank(grant.level) > rank(keeper.level):
            keeper.level = grant.level
        session.delete(grant)
    if grants:
        logger.info(
            f"Moved {len(grants)} access grant(s) from '{old.name}' to '{container.name}'"
        )


def carry_old_system_access(
    ctx: _ScanContext, container: GameSystem, shared_dir: Path, container_folder: _SystemFolder
) -> None:
    """Carry an old shared-library system's access settings onto the shelf.

    Called before the shelf's books are re-homed, and flushed with them: the
    rule is in place by the time a book stops answering to the old row.
    """
    old = _old_system(ctx, container, shared_dir, container_folder)
    if old is None:
        return
    _keep_level(ctx, old, shared_dir)
    _keep_explicit(ctx, old)
    _move_grants(ctx, old, container)
    ctx.session.flush()
