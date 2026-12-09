"""Wiki pages that go with their author's account.

A page outlives the user who wrote it - it sits in someone else's campaign,
and others may have written in it - so deleting an account only clears the
page's author. A page nobody else can read is different: once its author is
gone it is in no one's list, and no one can open, move or delete it. Those are
deleted with the account instead.
"""

from typing import Optional

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from ...models import WikiPage, WikiPageHidden, WikiPageLink, WikiPageShare
from ...models.wiki_maps import WikiMapPin


def delete_unreadable_pages(db: Session, user_id: str) -> None:
    """Delete the pages `user_id` wrote that nobody else can read.

    That is an author-only (``gm``) page, and a ``members`` page shared with
    nobody. Their subpages move up to the nearest ancestor that stays, as a
    deleted page's do. Pins to them go with them: they were shown only to
    whoever could read the page. Does not commit.
    """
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
    db.query(WikiPageLink).filter(
        WikiPageLink.source_page_id.in_(ids) | WikiPageLink.target_page_id.in_(ids)
    ).delete(synchronize_session=False)
    db.query(WikiPageHidden).filter(WikiPageHidden.page_id.in_(ids)).delete(
        synchronize_session=False
    )
    db.query(WikiPageShare).filter(WikiPageShare.page_id.in_(ids)).delete(
        synchronize_session=False
    )
    db.query(WikiPage).filter(WikiPage.id.in_(ids)).delete(synchronize_session=False)
