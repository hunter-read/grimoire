"""A wiki page's history: its earlier versions, and restoring one.

Every save that changes a page's title or text is kept as a revision
(``services/campaigns/wiki_history.py``), so a bad edit, or one person's save
over another's, can be read back and undone.

History follows the page's own rules. Whoever can read the page can read its
history, with only the ||secrets|| that are theirs to read, as on the page
itself. A version saved while the page was its author's alone stays
theirs - drafts written before a page was shared are not shared with it - and
one saved while it was shared with named members, or with the campaign's GMs,
stays with them.
Restoring is a save, so it needs write access, and it is recorded as a new
revision that can be undone in turn.
"""

from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session

from ...auth import CurrentUser, get_current_user
from ...config import get_db
from ...models import User, WikiPage, WikiPageRevision
from ...models.base import utc_iso
from ...services.campaigns.wiki_history import GMS_ALONE, PAST_AUTHORS, page_revisions
from ._helpers import campaign_secrets, get_campaign_or_404, is_gm, user_has_campaign_access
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


def _revision_visible(
    revision: WikiPageRevision, page: WikiPage, user: CurrentUser, *, runs_it: bool
) -> bool:
    """Whether ``user``, who can read ``page``, may read this version of it.

    A version saved while the page was author-only is its author's alone, and
    one saved while it was for the GMs is theirs (``runs_it``) as well. One
    saved while it was shared with named members is theirs and the author's;
    one from before those names were kept is the author's alone. Either stays
    with them when the page passes to the owner (``PAST_AUTHORS``). Whoever acts
    as the author (``acts_as_author``) counts as the author.
    """
    if revision.visibility == "group":
        return True
    if revision.visibility == PAST_AUTHORS:
        return user.id in (revision.shared_with or [])
    if revision.visibility == GMS_ALONE:
        return runs_it
    if acts_as_author(page, user, runs_it=runs_it):
        return True
    if revision.visibility == "members":
        return user.id in (revision.shared_with or [])
    return revision.visibility == "gms" and runs_it


def _revision_or_404(
    db: Session, campaign, page: WikiPage, revision_id: str, user: CurrentUser
) -> WikiPageRevision:
    revision = db.query(WikiPageRevision).filter_by(id=revision_id, page_id=page.id).first()
    if revision is None or not _revision_visible(
        revision, page, user, runs_it=is_gm(db, campaign, user.id)
    ):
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
    runs_it = is_gm(db, c, current_user.id)
    revisions = [
        r
        for r in page_revisions(db, page.id)
        if _revision_visible(r, page, current_user, runs_it=runs_it)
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
    return {
        "id": revision.id,
        "page_id": page.id,
        "title": revision.title,
        "body": campaign_secrets(db, c).read(revision.body, current_user.id),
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
    the page's current secrets that aren't theirs are woven back in as on their
    own saves, so a restore cannot drop or bring back a secret they never saw.
    """
    c = get_campaign_or_404(db, campaign_id)
    page = _readable_page(db, c, page_id, current_user)
    revision = _revision_or_404(db, c, page, revision_id, current_user)
    body = campaign_secrets(db, c).read(revision.body, current_user.id)
    return apply_page_update(
        campaign_id,
        page_id,
        WikiPageUpdate(title=revision.title, body=body, base_body=None),
        current_user,
        db,
        coalesce=False,
    )
