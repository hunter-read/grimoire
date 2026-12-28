"""Keeping a wiki page's earlier versions, and the trash its deletes go to.

The storage half of page history and the trash: recording a save as a revision,
reading a page's revisions back, and clearing out what has expired. Deciding
who may see or restore any of it is the campaigns router's, beside the rest of
the wiki's access rules. See ``models/wiki_history.py`` for the tables.
"""
import datetime
from typing import Optional

from sqlalchemy.orm import Session

from ...clock import to_naive_utc, utcnow_naive
from ...models import (
    GameSessionReport,
    WikiPage,
    WikiPageRevision,
    WikiPageShare,
    WikiTrashedPage,
)

# Saves by one person within this long of the first fold into one revision: an
# editor that autosaves as they type would otherwise leave one per keystroke.
# Measured from the revision's first save, so steady typing still starts a new
# one every so often rather than folding an hour into one.
COALESCE_WINDOW = datetime.timedelta(minutes=10)

# The most revisions kept for a page. The oldest go first.
MAX_REVISIONS_PER_PAGE = 200

# The ``visibility`` of a version its author alone, or they and the people named,
# could read, once the page has passed to somebody else. It stays with exactly
# those in ``shared_with``, and is no more the new author's to read than before.
PAST_AUTHORS = "past"

# The ``visibility`` of a version the campaign's GMs kept on a page whose author
# has stopped being one: whoever is a GM reads it, and the author only if they are.
GMS_ALONE = "past_gms"

# How long a deleted page stays in the trash before it is purged for good.
TRASH_DAYS = 30


def _stored(value: Optional[datetime.datetime]) -> Optional[datetime.datetime]:
    """A stored datetime as naive UTC, whichever form the database handed back."""
    return to_naive_utc(value) if value is not None else None


def page_revisions(db: Session, page_id: str) -> list[WikiPageRevision]:
    """A page's revisions, newest first."""
    return (
        db.query(WikiPageRevision)
        .filter_by(page_id=page_id)
        .order_by(WikiPageRevision.created_at.desc(), WikiPageRevision.id.desc())
        .all()
    )


def page_audience(db: Session, page: WikiPage) -> Optional[list[str]]:
    """Whom ``page`` is shared with, as sorted user ids, if it is at ``members``
    visibility; None at any other. What a revision keeps as ``shared_with``."""
    if page.visibility != "members":
        return None
    return sorted(
        row[0] for row in db.query(WikiPageShare.user_id).filter_by(page_id=page.id)
    )


def record_revision(
    db: Session,
    page: WikiPage,
    user_id: Optional[str],
    *,
    before: Optional[dict] = None,
    coalesce: bool = True,
) -> None:
    """Record ``page``'s title and body, as ``user_id`` just saved them.

    ``before`` is the page as it was before this save - its ``title``, ``body``,
    ``visibility``, ``shared_with`` (``page_audience``) and ``saved_at``. When
    no revision holds that text, it is kept as one of its own, by nobody in
    particular, so the save just made can be undone: a page from before history
    was kept (unless it was empty, as a stub a `[[link]]` made is), and a page
    whose text something other than a save changed, such as a rename rewriting
    the links to it. Leave it out for a page that did not exist before.

    With ``coalesce``, a save by the person who made the newest revision, at
    the same visibility and shared with the same people, and within
    ``COALESCE_WINDOW`` of its first save,
    replaces that revision's text rather than adding one. A restore passes
    ``coalesce=False``, so it can be undone in turn. Does not commit.
    """
    now = utcnow_naive()
    newest = (
        db.query(WikiPageRevision)
        .filter_by(page_id=page.id)
        .order_by(WikiPageRevision.created_at.desc(), WikiPageRevision.id.desc())
        .first()
    )
    if before is not None:
        title = before.get("title") or ""
        body = before.get("body") or ""
        unkept = (
            bool(body.strip())
            if newest is None
            else (newest.title, newest.body or "") != (title, body)
        )
        if unkept:
            saved_at = _stored(before.get("saved_at")) or now
            if newest is not None:
                # After the revision it follows, whatever the page's clock said.
                saved_at = max(saved_at, _stored(newest.created_at) or saved_at)
            db.add(
                WikiPageRevision(
                    campaign_id=page.campaign_id,
                    page_id=page.id,
                    title=title,
                    body=body,
                    visibility=before.get("visibility") or "gm",
                    shared_with=before.get("shared_with"),
                    edited_by_id=None,
                    created_at=saved_at,
                    updated_at=saved_at,
                )
            )
            # The save that follows is a revision of its own, never folded
            # into one from before this text.
            newest = None
    audience = page_audience(db, page)
    if (
        coalesce
        and newest is not None
        and user_id is not None
        and newest.edited_by_id == user_id
        and newest.visibility == page.visibility
        and newest.shared_with == audience
        and now - (_stored(newest.created_at) or now) < COALESCE_WINDOW
    ):
        newest.title = page.title
        newest.body = page.body or ""
        newest.updated_at = now
        return
    db.add(
        WikiPageRevision(
            campaign_id=page.campaign_id,
            page_id=page.id,
            title=page.title,
            body=page.body or "",
            visibility=page.visibility or "gm",
            shared_with=audience,
            edited_by_id=user_id,
            created_at=now,
            updated_at=now,
        )
    )
    db.flush()
    _prune(db, page.id)


