"""A wiki page's history: its earlier versions, and restoring one.

Every save that changes a page's title or text is kept as a revision
(``services/campaigns/wiki_history.py``), so a bad edit, or one person's save
over another's, can be read back and undone.

History follows the page's own rules. Whoever can read the page can read its
history, with the GM's ||secrets|| stripped for anyone but the GM, as on the
page itself. A version saved while the page was its author's alone stays
theirs - drafts written before a page was shared are not shared with it - and
one saved while it was shared with named members stays with them.
Restoring is a save, so it needs write access, and it is recorded as a new
revision that can be undone in turn.
"""

from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session

from ...auth import CurrentUser, get_current_user
from ...config import get_db
from ...models import User, WikiPage, WikiPageRevision
from ...models.base import utc_iso
from ...services.campaigns.wiki_history import page_revisions
from ._helpers import get_campaign_or_404, strip_gm_secrets, user_has_campaign_access
from ._schemas import WikiPageUpdate
from ._wiki_helpers import acts_as_author, can_edit_page, can_view_page
from .wiki import apply_page_update


def _readable_page(db: Session, campaign, page_id: str, user: CurrentUser) -> WikiPage:
    page = db.query(WikiPage).filter_by(id=page_id, campaign_id=campaign.id).first()
    if not page:
        raise HTTPException(404, "Page not found")
    if not can_view_page(page, campaign, user, db):
        raise HTTPException(403, "Not authorised to view this page")
    return page


def _revision_visible(revision: WikiPageRevision, page: WikiPage, campaign, user: CurrentUser) -> bool:
    """Whether ``user``, who can read ``page``, may read this version of it.

    A version saved while the page was author-only is its author's alone. One
    saved while it was shared with named members is theirs and the author's -
    not the campaign owner's standing in for an author who is gone, since it
    was never shared with them. One from before those names were kept is the
    author's alone.
    """
    if revision.visibility == "gm":
        return acts_as_author(page, campaign, user)
    if revision.visibility == "members":
        return page.created_by_id == user.id or user.id in (revision.shared_with or [])
    return True


def _revision_or_404(
    db: Session, campaign, page: WikiPage, revision_id: str, user: CurrentUser
) -> WikiPageRevision:
    revision = db.query(WikiPageRevision).filter_by(id=revision_id, page_id=page.id).first()
    if revision is None or not _revision_visible(revision, page, campaign, user):
        raise HTTPException(404, "Version not found")
    return revision


def _editor_names(db: Session, revisions: list) -> dict[str, str]:
    ids = {r.edited_by_id for r in revisions if r.edited_by_id}
    if not ids:
        return {}
    return {u.id: u.display_name or u.username for u in db.query(User).filter(User.id.in_(ids))}


def list_history(
    campaign_id: str,
    page_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """A page's versions this user may read, newest first."""
    c = get_campaign_or_404(db, campaign_id)
    page = _readable_page(db, c, page_id, current_user)
    revisions = [
        r for r in page_revisions(db, page.id) if _revision_visible(r, page, c, current_user)
    ]
    names = _editor_names(db, revisions)
    current_body = page.body or ""
    return {
        "page_id": page.id,
        # A restore is a save, refused on an archived or locked campaign by the
        # save itself; this only says whether to offer it.
        "can_restore": (
            can_edit_page(page, c, current_user, db)
            and not c.is_archived
            and user_has_campaign_access(db, c.owner_id)
        ),
        "revisions": [
            {
                "id": r.id,
                "title": r.title,
                "edited_by_id": r.edited_by_id,
                "edited_by_name": names.get(r.edited_by_id or ""),
                "created_at": utc_iso(r.created_at),
                "updated_at": utc_iso(r.updated_at),
                # Only the newest can be the page as it stands.
                "is_current": i == 0 and r.title == page.title and (r.body or "") == current_body,
            }
            for i, r in enumerate(revisions)
        ],
    }


def get_revision(
    campaign_id: str,
    page_id: str,
    revision_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """One version of a page, its text read as the page's own is."""
    c = get_campaign_or_404(db, campaign_id)
    page = _readable_page(db, c, page_id, current_user)
    revision = _revision_or_404(db, c, page, revision_id, current_user)
    names = _editor_names(db, [revision])
    is_gm = c.owner_id == current_user.id
    return {
        "id": revision.id,
        "page_id": page.id,
        "title": revision.title,
        "body": (revision.body or "") if is_gm else strip_gm_secrets(revision.body or ""),
        "edited_by_id": revision.edited_by_id,
        "edited_by_name": names.get(revision.edited_by_id or ""),
        "created_at": utc_iso(revision.created_at),
        "updated_at": utc_iso(revision.updated_at),
    }


def restore_revision(
    campaign_id: str,
    page_id: str,
    revision_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Save a page's title and text back to one of its versions.

    A save like any other, made with the version's text as this user reads it:
    the GM restores the version exactly, and anyone else restores the text they
    can see, with the GM's current secrets woven back in as on their own saves,
    so a player's restore cannot drop or bring back a secret they never saw.
    """
    c = get_campaign_or_404(db, campaign_id)
    page = _readable_page(db, c, page_id, current_user)
    revision = _revision_or_404(db, c, page, revision_id, current_user)
    is_gm = c.owner_id == current_user.id
    body = (revision.body or "") if is_gm else strip_gm_secrets(revision.body or "")
    return apply_page_update(
        campaign_id,
        page_id,
        WikiPageUpdate(title=revision.title, body=body, base_body=None),
        current_user,
        db,
        coalesce=False,
    )
