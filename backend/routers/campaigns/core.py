"""Campaign CRUD and resource-listing endpoint handlers.

Member management lives in ``members.py`` and the library resource picker in
``resource_search.py`` (issue #152); route registration stays centralised in
``__init__.py`` so the external API surface is unchanged.
"""


from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session

from ...auth import CurrentUser, get_current_user, require_admin
from ...clock import utcnow_naive
from ...config import get_db
from ...models import (
    Campaign,
    CampaignMember,
    CampaignResource,
    CampaignResourceShare,
    User,
)
from ...services.systems import load_browsable_system
from ._helpers import (
    assert_can_manage,
    assert_is_owner,
    campaign_lookups,
    can_link_resource,
    can_see_resource,
    can_view,
    check_parent_campaign,
    clamp_visibility_for_access,
    get_campaign_or_404,
    is_gm_or_admin,
    member_summaries,
    members_for,
    GATED_RESOURCE_TYPES,
    readable_book_ids,
    require_known_users,
    serialize_campaign,
    user_has_campaign_access,
)
from ...services.campaigns.user_data import (
    detach_campaign_characters,
    detach_child_campaigns,
    release_guest_membership,
)
from ...services.campaigns.upload_files import campaign_upload_paths, remove_after_commit
from ._writable import ACCESS_DISABLED, ARCHIVED, writable_while
from ._schemas import (
    CampaignArchive,
    CampaignConvert,
    CampaignCreate,
    CampaignUpdate,
)


