"""A wiki page's earlier versions, and the pages in a campaign's trash.

Saving a page replaces its text, and deleting one removed it for good, so a bad
edit or a wrong delete could only be undone by restoring a whole backup. These
two tables keep what is needed to undo either, one page at a time.

``WikiPageRevision`` is the page as one save left it. A run of saves by the same
person within a few minutes - the editor autosaving as they type - is folded
into one revision, so the history reads as edits rather than keystrokes
(``services/campaigns/wiki_history.py``). A page from before the history existed
gets its first revision, the text it had then, on its next save.

``WikiTrashedPage`` is a deleted page, kept whole - its text, place in the tree,
sharing and pins - so restoring puts it back as it was. Neither table points at
``wiki_pages``: a trashed page's revisions outlive its row, and come back with
it. Both go with their campaign.
"""
import datetime
from typing import Any, Optional

from sqlalchemy import DateTime, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column, validates

from .base import Base, _utcnow, _uuid
from .campaigns import newlines_normalized


class WikiPageRevision(Base):
    """A wiki page's title and text as one save, or one run of saves, left it."""

    __tablename__ = "wiki_page_revisions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    campaign_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Not a foreign key: the revisions of a page in the trash are kept with it.
    page_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    # As stored, ||GM secrets|| included; they are stripped for anyone else on
    # the way out, as a page's own body is.
    body: Mapped[Optional[str]] = mapped_column(Text, default="")
    _normalize_body = validates("body")(newlines_normalized)
    # The page's visibility when this was saved. A version saved while the page
    # was its author's alone stays theirs once the page is shared. `past` once the
    # page has passed to somebody else (PAST_AUTHORS): then `shared_with` alone says who.
    # `past_gms` is one only the campaign's GMs read, the author included only
    # while they are one (GMS_ALONE).
    visibility: Mapped[Optional[str]] = mapped_column(String(20), default="gm")
    # Whom the page was shared with when this was saved, as user ids, for a
    # page at `members` visibility; null otherwise. Such a version stays with
    # them and the page's author once the page is opened up or shared with
    # others. A `members` version saved before this was kept has none, and is
    # the author's alone.
    shared_with: Mapped[Optional[list[Any]]] = mapped_column(
        JSON(none_as_null=True), nullable=True
    )
    # Who saved it. Null for a page's text from before its history was kept,
    # and once the person's account is gone.
    edited_by_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=True
    )
    # The first and the last save folded into this revision.
    created_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, default=_utcnow)


class WikiTrashedPage(Base):
    """A deleted wiki page, kept so it can be restored, until it is purged.

    ``id`` is the page's own id, so links pinned to it and its revisions find
    it again once it is restored.
    """

    __tablename__ = "wiki_trashed_pages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    campaign_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    body: Mapped[Optional[str]] = mapped_column(Text, default="")
    _normalize_body = validates("body")(newlines_normalized)
    visibility: Mapped[Optional[str]] = mapped_column(String(20), default="gm")
    page_type: Mapped[Optional[str]] = mapped_column(String(20), default="note")
    session_date: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    # Where it sat. Not a foreign key: the parent may be deleted in turn, and
    # then the page is restored at the top level.
    parent_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    icon: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    icon_color: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    sort_order: Mapped[Optional[int]] = mapped_column(Integer, default=0)
    map_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    map_file_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_by_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=True
    )
    page_created_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, nullable=True)
    # Who it was shared with: [{"user_id": ..., "can_write": ...}].
    shares: Mapped[Optional[list[Any]]] = mapped_column(JSON, default=list)
    # A map page's own pins, each as its columns.
    pins: Mapped[Optional[list[Any]]] = mapped_column(JSON, default=list)
    # What of its map had been revealed, as its columns; null without any fog.
    fog: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    # Pins on other maps that linked here, as they were before the delete
    # unlinked or removed them, each with an "outcome" of "unlinked" or
    # "removed" saying which.
    inbound_pins: Mapped[Optional[list[Any]]] = mapped_column(JSON, default=list)
    deleted_by_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=True
    )
    deleted_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, default=_utcnow)
