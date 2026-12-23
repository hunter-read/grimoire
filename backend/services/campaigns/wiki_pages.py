"""Wiki pages that go with their author's account.

A page outlives the user who wrote it - it sits in someone else's campaign,
and others may have written in it - so deleting an account only clears the
page's author. A page nobody else can read is different: once its author is
gone it is in no one's list, and no one can open, move or delete it. Those are
deleted with the account instead.

So are their history, the versions of their pages saved while only they could
read them, and their pages in the trash that nobody else could read.
"""

from typing import Optional

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from ...events import note_sharing_changes
from ...models import (
    WikiPage,
    WikiPageHidden,
    WikiPageLink,
    WikiPageRevision,
    WikiPageShare,
    WikiTrashedPage,
)
from ...models.wiki_maps import WikiMapFog, WikiMapPin
from .wiki_history import GMS_ALONE, PAST_AUTHORS, delete_revisions, forget_reports, purge


def delete_unreadable_pages(db: Session, user_id: str) -> None:
    """Delete the pages `user_id` wrote that nobody else can read.

    That is an author-only (``gm``) page, and a ``members`` page shared with
    nobody. Their subpages move up to the nearest ancestor that stays, as a
    deleted page's do. Pins to them go with them: they were shown only to
    whoever could read the page. So do their history and the versions of the
    user's other pages saved while only they could read them, and the user's
    trashed pages nobody else could read. Does not commit.
    """
    _forget_private_history(db, user_id)
    shared = select(WikiPageShare.page_id).where(WikiPageShare.user_id != user_id)
    rows = (
        db.query(WikiPage.id, WikiPage.parent_id)
        .filter(
            WikiPage.created_by_id == user_id,
            or_(
                WikiPage.visibility == "gm",
                and_(WikiPage.visibility == "members", WikiPage.id.not_in(shared)),
            ),
        )
        .all()
    )
    if not rows:
        return
    parent_of: dict[str, Optional[str]] = {page_id: parent_id for page_id, parent_id in rows}
    ids = list(parent_of)

    def surviving_parent(page_id: str) -> Optional[str]:
        """The nearest ancestor of `page_id` that is not being deleted."""
        parent = parent_of[page_id]
        seen = {page_id}
        while parent is not None and parent in parent_of and parent not in seen:
            seen.add(parent)
            parent = parent_of[parent]
        return None if parent in parent_of else parent

    for child in db.query(WikiPage).filter(
        WikiPage.parent_id.in_(ids), WikiPage.id.not_in(ids)
    ):
        if child.parent_id is not None:
            child.parent_id = surviving_parent(child.parent_id)
    db.flush()
    # Pages being deleted may nest under each other; clear those links first so
    # the rows can go in any order.
    db.query(WikiPage).filter(WikiPage.id.in_(ids)).update(
        {WikiPage.parent_id: None}, synchronize_session=False
    )
    db.query(WikiMapPin).filter(
        WikiMapPin.page_id.in_(ids) | WikiMapPin.target_page_id.in_(ids)
    ).delete(synchronize_session=False)
    db.query(WikiMapFog).filter(WikiMapFog.page_id.in_(ids)).delete(synchronize_session=False)
    db.query(WikiPageLink).filter(
        WikiPageLink.source_page_id.in_(ids) | WikiPageLink.target_page_id.in_(ids)
    ).delete(synchronize_session=False)
    db.query(WikiPageHidden).filter(WikiPageHidden.page_id.in_(ids)).delete(
        synchronize_session=False
    )
    db.query(WikiPageShare).filter(WikiPageShare.page_id.in_(ids)).delete(
        synchronize_session=False
    )
    delete_revisions(db, ids)
    forget_reports(db, ids)
    db.query(WikiPage).filter(WikiPage.id.in_(ids)).delete(synchronize_session=False)


def _forget_private_history(db: Session, user_id: str) -> None:
    """Delete what of `user_id`'s wiki history only they could read.

    Their trashed pages nobody else could read, and the versions of their
    pages saved while author-only or shared with nobody else: their private
    drafts, which go with them.
    """
    private_trash = [
        row
        for row in db.query(WikiTrashedPage).filter_by(created_by_id=user_id)
        if row.visibility == "gm"
        or (
            row.visibility == "members"
            and not any(share.get("user_id") != user_id for share in row.shares or [])
        )
    ]
    purge(db, private_trash)
    for authored in (
        select(WikiPage.id).where(WikiPage.created_by_id == user_id),
        select(WikiTrashedPage.id).where(WikiTrashedPage.created_by_id == user_id),
    ):
        db.query(WikiPageRevision).filter(
            WikiPageRevision.visibility == "gm", WikiPageRevision.page_id.in_(authored)
        ).delete(synchronize_session=False)
        unshared = [
            revision_id
            for revision_id, audience in db.query(
                WikiPageRevision.id, WikiPageRevision.shared_with
            ).filter(
                WikiPageRevision.visibility == "members", WikiPageRevision.page_id.in_(authored)
            )
            if not set(audience or []) - {user_id}
        ]
        if unshared:
            db.query(WikiPageRevision).filter(WikiPageRevision.id.in_(unshared)).delete(
                synchronize_session=False
            )
    # Those of pages that have passed to somebody else (``leave_gms_notes``).
    for revision in db.query(WikiPageRevision).filter_by(visibility=PAST_AUTHORS):
        if not set(revision.shared_with or []) - {user_id}:
            db.delete(revision)