def list_campaigns(
    include_archived: bool = False,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Campaigns the user owns or belongs to.

    Archived campaigns are left out unless ``include_archived`` is set, so the
    default list stays the active games. The flag returns archived campaigns
    *alongside* the active ones (rather than only archived), letting the UI
    toggle between "active" and "everything" with one request either way.
    """
    owned_q = db.query(Campaign).filter_by(owner_id=current_user.id)
    if not include_archived:
        owned_q = owned_q.filter(Campaign.is_archived.is_(False))
    owned = owned_q.all()

    all_memberships = (
        db.query(CampaignMember)
        .filter(
            CampaignMember.user_id == current_user.id,
            CampaignMember.status.in_(["accepted", "invited"]),
        )
        .all()
    )
    membership_status = {m.campaign_id: m.status for m in all_memberships}
    member_campaign_ids = set(membership_status.keys())
    member_campaigns = []
    if member_campaign_ids:
        member_q = db.query(Campaign).filter(
            Campaign.id.in_(member_campaign_ids),
            Campaign.owner_id != current_user.id,
        )
        if not include_archived:
            member_q = member_q.filter(Campaign.is_archived.is_(False))
        member_campaigns = member_q.all()

    # Everything per-row is fetched for the whole list up front, so the list
    # costs the same few queries however many campaigns it holds (issue #707).
    campaigns = owned + member_campaigns
    members = member_summaries(db, campaigns)
    lookups = campaign_lookups(db, campaigns, current_user)

    result = []
    for c in owned:
        d = serialize_campaign(c, members[c.id], db, current_user, lookups)
        d["invitation_status"] = None
        result.append(d)
    for c in member_campaigns:
        d = serialize_campaign(c, members[c.id], db, current_user, lookups)
        d["invitation_status"] = membership_status.get(c.id)
        result.append(d)
    return result


def list_invites(
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Pending campaign invitations for the current user.

    Returns the minimal fields the app-level invite banner needs: one entry per
    GM campaign the user has been invited to but not yet accepted or declined.
    """
    invited = (
        db.query(CampaignMember)
        .filter(
            CampaignMember.user_id == current_user.id,
            CampaignMember.status == "invited",
        )
        .all()
    )
    if not invited:
        return []
    campaign_ids = {m.campaign_id for m in invited}
    # Archived campaigns drop out of the invite banner: the invite can't be
    # meaningfully acted on while the campaign is frozen, and it reappears
    # (still pending) if the owner unarchives.
    campaigns = {
        c.id: c
        for c in db.query(Campaign)
        .filter(Campaign.id.in_(campaign_ids), Campaign.is_archived.is_(False))
        .all()
    }
    owner_ids = {c.owner_id for c in campaigns.values()}
    owners = {u.id: u for u in db.query(User).filter(User.id.in_(owner_ids)).all()}
    result = []
    for m in invited:
        c = campaigns.get(m.campaign_id)
        if not c:
            continue
        owner = owners.get(c.owner_id)
        result.append(
            {
                "campaign_id": c.id,
                "name": c.name,
                "description": c.description,
                "owner_display_name": (owner.display_name or owner.username)
                if owner
                else "",
            }
        )
    return result


def create_campaign(
    data: CampaignCreate,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if current_user.role == "guest":
        raise HTTPException(403, "Guests cannot create campaigns")
    if data.is_gm_campaign and not is_gm_or_admin(current_user):
        raise HTTPException(403, "Only GMs and admins can create GM-run campaigns")

    if not user_has_campaign_access(db, current_user.id):
        raise HTTPException(403, "Your campaign access has been disabled")
    if data.system_id:
        # Only a system the creator can see: one hidden from them answers like
        # an id that does not exist.
        load_browsable_system(db, data.system_id, current_user)
    parent_id = check_parent_campaign(db, data.parent_campaign_id, current_user.id)
    campaign = Campaign(
        name=data.name.strip(),
        description=data.description,
        owner_id=current_user.id,
        is_gm_campaign=data.is_gm_campaign,
        gm_title=data.gm_title.strip() if data.gm_title else "Game Master",
        labels=data.labels,
        parent_campaign_id=parent_id,
        system_id=data.system_id,
        # A linked library system takes precedence over a free-text name.
        system_name=(data.system_name.strip() or None)
        if data.system_name and not data.system_id
        else None,
    )
    db.add(campaign)
    # Flushed, not committed: the campaign and its resources are kept together
    # or not at all, so a refused resource can't leave a half-made campaign
    # behind for a retry to duplicate.
    db.flush()

    # Only link the resources explicitly chosen in the create wizard. Deduplicate
    # by (type, id) and skip unknown resource types and items the creator cannot
    # link, the same as the bulk add.
    if data.resources:
        seen = set()
        order = 0
        for r in data.resources:
            if r.resource_type not in ("book", "map", "token", "audio", "model", "file"):
                continue
            key = (r.resource_type, r.resource_id)
            if key in seen:
                continue
            seen.add(key)
            if not can_link_resource(db, current_user, campaign.id, *key):
                continue
            visibility = r.visibility if r.visibility in ("public", "private", "gm") else "gm"
            visibility = clamp_visibility_for_access(db, *key, visibility)
            res = CampaignResource(
                campaign_id=campaign.id,
                resource_type=r.resource_type,
                resource_id=r.resource_id,
                visibility=visibility,
                sort_order=order,
            )
            order += 1
            db.add(res)
            db.flush()
            if visibility == "private" and r.shared_user_ids:
                for uid in require_known_users(db, r.shared_user_ids):
                    db.add(CampaignResourceShare(resource_id=res.id, user_id=uid))
    db.commit()
    db.refresh(campaign)

    return serialize_campaign(campaign, [], db, current_user)


# Says only when the campaign was last looked at, so a locked one takes it too.
@writable_while(ARCHIVED, ACCESS_DISABLED)
def open_campaign(
    campaign_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Record that a member opened the campaign, for "recently accessed" sorting.

    Apart from ``get_campaign`` so that reading a campaign writes nothing,
    whoever or whatever reads it.
    """
    c = get_campaign_or_404(db, campaign_id)
    if not can_view(c, current_user, db):
        raise HTTPException(403, "Not a member of this campaign")
    # updated_at keeps its value: it would otherwise move with any update, and
    # the banner's address with it, so the image would be fetched again.
    db.query(Campaign).filter_by(id=c.id).update(
        {"last_accessed_at": utcnow_naive(), "updated_at": Campaign.updated_at},
        synchronize_session=False,
    )
    db.commit()


def get_campaign(
    campaign_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    c = get_campaign_or_404(db, campaign_id)
    if not can_view(c, current_user, db):
        raise HTTPException(403, "Not a member of this campaign")

    members = members_for(c, current_user, db)
    result = serialize_campaign(c, members, db, current_user)

    # Only expose resources this member is allowed to see. Leaking gm-only or
    # unshared-private rows here would hand out resource_ids that become
    # download handles on the by-id media/file routes.
    all_resources = db.query(CampaignResource).filter_by(campaign_id=campaign_id).all()
    share_map: dict[str, set[str]] = {}
    for s in (
        db.query(CampaignResourceShare)
        .filter(CampaignResourceShare.resource_id.in_([r.id for r in all_resources] or [""]))
        .all()
    ):
        share_map.setdefault(s.resource_id, set()).add(s.user_id)

    readable_books = readable_book_ids(db, current_user, all_resources)
    resources = [
        {
            "id": r.id,
            "resource_type": r.resource_type,
            "resource_id": r.resource_id,
            "visibility": r.visibility,
            "category_id": r.category_id,
        }
        for r in all_resources
        if can_see_resource(r, result["viewer_is_gm"], current_user.id, share_map)
        and (r.resource_type not in GATED_RESOURCE_TYPES or r.resource_id in readable_books)
    ]

    result["resources"] = resources
    return result


def update_campaign(
    campaign_id: str,
    data: CampaignUpdate,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    c = get_campaign_or_404(db, campaign_id)
    assert_can_manage(c, current_user, db)

    if data.name is not None:
        c.name = data.name.strip()
    if data.description is not None:
        c.description = data.description
    if data.gm_title is not None:
        c.gm_title = data.gm_title.strip()
    if data.system_id is not None:
        if data.system_id and data.system_id != c.system_id:
            load_browsable_system(db, data.system_id, current_user)
        c.system_id = data.system_id or None
        if c.system_id:
            c.system_name = None  # a library system replaces any free-text name
    if data.system_name is not None:
        c.system_name = data.system_name.strip() or None
        if c.system_name:
            c.system_id = None  # free-text name replaces any linked system
    if data.labels is not None:
        c.labels = data.labels
    if data.parent_campaign_id is not None and data.parent_campaign_id != (
        c.parent_campaign_id or ""
    ):
        # It sits among the owner's own campaigns, which nobody else sees.
        assert_is_owner(c, current_user)
        if data.parent_campaign_id:
            check_parent_campaign(db, data.parent_campaign_id, c.owner_id, c.id)
        c.parent_campaign_id = data.parent_campaign_id or None

    db.commit()
    db.refresh(c)
    # Return the full member list so the client's merge doesn't blank out
    # the roster after an edit.
    return serialize_campaign(c, members_for(c, current_user, db), db, current_user)


def convert_campaign_to_group(
    campaign_id: str,
    data: CampaignConvert,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Promote a personal campaign to a GM-run (group) campaign.

    Only the owner can convert, and only if they could have created a GM campaign
    in the first place — otherwise this would be a way around that role check.
    Nothing is migrated: members, guests, and the schedule are all features a
    personal campaign simply never had, so they start empty. Everything already
    in the campaign (resources, wiki, sessions) carries over untouched.

    One-way: there is no group -> personal route, because demoting would strand
    those rows with nowhere to live.
    """
    c = get_campaign_or_404(db, campaign_id)
    assert_can_manage(c, current_user, db)
    if not is_gm_or_admin(current_user):
        raise HTTPException(403, "Only GMs and admins can run group campaigns")
    if c.is_gm_campaign:
        raise HTTPException(409, "Campaign is already a group campaign")

    c.is_gm_campaign = True
    if data.gm_title and data.gm_title.strip():
        c.gm_title = data.gm_title.strip()
    db.commit()
    db.refresh(c)
    return serialize_campaign(c, members_for(c, current_user, db), db, current_user)


# Unarchiving is the way out of the archived state, so it must run in it.
@writable_while(ARCHIVED)
def set_campaign_archived(
    campaign_id: str,
    data: CampaignArchive,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Archive or unarchive a campaign (owner only).

    Archiving hides the campaign from everyone's list unless they ask for
    archived ones, and freezes it read-only. Deliberately does not go through
    ``assert_can_manage``: that refuses writes to archived campaigns, which would
    make unarchiving impossible. The same owner and access checks are applied
    here instead.
    """
    c = get_campaign_or_404(db, campaign_id)
    assert_is_owner(c, current_user)
    if not user_has_campaign_access(db, c.owner_id):
        raise HTTPException(
            403, "Campaign is locked: the GM's campaign access has been disabled"
        )

    c.is_archived = data.archived
    c.archived_at = utcnow_naive() if data.archived else None
    db.commit()
    db.refresh(c)
    return serialize_campaign(c, members_for(c, current_user, db), db, current_user)


# Archiving is a tidying step, not a lock against removal.
@writable_while(ARCHIVED)
def delete_campaign(
    campaign_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    c = get_campaign_or_404(db, campaign_id)
    # Deleting an archived campaign is allowed — archiving is a tidying step, not
    # a lock against removal — so this skips the archived check in assert_can_manage.
    assert_is_owner(c, current_user)
    if not user_has_campaign_access(db, c.owner_id):
        raise HTTPException(
            403, "Campaign is locked: the GM's campaign access has been disabled"
        )
    # A guest invited only here goes with the campaign, along with its sessions,
    # exactly as when a single guest is removed; one merged into other campaigns
    # keeps those.
    guests = [
        (m.user_id, m.guest_code)
        for m in db.query(CampaignMember).filter_by(campaign_id=c.id, is_guest=True).all()
    ]
    # Its banner, files and members' uploads go with it, once the delete commits.
    remove_after_commit(db, campaign_upload_paths(db, [c.id]))
    detach_campaign_characters(db, [c.id])
    detach_child_campaigns(db, [c.id])
    db.delete(c)
    db.flush()
    for uid, code in guests:
        release_guest_membership(db, uid, code)
    db.commit()


def admin_list_user_campaigns(
    user_id: str,
    current_user: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Return a minimal read-only view of all campaigns owned by a specific user.

    Admins can inspect (but not manage or delete) campaigns through the user page.
    Only the title, game system, and description are exposed.
    """
    from ...models import GameSystem

    user = db.query(User).filter_by(id=user_id).first()
    if not user:
        raise HTTPException(404, "User not found")
    owned = db.query(Campaign).filter_by(owner_id=user_id).all()
    system_names = {s.id: s.name for s in db.query(GameSystem).all()}
    return [
        {
            "id": c.id,
            "name": c.name,
            "description": c.description,
            "is_gm_campaign": c.is_gm_campaign,
            "system_id": c.system_id,
            "system_name": system_names.get(c.system_id or ""),
        }
        for c in owned
    ]
