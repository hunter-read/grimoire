"""Response schemas for a wiki page's history and the wiki's trash
(``wiki_history.py`` and ``wiki_trash.py``)."""

from typing import Optional

from pydantic import BaseModel


class WikiRevisionSummaryOut(BaseModel):
    """One version in a page's history, without its text."""

    id: str
    title: str
    # Null for the text a page had before its history was kept, and once the
    # editor's account is gone.
    edited_by_id: Optional[str] = None
    edited_by_name: Optional[str] = None
    # The first and the last save folded into this version.
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
    # Whether this is the page as it stands now.
    is_current: bool


class WikiHistoryOut(BaseModel):
    """``list_history`` - a page's versions, newest first."""

    page_id: str
    # Whether this user may restore a version (write access, campaign open).
    can_restore: bool
    revisions: list[WikiRevisionSummaryOut]


class WikiRevisionOut(BaseModel):
    """``get_revision`` - one version of a page with its text."""

    id: str
    page_id: str
    title: str
    # Without the GM's ||secrets|| for anyone but the GM.
    body: str
    edited_by_id: Optional[str] = None
    edited_by_name: Optional[str] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


class WikiTrashItemOut(BaseModel):
    """One page in the wiki's trash."""

    id: str
    title: str
    page_type: Optional[str] = None
    visibility: Optional[str] = None
    icon: Optional[str] = None
    icon_color: Optional[str] = None
    # Null once the account is gone.
    created_by_name: Optional[str] = None
    deleted_by_name: Optional[str] = None
    deleted_at: Optional[str] = None
    # When it is purged for good.
    expires_at: Optional[str] = None
    can_restore: bool
    can_purge: bool
