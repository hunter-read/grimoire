"""The campaign wiki's trash: deleted pages, kept so they can be restored.

Deleting a page moves it here whole - its text, where it sat in the tree, who
it was shared with, a map page's pins, and what became of the pins on other
maps that linked to it - and restoring puts it back under its own id, so links
pinned to it and its history find it again. It stays ``TRASH_DAYS`` days, then
is purged by a daily job (``services/campaigns/wiki_history.py``).

The trash follows the wiki's rules: a trashed page is listed to whoever could
read it, and restored or deleted for good by whoever could delete it - its
author, or a GM for a page whose author is gone or an empty
stub. Whoever deleted it may also restore it.
"""

from typing import Any, Optional

from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session

from ...auth import CurrentUser, get_current_user
from ...clock import utcnow_naive
from ...config import get_db
from ...models import User, WikiMapFog, WikiPage, WikiPageShare, WikiTrashedPage
from ...models.base import utc_iso
from ...models.wiki_maps import WikiMapPin
from ...services.campaigns.wiki_history import purge, trash_expired, trash_expires_at
from ...services.sql_like import icontains
from ...text.wikilinks import slugify
from ._helpers import (
    assert_not_archived,
    assert_not_locked,
    can_view,
    get_campaign_or_404,
    is_gm,
    runs_now,
)
from ._wiki_fog import fog_columns
from ._wiki_helpers import (
    _ensure_unique_slug,
    _page_summary,
    _rebuild_link_rows,
    can_delete_page,
    can_edit_page,
    page_visible,
)
from ._wiki_maps import release_pins_to

# The pin columns a trashed page keeps, for its own pins and those linking it.
_PIN_FIELDS = (
    "id",
    "page_id",
    "x",
    "y",
    "target_page_id",
    "label",
    "icon",
    "icon_color",
    "visibility",
    "sort_order",
    "created_by_id",
)


def _pin_columns(pin: WikiMapPin) -> dict[str, Any]:
    return {field: getattr(pin, field) for field in _PIN_FIELDS}


def trash_page(db: Session, campaign, page: WikiPage, user: CurrentUser) -> None:
    """Keep ``page`` in the trash, and settle the pins that link it.

    Call it in place of ``release_pins_to`` on the way to deleting a page: the
    pins are recorded first, so a restore can relink the ones the delete
    unlinks and put back the ones it removes. Replaces an earlier trash entry
    for the same page. Does not commit.
    """
    own_pins = [_pin_columns(pin) for pin in db.query(WikiMapPin).filter_by(page_id=page.id)]
    inbound = [
        _pin_columns(pin)
        for pin in db.query(WikiMapPin).filter_by(target_page_id=page.id)
        if pin.page_id != page.id
    ]
    release_pins_to(db, campaign, page, user)
    kept = {
        pin_id
        for (pin_id,) in db.query(WikiMapPin.id).filter(
            WikiMapPin.id.in_([pin["id"] for pin in inbound])
        )
    } if inbound else set()
    for pin in inbound:
        pin["outcome"] = "unlinked" if pin["id"] in kept else "removed"

    earlier = db.get(WikiTrashedPage, page.id)
    if earlier is not None:
        db.delete(earlier)
        db.flush()
    db.add(
        WikiTrashedPage(
            id=page.id,
            campaign_id=page.campaign_id,
            title=page.title,
            body=page.body or "",
            visibility=page.visibility,
            page_type=page.page_type,
            session_date=page.session_date,
            parent_id=page.parent_id,
            icon=page.icon,
            icon_color=page.icon_color,
            sort_order=page.sort_order,
            map_id=page.map_id,
            map_file_id=page.map_file_id,
            created_by_id=page.created_by_id,
            page_created_at=page.created_at,
            shares=[
                {"user_id": share.user_id, "can_write": bool(share.can_write)}
                for share in db.query(WikiPageShare).filter_by(page_id=page.id)
            ],
            pins=own_pins,
            fog=fog_columns(page.map_fog),
            inbound_pins=inbound,
            deleted_by_id=user.id,
            deleted_at=utcnow_naive(),
        )
    )


def _as_page(row: WikiTrashedPage) -> WikiPage:
    """A stand-in page, never added to the session, for the wiki's access rules."""
    return WikiPage(
        id=row.id,
        campaign_id=row.campaign_id,
        title=row.title,
        body=row.body,
        visibility=row.visibility,
        page_type=row.page_type,
        session_date=row.session_date,
        parent_id=row.parent_id,
        icon=row.icon,
        icon_color=row.icon_color,
        created_by_id=row.created_by_id,
    )


def _shares_for(row: WikiTrashedPage, user_id: str) -> dict[str, bool]:
    """``page_shares`` for one trashed page, from the shares it was deleted with."""
    for share in row.shares or []:
        if share.get("user_id") == user_id:
            return {row.id: bool(share.get("can_write"))}
    return {}