def _prune(db: Session, page_id: str) -> None:
    """Drop a page's oldest revisions past ``MAX_REVISIONS_PER_PAGE``."""
    stale = [
        row[0]
        for row in db.query(WikiPageRevision.id)
        .filter_by(page_id=page_id)
        .order_by(WikiPageRevision.created_at.desc(), WikiPageRevision.id.desc())
        .offset(MAX_REVISIONS_PER_PAGE)
        .all()
    ]
    if stale:
        db.query(WikiPageRevision).filter(WikiPageRevision.id.in_(stale)).delete(
            synchronize_session=False
        )


def delete_revisions(db: Session, page_ids: list[str]) -> None:
    """Delete every revision of these pages. Does not commit."""
    if page_ids:
        db.query(WikiPageRevision).filter(WikiPageRevision.page_id.in_(page_ids)).delete(
            synchronize_session=False
        )


def trash_expires_at(row: WikiTrashedPage) -> datetime.datetime:
    """When a trashed page is purged, as naive UTC."""
    return (_stored(row.deleted_at) or utcnow_naive()) + datetime.timedelta(days=TRASH_DAYS)


def forget_reports(db: Session, page_ids: list[str]) -> None:
    """Drop the links from game sessions to pages that are gone for good. Does not commit."""
    if page_ids:
        db.query(GameSessionReport).filter(GameSessionReport.page_id.in_(page_ids)).delete(
            synchronize_session=False
        )


def purge(db: Session, rows: list[WikiTrashedPage]) -> None:
    """Delete trashed pages for good, with their revisions. Does not commit."""
    ids = [row.id for row in rows]
    delete_revisions(db, ids)
    forget_reports(db, ids)
    for row in rows:
        db.delete(row)


def trash_expired(row: WikiTrashedPage) -> bool:
    """Whether a trashed page is past its time, purged yet or not."""
    return trash_expires_at(row) < utcnow_naive()


def purge_expired_trash(db: Session) -> int:
    """Purge every campaign's trashed pages older than ``TRASH_DAYS``, and commit.

    Run daily (``session_purger``), so reading the trash writes nothing; until
    it has run, an expired page is left out of the trash by ``trash_expired``.
    Returns how many went.
    """
    cutoff = utcnow_naive() - datetime.timedelta(days=TRASH_DAYS)
    rows = db.query(WikiTrashedPage).filter(WikiTrashedPage.deleted_at < cutoff).all()
    if rows:
        purge(db, rows)
        db.commit()
    return len(rows)
