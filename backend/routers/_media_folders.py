"""Setting the tags of a gallery's folders, shared by maps, tokens, audio and models.

A folder record is a path and its tags. Only a folder the gallery has gets one:
a record under any other path would be listed and searched forever and never
name anything.
"""
from typing import Any, Iterable, Protocol

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..auth import CurrentUser
from ..services import access_control, tag_service


class FolderTags(Protocol):
    """One folder and its new tags, from either folder-tag body."""

    path: str
    tags: Any


def set_folder_tags(
    db: Session,
    user: CurrentUser,
    resource_type: str,
    folder_model: type,
    entries: Iterable[FolderTags],
) -> list[dict[str, Any]]:
    """Set each folder's tags and commit, or change nothing when one isn't there (404)."""
    visible = tag_service.FolderResolver(db, access_control.load_user(db, user))
    # Each reads the gallery's folders once, however many entries ask, and this one
    # only if an entry needs it.
    everything = tag_service.FolderResolver(db) if visible.user is not None else visible
    saved = []
    for entry in entries:
        if not _exists(db, visible, everything, resource_type, folder_model, entry.path):
            db.rollback()
            raise HTTPException(404, f"Folder not found: {entry.path[:200]}")
        # Registers catalog rows (display casing lives there) and stores internal
        # keys on the folder, so a tags.json rescan can't revert user edits.
        internals = tag_service.upsert_folder_tags(
            db, folder_model, entry.path, entry.tags, category=resource_type
        )
        saved.append({"path": entry.path, "tags": internals})
    db.commit()
    return saved


def _exists(
    db: Session,
    visible: tag_service.FolderResolver,
    everything: tag_service.FolderResolver,
    resource_type: str,
    folder_model: Any,
    path: str,
) -> bool:
    """Whether ``path`` is a folder of the gallery, as the gallery spells it.

    One whose files are all gone still counts while it has a record, so that its
    tags can be cleared; one whose files the user may not see does not.
    """
    if path in visible.gallery_folders(resource_type):
        return True
    recorded = db.query(folder_model.id).filter_by(path=path).first()
    return recorded is not None and path not in everything.gallery_folders(resource_type)