class _TrashAccess:
    """What ``user`` may do with one trashed page.

    A GM reads what the GMs' pages hold (`runs_it`), and only one who may act as
    a GM (`acts_as_gm`) does anything with it.
    """

    def __init__(
        self, row: WikiTrashedPage, user: CurrentUser, *, runs_it: bool, acts_as_gm: bool
    ) -> None:
        page = _as_page(row)
        shares = _shares_for(row, user.id)
        self.visible = page_visible(page, user.id, shares, runs_it=runs_it)
        reaches = page_visible(page, user.id, shares, runs_it=acts_as_gm)
        # A trashed page's subpages were lifted out of it when it was deleted.
        self.can_purge = can_delete_page(
            page, user, acts_as_gm=acts_as_gm, visible=reaches, has_children=False
        )
        self.can_restore = reaches and (self.can_purge or row.deleted_by_id == user.id)


def _names(db: Session, user_ids: set) -> dict[str, str]:
    ids = {uid for uid in user_ids if uid}
    if not ids:
        return {}
    return {
        user.id: user.display_name or user.username
        for user in db.query(User).filter(User.id.in_(ids))
    }


def list_trash(
    campaign_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """The campaign's trashed pages this user could read, newest delete first."""
    c = get_campaign_or_404(db, campaign_id)
    if not can_view(c, current_user, db):
        raise HTTPException(403, "Not a member of this campaign")
    # One past its time is gone, though the job that deletes it may still be to run.
    rows = [
        row
        for row in db.query(WikiTrashedPage).filter_by(campaign_id=campaign_id)
        if not trash_expired(row)
    ]
    runs_it = is_gm(db, c, current_user.id)
    acts_as_gm = runs_it and runs_now(db, c, current_user)
    listed = [
        (row, _TrashAccess(row, current_user, runs_it=runs_it, acts_as_gm=acts_as_gm))
        for row in rows
    ]
    listed = [(row, access) for row, access in listed if access.visible]
    names = _names(db, {row.deleted_by_id for row, _ in listed} | {row.created_by_id for row, _ in listed})
    listed.sort(key=lambda item: utc_iso(item[0].deleted_at) or "", reverse=True)
    return [
        {
            "id": row.id,
            "title": row.title,
            "page_type": row.page_type,
            "visibility": row.visibility,
            "icon": row.icon,
            "icon_color": row.icon_color,
            "created_by_name": names.get(row.created_by_id or ""),
            "deleted_by_name": names.get(row.deleted_by_id or ""),
            "deleted_at": utc_iso(row.deleted_at),
            "expires_at": utc_iso(trash_expires_at(row)),
            "can_restore": access.can_restore,
            "can_purge": access.can_purge,
        }
        for row, access in listed
    ]


def _trashed_or_404(db: Session, campaign, row_id: str, user: CurrentUser):
    """The trashed page and the user's access to it; 404 for one they can't read."""
    if not can_view(campaign, user, db):
        raise HTTPException(403, "Not a member of this campaign")
    row = db.query(WikiTrashedPage).filter_by(id=row_id, campaign_id=campaign.id).first()
    if row is None or trash_expired(row):
        raise HTTPException(404, "Page not found in the trash")
    access = _TrashAccess(
        row, user, runs_it=is_gm(db, campaign, user.id), acts_as_gm=runs_now(db, campaign, user)
    )
    if not access.visible:
        raise HTTPException(404, "Page not found in the trash")
    return row, access


def _existing_user_ids(db: Session, user_ids: set) -> set:
    ids = {uid for uid in user_ids if uid}
    if not ids:
        return set()
    return {uid for (uid,) in db.query(User.id).filter(User.id.in_(ids))}


def _restore_parent(db: Session, campaign, row: WikiTrashedPage, user: CurrentUser) -> Optional[str]:
    """The page's old parent, if it is still there and ``user`` may add pages
    under it; otherwise none, and the page comes back at the top level."""
    if not row.parent_id:
        return None
    parent = db.query(WikiPage).filter_by(id=row.parent_id, campaign_id=campaign.id).first()
    if parent is None or not can_edit_page(parent, campaign, user, db):
        return None
    return parent.id


def _restore_pins(db: Session, row: WikiTrashedPage, page: WikiPage) -> set:
    """Put back the restored page's own pins and the pins that linked to it.

    A map page's own pin comes back unless its target has since gone: that pin
    would have been unlinked or removed with its target, for the same reasons
    ``release_pins_to`` gives. A pin elsewhere that the delete unlinked is
    linked again if it is still unlinked; one the delete removed comes back if
    its map page is still there. Returns the map pages whose pins changed, so
    their links can be rebuilt.
    """
    pin_ids = {pin["id"] for pin in (row.pins or []) + (row.inbound_pins or [])}
    existing = (
        {pin_id for (pin_id,) in db.query(WikiMapPin.id).filter(WikiMapPin.id.in_(pin_ids))}
        if pin_ids
        else set()
    )
    targets = {pin.get("target_page_id") for pin in row.pins or []} | {
        pin.get("page_id") for pin in row.inbound_pins or []
    }
    live_pages = {
        page_id
        for (page_id,) in db.query(WikiPage.id).filter(
            WikiPage.campaign_id == page.campaign_id,
            WikiPage.id.in_({t for t in targets if t}),
        )
    }
    authors = _existing_user_ids(
        db,
        {pin.get("created_by_id") for pin in (row.pins or []) + (row.inbound_pins or [])},
    )

    def add_pin(fields: dict) -> None:
        values = {field: fields.get(field) for field in _PIN_FIELDS}
        if values["created_by_id"] not in authors:
            values["created_by_id"] = None
        db.add(WikiMapPin(**values))

    for pin in row.pins or []:
        target = pin.get("target_page_id")
        if pin["id"] in existing or (target and target != page.id and target not in live_pages):
            continue
        add_pin(pin)

    changed: set = set()
    for pin in row.inbound_pins or []:
        if pin.get("outcome") == "unlinked":
            live = db.get(WikiMapPin, pin["id"])
            if live is None or live.target_page_id is not None:
                continue
            live.target_page_id = page.id
            live.visibility = pin.get("visibility")
        elif pin["id"] in existing or pin.get("page_id") not in live_pages:
            continue
        else:
            add_pin({**pin, "target_page_id": page.id})
        changed.add(pin.get("page_id"))
    return changed


def _relink(db: Session, campaign_id: str, page: WikiPage, map_pages: set) -> None:
    """Rebuild the link rows to and from a restored page.

    Its own links, and those of the pages that may link it: a `[[link]]`
    starting with its title, one pinned to its id, or a pin on a map. A link
    naming it only by a differently punctuated title is picked up on that
    page's next save instead, as after a delete.
    """
    _rebuild_link_rows(db, campaign_id, page)
    sources = (
        db.query(WikiPage)
        .filter(
            WikiPage.campaign_id == campaign_id,
            WikiPage.id != page.id,
            icontains(WikiPage.body, f"[[{page.title or ''}")
            | icontains(WikiPage.body, f"id-{page.id}")
            | WikiPage.id.in_(map_pages or {""}),
        )
        .all()
    )
    for source in sources:
        _rebuild_link_rows(db, campaign_id, source)


def restore_trashed_page(
    campaign_id: str,
    page_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Put a trashed page back, under its old parent if it is still there."""
    c = get_campaign_or_404(db, campaign_id)
    row, access = _trashed_or_404(db, c, page_id, current_user)
    if not access.can_restore:
        raise HTTPException(403, "Not authorised to restore this page")
    assert_not_locked(c, db)
    if db.get(WikiPage, row.id) is not None:
        raise HTTPException(409, "That page is already in the wiki")

    title = row.title or "Untitled"
    authors = _existing_user_ids(db, {row.created_by_id})
    page = WikiPage(
        id=row.id,
        campaign_id=campaign_id,
        title=title,
        slug=_ensure_unique_slug(db, campaign_id, slugify(title)),
        body=row.body or "",
        visibility=row.visibility or "gm",
        page_type=row.page_type or "note",
        session_date=row.session_date,
        created_by_id=row.created_by_id if row.created_by_id in authors else None,
        parent_id=_restore_parent(db, c, row, current_user),
        icon=row.icon,
        icon_color=row.icon_color,
        sort_order=row.sort_order or 0,
        map_id=row.map_id,
        map_file_id=row.map_file_id,
        created_at=row.page_created_at,
    )
    db.add(page)
    db.flush()
    if page.visibility == "members":
        readers = _existing_user_ids(db, {share.get("user_id") for share in row.shares or []})
        for share in row.shares or []:
            uid = share.get("user_id")
            if uid in readers and uid != page.created_by_id:
                db.add(
                    WikiPageShare(page_id=page.id, user_id=uid, can_write=bool(share.get("can_write")))
                )
    if row.fog:
        db.add(WikiMapFog(page_id=page.id, **row.fog))
        db.flush()
    map_pages = _restore_pins(db, row, page)
    db.delete(row)
    db.flush()
    _relink(db, campaign_id, page, map_pages)
    db.commit()
    db.refresh(page)
    return _page_summary(page)


def purge_trashed_page(
    campaign_id: str,
    page_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Delete a trashed page for good, with its history."""
    c = get_campaign_or_404(db, campaign_id)
    row, access = _trashed_or_404(db, c, page_id, current_user)
    if not access.can_purge:
        raise HTTPException(403, "Not authorised to delete this page")
    assert_not_archived(c)
    purge(db, [row])
    db.commit()