def leave_gms_notes(db: Session, campaign_id: str, user_id: str, owner_id: str) -> None:
    """Make the pages ``user_id`` wrote for all the GMs the owner's.

    For a GM who stops being one. As their author they would still read and
    edit what the GMs keep there, and could open it to the players. Versions
    from before such a page was shared stay theirs, and those the GMs kept of a
    page that has since been opened up are closed to them. Call it while they are still
    a GM, so that the notes close for them. Does not commit.
    """
    theirs = {"campaign_id": campaign_id, "created_by_id": user_id, "visibility": "gms"}
    pages = db.query(WikiPage).filter_by(**theirs).all()
    trashed = db.query(WikiTrashedPage).filter_by(**theirs).all()
    for page in pages:
        note_sharing_changes(db, page)
        page.created_by_id = owner_id
    for row in trashed:
        row.created_by_id = owner_id
    for page_id in [page.id for page in pages] + [row.id for row in trashed]:
        for revision in db.query(WikiPageRevision).filter(
            WikiPageRevision.page_id == page_id,
            WikiPageRevision.visibility.in_(("gm", "members")),
        ):
            revision.shared_with = sorted({user_id, *(revision.shared_with or [])})
            revision.visibility = PAST_AUTHORS
    _close_gms_versions(db, campaign_id, user_id)


def _close_gms_versions(db: Session, campaign_id: str, user_id: str) -> None:
    """Leave to the campaign's GMs what they kept on pages ``user_id`` still has.

    A page's author reads its every version, so one saved while the page was
    for the GMs would stay open to somebody who no longer is one.
    """
    db.flush()  # So the pages just handed on are not theirs here.
    authored = {
        row[0]
        for model in (WikiPage, WikiTrashedPage)
        for row in db.query(model.id).filter_by(campaign_id=campaign_id, created_by_id=user_id)
    }
    for revision in db.query(WikiPageRevision).filter_by(
        campaign_id=campaign_id, visibility="gms"
    ):
        if revision.page_id in authored:
            revision.visibility = GMS_ALONE


def reassign_revision_audiences(db: Session, source_id: str, target_id: str) -> None:
    """Put `target_id` in place of `source_id` among whom page versions were
    shared with, as a merge does: the list is JSON, out of reach of the merge's
    column updates. Does not commit."""
    moved = [
        (revision_id, sorted({target_id if uid == source_id else uid for uid in audience}))
        for revision_id, audience in db.query(
            WikiPageRevision.id, WikiPageRevision.shared_with
        ).filter(WikiPageRevision.shared_with.isnot(None))
        if source_id in (audience or [])
    ]
    for revision_id, audience in moved:
        db.query(WikiPageRevision).filter_by(id=revision_id).update(
            {WikiPageRevision.shared_with: audience}, synchronize_session=False
        )


def reassign_trashed_pages(db: Session, source_id: str, target_id: str) -> None:
    """Move `source_id`'s places in trashed pages to `target_id`, as a merge does.

    Their shares and pins are kept as JSON, which the merge's column updates
    don't reach: without this the target would lose the share the source held
    once the page was restored. A share both held keeps the wider grant. Does
    not commit.
    """
    for row in db.query(WikiTrashedPage).all():
        shares: dict[str, bool] = {}
        for share in row.shares or []:
            uid = target_id if share.get("user_id") == source_id else share.get("user_id")
            if uid:
                shares[uid] = shares.get(uid, False) or bool(share.get("can_write"))
        new_shares = [{"user_id": uid, "can_write": w} for uid, w in shares.items()]
        if new_shares != (row.shares or []):
            row.shares = new_shares
        for column in ("pins", "inbound_pins"):
            pins = getattr(row, column) or []
            if any(pin.get("created_by_id") == source_id for pin in pins):
                setattr(
                    row,
                    column,
                    [
                        {**pin, "created_by_id": target_id}
                        if pin.get("created_by_id") == source_id
                        else pin
                        for pin in pins
                    ],
                )
