"""Campaign membership: invitations, status updates, removal, and the
invitable-users listing.

Split out of ``core.py`` (issue #152) so campaign CRUD and member management live
in focused modules. Route registration stays centralised in ``__init__.py`` — the
external API surface is unchanged.
"""

from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session

from ...auth import CurrentUser, get_current_user
from ...config import get_db
from ...events import character_left
from ...models import Campaign, CampaignMember, Character, GmScreenPanel, User
from ._helpers import (
    assert_can_manage,
    assert_is_owner,
    assert_not_archived,
    assert_not_locked,
    get_campaign_or_404,
    is_gm_or_admin,
    may_own,
    members_for,
    runs_now,
    serialize_campaign,
    user_has_campaign_access,
)
from ...services.campaigns.upload_files import (
    member_upload_paths,
    remove_after_commit,
    sheet_upload_paths,
)
from ...services.campaigns.user_data import release_guest_membership
from ...services.campaigns.access import ROLE_GM
from ...services.campaigns.game_sessions import leave_game_sessions, stop_running_sessions
from ...services.campaigns.ownership import transfer_ownership
from ...services.campaigns.wiki_pages import leave_gms_notes
from ._schemas import CampaignTransfer, InvitePayload, MemberRoleUpdate, MemberStatusUpdate
from ._writable import ACCESS_DISABLED, ARCHIVED, writable_while


def assert_can_add_people(campaign: Campaign, user: CurrentUser, db: Session) -> None:
    """Bringing people into a campaign - inviting users, listing who can be
    invited, making guests - is for a GM of a group campaign whose account is a
    GM's or an admin's now.

    A personal campaign has no members to add, and somebody whose account is a
    player's may run the campaign but adds nobody to it, whether it was lowered
    to that or they were made one of its GMs as a player.
    Seeing, sharing, re-coding and removing the guests they already have stays
    open to them.
    """
    assert_can_manage(campaign, user, db)
    if not campaign.is_gm_campaign:
        raise HTTPException(400, "Only GM campaigns support invitations")
    if not is_gm_or_admin(user):
        raise HTTPException(403, "Only GMs and admins can add people to a campaign")


def detach_member_characters(db: Session, campaign_id: str, user_id: str) -> None:
    """Take a departing member's characters out of the campaign.

    A character belongs to its player, not the table: once the player leaves
    or is removed, the sheet goes back to being only theirs, so the GM and the
    remaining players no longer read it. Edit access was given to this
    campaign's GM, so it is turned off too, as when the player moves the
    character to another campaign. Does not commit.
    """
    theirs = db.query(Character).filter_by(campaign_id=campaign_id, user_id=user_id)
    character_left(db, [row[0] for row in theirs.with_entities(Character.id)], campaign_id)
    theirs.update(
        {Character.campaign_id: None, Character.gm_can_edit: False},
        synchronize_session=False,
    )


def _end_membership(
    db: Session, campaign: Campaign, member: CampaignMember, *, by_self: bool
) -> None:
    """Delete a membership row and what hangs off it. Does not commit.

    Their character art, token and sheet go with the membership, and their
    characters leave the campaign with them. A guest with no other campaign has
    nothing left once removed, so its account goes too; a merged guest keeps its
    other campaigns. ``by_self`` is whether the member is the one leaving.
    """
    if member.role == ROLE_GM:
        leave_gms_notes(db, campaign.id, member.user_id, campaign.owner_id)
    user_id, guest_code = member.user_id, member.guest_code
    was_guest = bool(member.is_guest)
    remove_after_commit(db, member_upload_paths([member]))
    # Their board, if they were a GM.
    for panel in db.query(GmScreenPanel).filter_by(
        campaign_id=member.campaign_id, user_id=user_id
    ):
        db.delete(panel)
    detach_member_characters(db, member.campaign_id, user_id)
    leave_game_sessions(db, member.campaign_id, user_id)
    db.delete(member)
    if was_guest:
        release_guest_membership(db, user_id, guest_code, by_guest=by_self)


