"""Deleting a game system that holds nothing (issue #1017).

The scanner removes a system row once its folder is gone, but only when nobody
adapted it: a row with a description, a cover or a custom name stays, with
0 books, so a user's work is never thrown away on a scan's say-so. Moving or
renaming system folders therefore leaves one such row per edited system, and
until now nothing could remove it. This is the user's own say-so.

Only an empty system goes. Its books would go with it (``GameSystem.books``
cascades), so one still holding a present book is refused, as is one with books
linked onto its shelf from another system (the links cascade too), a container
with systems inside it and a system a campaign is played in. Books the scanner
has marked missing do go with it: their files are gone already.

A missing book keeps its access level and explicit flag for when its file comes
back, and a returning file whose row was deleted starts afresh, with neither;
a system's level goes the same way, for the books and gallery items that
inherit it. Only an admin, who can set those again, may therefore delete a
restricted system, or one whose missing books carry a level or flag of their
own; and nobody may let go of a missing book they cannot see.

The reasons given carry no counts: they would count books, systems and
campaigns the caller cannot see.
"""
from fastapi import Depends, HTTPException
from sqlalchemy import or_
from sqlalchemy.orm import Session

from ...auth import CurrentUser, require_gm_or_admin
from ...codex import collection as codex_collection
from ...config import get_db, logger
from ...models import Book, BookFolder, Campaign, GameSystem, Pin, UserAccessGrant
from ...models.access import RESTRICTED_LEVELS
from ...services import access_control, book_links, variants
from ...services.library_fs import references
from ...services.systems import get_visible_system, system_browsable
from .covers import _remove_existing


def _blocker(db: Session, system: GameSystem, user: CurrentUser) -> str:
    """Why ``system`` cannot be deleted by ``user``, or "" when it can."""
    books = db.query(Book.id).filter(Book.game_system_id == system.id)
    if books.filter(Book.is_missing.isnot(True)).first():
        return f"'{system.name}' still holds books. Move or delete them first."
    # A book linked onto the shelf from another system: the link would go with
    # the shelf, whether or not the caller can see the book. A link from the
    # system to its own book (a move can leave one) adds nothing to the shelf.
    if db.query(Book.id).filter(book_links.is_linked_here(system.id)).first():
        return f"'{system.name}' still holds books. Move or delete them first."
    missing = books.filter(Book.is_missing.is_(True))
    seen = access_control.visible_books(db, missing, access_control.load_user(db, user))
    if missing.count() != seen.count():
        return f"'{system.name}' still holds books. Move or delete them first."
    if user.role != "admin":
        if system.access_level in RESTRICTED_LEVELS:
            return f"'{system.name}' is restricted, so only an admin can delete it."
        marked = or_(Book.access_level.in_(RESTRICTED_LEVELS), Book.is_explicit.is_(True))
        if missing.filter(marked).first():
            return (
                f"'{system.name}' holds missing books with their own access settings, "
                "so only an admin can delete it."
            )
    if db.query(GameSystem.id).filter(GameSystem.parent_id == system.id).first():
        return f"'{system.name}' holds other systems. Move or delete them first."
    if db.query(Campaign.id).filter(Campaign.system_id == system.id).first():
        return f"Campaigns are played in '{system.name}'. Change their system first."
    return ""


def delete_system(
    system_id: str,
    current_user: CurrentUser = Depends(require_gm_or_admin),
    db: Session = Depends(get_db),
):
    """Delete an empty system, with its metadata, cover, tags and links."""
    system = get_visible_system(db, system_id, current_user)
    if not system_browsable(db, system, current_user):
        # Hidden by the editor's explicit-content setting: as unknown here as
        # it is on the system's own page.
        raise HTTPException(404, "System not found")
    blocker = _blocker(db, system, current_user)
    if blocker:
        raise HTTPException(409, blocker)

    name = system.name
    codex_before = {system.id: system.codex_id}
    # Missing books cascade with the system: collect what points at them first.
    # A variant filed in another system is a real file, so it is promoted to
    # stand on its own rather than left pointing at a deleted parent.
    for (book_id,) in db.query(Book.id).filter(Book.game_system_id == system.id):
        variants.unlink_children(db, Book, book_id)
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
