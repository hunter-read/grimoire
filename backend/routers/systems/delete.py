"""Deleting a game system that holds nothing (issue #1017).

The scanner removes a system row once its folder is gone, but only when nobody
adapted it: a row with a description, a cover or a custom name stays, with
0 books, so a user's work is never thrown away on a scan's say-so. Moving or
renaming system folders therefore leaves one such row per edited system, and
until now nothing could remove it. This is the user's own say-so.

Only an empty system goes. Its books would go with it (``GameSystem.books``
cascades), so one still holding a present book is refused, as is a container
with systems inside it and a system a campaign is played in. Books the scanner
has marked missing do go with it: their files are gone already.
"""
from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session

from ...auth import CurrentUser, require_gm_or_admin
from ...codex import collection as codex_collection
from ...config import get_db, logger
from ...models import Book, BookFolder, Campaign, GameSystem, Pin, UserAccessGrant
from ...services.library_fs import references
from ...services.systems import get_visible_system
from .covers import _remove_existing


def _blocker(db: Session, system: GameSystem) -> str:
    """Why ``system`` cannot be deleted, or "" when it can."""
    books = (
        db.query(Book.id)
        .filter(Book.game_system_id == system.id, Book.is_missing.isnot(True))
        .count()
    )
    if books:
        return f"'{system.name}' still holds {books} book(s). Move or delete them first."
    children = db.query(GameSystem.id).filter(GameSystem.parent_id == system.id).count()
    if children:
        return (
            f"'{system.name}' holds {children} other system(s). "
            "Move or delete them first."
        )
    campaigns = db.query(Campaign.id).filter(Campaign.system_id == system.id).count()
    if campaigns:
        return (
            f"{campaigns} campaign(s) are played in '{system.name}'. "
            "Change their system first."
        )
    return ""


def delete_system(
    system_id: str,
    current_user: CurrentUser = Depends(require_gm_or_admin),
    db: Session = Depends(get_db),
):
    """Delete an empty system, with its metadata, cover, tags and links."""
    system = get_visible_system(db, system_id, current_user)
    blocker = _blocker(db, system)
    if blocker:
        raise HTTPException(409, blocker)

    name = system.name
    codex_before = {system.id: system.codex_id}
    # Missing books cascade with the system: collect what points at them first.
    references.purge_system_references(db, system.id)
    # Soft references the cascade does not reach: folder tag rows are keyed by
    # ``{system_id}/…`` paths, and access grants and pins by a bare id.
    db.query(BookFolder).filter(BookFolder.path.startswith(f"{system.id}/")).delete(
        synchronize_session=False
    )
    db.query(UserAccessGrant).filter(
        UserAccessGrant.scope_type == "system", UserAccessGrant.scope_id == system.id
    ).delete(synchronize_session=False)
    db.query(Pin).filter(Pin.collection == "systems", Pin.target == system.id).delete(
        synchronize_session=False
    )
    db.delete(system)
    db.commit()
    _remove_existing(system_id)
    logger.info("Deleted the empty system '%s' (%s)", name, system_id)
    codex_collection.push_link_changes(db, "system", codex_before)
    return {"status": "deleted"}