def invite_member(
    campaign_id: str,
    data: InvitePayload,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    c = get_campaign_or_404(db, campaign_id)
    assert_can_add_people(c, current_user, db)
    if data.role == ROLE_GM:
        assert_is_owner(c, current_user)
    if data.user_id == c.owner_id:
        raise HTTPException(409, "User already invited")

    target = db.query(User).filter_by(id=data.user_id).first()
    if not target:
        raise HTTPException(404, "User not found")
    # A guest is made for one campaign, from its guest panel; it is never
    # invited into another as a member.
    if target.is_guest or target.role == "guest":
        raise HTTPException(400, "Guests cannot be invited to a campaign")
    if not user_has_campaign_access(db, target.id):
        raise HTTPException(
            403,
            "This user's campaign access is disabled and they cannot be added to campaigns",
        )

    existing = (
        db.query(CampaignMember)
        .filter_by(campaign_id=campaign_id, user_id=data.user_id)
        .first()
    )
    if existing and existing.status != "declined":
        raise HTTPException(409, "User already invited")

    if existing:
        # A row declined before declining removed it: inviting again reopens it.
        existing.status = "invited"
        existing.role = data.role
    else:
        db.add(
            CampaignMember(
                campaign_id=campaign_id, user_id=data.user_id, status="invited", role=data.role
            )
        )
    db.commit()
    return {"user_id": data.user_id, "status": "invited", "role": data.role}


def set_member_role(
    campaign_id: str,
    user_id: str,
    data: MemberRoleUpdate,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Make a member one of the campaign's GMs, or a player again (owner only).

    A GM runs the campaign as its owner does, short of archiving, deleting or
    handing it on and choosing its GMs. Any account may be one but a guest's:
    it is this campaign they run, so it takes no GM account. One made while an
    invitation is open counts from when it is accepted. Somebody made a player
    again keeps their GM screen in case they are asked back, but not the notes
    they wrote for all the GMs, which become the owner's, nor the sessions
    ahead they were to run.
    """
    c = get_campaign_or_404(db, campaign_id)
    assert_is_owner(c, current_user)
    assert_can_manage(c, current_user, db)
    member = _member_or_404(db, c, user_id)
    if data.role == ROLE_GM:
        if member.is_guest:
            raise HTTPException(400, "A guest cannot be a GM")
        if not user_has_campaign_access(db, user_id):
            raise HTTPException(403, "This user's campaign access is disabled")
    if data.role != ROLE_GM and member.role == ROLE_GM:
        leave_gms_notes(db, c.id, user_id, c.owner_id)
        stop_running_sessions(db, c.id, user_id)
    member.role = data.role
    db.commit()
    return {"user_id": user_id, "status": member.status, "role": member.role}


def transfer_campaign(
    campaign_id: str,
    data: CampaignTransfer,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Hand the campaign to one of its members (owner only).

    They must have joined, and be somebody who could have made the campaign: a
    GM or an admin whose campaign access is on. The old owner stays on as a GM.
    See ``services/campaigns/ownership``.
    """
    c = get_campaign_or_404(db, campaign_id)
    assert_is_owner(c, current_user)
    assert_can_manage(c, current_user, db)
    member = _member_or_404(db, c, data.user_id)
    if member.status != "accepted":
        raise HTTPException(400, "They have not accepted the invitation yet")
    target = db.query(User).filter_by(id=data.user_id).first()
    if not may_own(target):
        raise HTTPException(
            400, "Only a GM or an admin whose campaign access is on can own a group campaign"
        )
    transfer_ownership(db, c, member)
    db.commit()
    db.refresh(c)
    return serialize_campaign(c, members_for(c, current_user, db), db, current_user)


def _member_or_404(db: Session, campaign: Campaign, user_id: str) -> CampaignMember:
    """The membership of somebody other than the owner."""
    member = (
        db.query(CampaignMember).filter_by(campaign_id=campaign.id, user_id=user_id).first()
    )
    if member is None or user_id == campaign.owner_id:
        raise HTTPException(404, "Member not found")
    return member


# Declining stays open in a campaign whose GM has lost campaign access; the
# handler applies the read-only check to everything else.
@writable_while(ACCESS_DISABLED)
def update_member_status(
    campaign_id: str,
    user_id: str,
    data: MemberStatusUpdate,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    c = get_campaign_or_404(db, campaign_id)
    is_self = user_id == current_user.id
    if not is_self and not runs_now(db, c, current_user):
        raise HTTPException(403, "Cannot update another member's status")
    # Joining or turning down a campaign is the invitee's own answer; the GM
    # sets character details for others but never answers for them.
    if data.status is not None and not is_self:
        raise HTTPException(403, "Only the invited user can accept or decline")
    declining_only = (
        data.status == "declined"
        and data.character_name is None
        and data.character_sheet_url is None
    )
    if declining_only:
        assert_not_archived(c)
    else:
        assert_not_locked(c, db)

    member = (
        db.query(CampaignMember).filter_by(campaign_id=campaign_id, user_id=user_id).first()
    )
    # An owner who was once a member keeps that row, but it is not in use.
    if not member or user_id == c.owner_id:
        raise HTTPException(404, "Member not found")

    if data.status is not None:
        if data.status not in ("accepted", "declined"):
            raise HTTPException(400, "Status must be 'accepted' or 'declined'")
        # A user whose campaign access is disabled may decline an existing
        # invitation but cannot join (accept) a campaign.
        if data.status == "accepted" and not user_has_campaign_access(db, member.user_id):
            raise HTTPException(403, "Your campaign access has been disabled")
        # Only an open invitation can be accepted - not one declined before
        # declining removed the row, and not a membership already taken up.
        if data.status == "accepted" and member.status != "invited":
            raise HTTPException(409, "There is no pending invitation to accept")
        if data.status == "declined":
            # Declining removes the row, so there is no invitation left to
            # accept later; the GM can invite them again. Declining after
            # joining is leaving.
            _end_membership(db, c, member, by_self=True)
            db.commit()
            return {"user_id": user_id, "status": "declined"}
        member.status = data.status

    if data.character_name is not None:
        member.character_name = data.character_name.strip() or None

    if data.character_sheet_url is not None:
        url = data.character_sheet_url.strip()
        member.character_sheet_url = url or None
        if url:
            # A link replaces any uploaded sheet file.
            remove_after_commit(db, sheet_upload_paths(member))
            member.character_sheet_path = None
            member.character_sheet_filename = None

    db.commit()
    return {
        "user_id": user_id,
        "status": member.status,
        "character_name": member.character_name,
        "character_sheet_url": member.character_sheet_url,
    }


# Leaving is always the member's own call; the handler applies the read-only
# check to the owner removing someone else.
@writable_while(ARCHIVED, ACCESS_DISABLED)
def remove_member(
    campaign_id: str,
    user_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    c = get_campaign_or_404(db, campaign_id)
    is_self = user_id == current_user.id
    if not is_self and not runs_now(db, c, current_user):
        raise HTTPException(403, "Not authorised")
    if user_id == c.owner_id:
        raise HTTPException(400, "The owner cannot leave. Hand the campaign to someone else first")
    # Leaving is always the member's own call, archived or not — nobody should be
    # held in a campaign because its GM archived it. The archive freeze therefore
    # only blocks a *GM* removing someone else, which is an edit to a record
    # that is meant to stay as it was left. The same goes for a locked campaign.
    if not is_self:
        assert_not_locked(c, db)

    member = (
        db.query(CampaignMember).filter_by(campaign_id=campaign_id, user_id=user_id).first()
    )
    if member:
        if not is_self and member.role == ROLE_GM:
            # Who runs the campaign is the owner's to say.
            assert_is_owner(c, current_user)
        _end_membership(db, c, member, by_self=is_self)
        db.commit()


def eligible_members(
    campaign_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    c = get_campaign_or_404(db, campaign_id)
    assert_can_add_people(c, current_user, db)

    # A declined row (kept from before declining removed it) can be invited again.
    existing = {
        m.user_id
        for m in db.query(CampaignMember).filter_by(campaign_id=campaign_id).all()
        if m.status != "declined"
    }
    # Guests are not invitable here — they're created via the guest panel.
    users = (
        db.query(User)
        .filter(
            User.id != c.owner_id,
            (User.is_guest == False) | (User.is_guest.is_(None)),  # noqa: E712
        )
        .all()
    )
    return [
        {
            "id": u.id,
            "username": u.username,
            "display_name": u.display_name,
            "role": u.role,
            "already_invited": u.id in existing,
            "campaign_access": u.campaign_access is None or bool(u.campaign_access),
        }
        for u in users
    ]
