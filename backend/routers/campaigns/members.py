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
from ...models import Campaign, CampaignMember, Character, User
from ._helpers import (
    assert_can_manage,
    assert_not_archived,
    assert_not_locked,
    get_campaign_or_404,
    is_gm_or_admin,
    user_has_campaign_access,
)
from ...services.campaigns.upload_files import (
    member_upload_paths,
    remove_after_commit,
    sheet_upload_paths,
)
from ...services.campaigns.user_data import release_guest_membership
from ._schemas import InvitePayload, MemberStatusUpdate
from ._writable import ACCESS_DISABLED, ARCHIVED, writable_while


def assert_can_add_people(campaign: Campaign, user: CurrentUser, db: Session) -> None:
    """Bringing people into a campaign - inviting users, listing who can be
    invited, making guests - is for the owner of a group campaign who is a GM
    or an admin now.

    A personal campaign has no members to add, and an owner whose role was
    lowered to player keeps their campaign but no longer adds people to it.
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


def _end_membership(db: Session, member: CampaignMember, *, by_self: bool) -> None:
    """Delete a membership row and what hangs off it. Does not commit.

    Their character art, token and sheet go with the membership, and their
    characters leave the campaign with them. A guest with no other campaign has
    nothing left once removed, so its account goes too; a merged guest keeps its
    other campaigns. ``by_self`` is whether the member is the one leaving.
    """
    user_id, guest_code = member.user_id, member.guest_code
    was_guest = bool(member.is_guest)
    remove_after_commit(db, member_upload_paths([member]))
    detach_member_characters(db, member.campaign_id, user_id)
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
    else:
        db.add(CampaignMember(campaign_id=campaign_id, user_id=data.user_id, status="invited"))
    db.commit()
    return {"user_id": data.user_id, "status": "invited"}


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
    is_owner = c.owner_id == current_user.id
    is_self = user_id == current_user.id
    if not is_self and not is_owner:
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
    if not member:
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
            _end_membership(db, member, by_self=True)
            db.commit()
            return {"user_id": user_id, "status": "declined"}
        member.status = data.status

    if data.character_name is not None:
        if not is_owner and user_id != current_user.id:
            raise HTTPException(
                403, "Only the GM or the member themselves can set a character name"
            )
        member.character_name = data.character_name.strip() or None

    if data.character_sheet_url is not None:
        if not is_owner and user_id != current_user.id:
            raise HTTPException(
                403, "Only the GM or the member themselves can set a character sheet link"
            )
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
    if not is_self and c.owner_id != current_user.id:
        raise HTTPException(403, "Not authorised")
    # Leaving is always the member's own call, archived or not — nobody should be
    # held in a campaign because its GM archived it. The archive freeze therefore
    # only blocks the *owner* removing someone else, which is an edit to a record
    # that is meant to stay as it was left. The same goes for a locked campaign.
    if not is_self:
        assert_not_locked(c, db)

    member = (
        db.query(CampaignMember).filter_by(campaign_id=campaign_id, user_id=user_id).first()
    )
    if member:
        _end_membership(db, member, by_self=is_self)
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
