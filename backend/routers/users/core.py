"""Admin user management endpoints."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import func

from ... import api_keys
from ...config import get_db
from ...models import User, Campaign, CampaignMember, League, LeagueMember, UserAccessGrant
from ...auth import (
    GUEST_SCOPE_TTRPG,
    GUEST_SCOPE_WARGAME,
    CurrentUser,
    guest_scope_of,
    hash_password,
    require_admin,
)
from ...sessions import delete_user_sessions, revoke_user_sessions
from ...usernames import username_taken
from ...services.campaigns.user_data import (
    generate_guest_code,
    purge_user_data,
    reassign_user_data,
)
from ...services.app_settings import get_raw, password_auth_effective
from ...services import share_links as share_policy
from ._schemas import UserCreate, UserUpdate, GuestConvert, GuestMerge

router = APIRouter()


def _share_fields(db: Session, user: User, defaults: Optional[dict[str, bool]] = None) -> dict:
    """The share-link permission as the admin page shows it (issue #541).

    A list passes ``share_policy.role_defaults(db)`` as ``defaults``, read once
    for every row rather than once per user (issue #707).
    """
    status = share_policy.share_status(db, user, defaults)
    return {
        "share_links": status["override"],
        "share_links_allowed": status["allowed"],
        "share_links_source": status["source"],
    }


def list_users(_: CurrentUser = Depends(require_admin), db: Session = Depends(get_db)):
    # Guests are code-only accounts managed per-campaign by their GM; they
    # never appear in the global user admin list.
    users = (
        db.query(User)
        .filter((User.is_guest == False) | (User.is_guest.is_(None)))  # noqa: E712
        .order_by(User.username)
        .all()
    )
    owned_counts = {
        owner_id: count
        for owner_id, count in db.query(Campaign.owner_id, func.count(Campaign.id))
        .group_by(Campaign.owner_id)
        .all()
    }
    share_defaults = share_policy.role_defaults(db)
    return [
        {
            "id": u.id,
            "username": u.username,
            "display_name": u.display_name,
            "email": u.email,
            "role": u.role,
            "allow_explicit": bool(u.allow_explicit) if u.allow_explicit is not None else True,
            "explicit_locked": bool(u.explicit_locked),
            "campaign_access": u.campaign_access is None or bool(u.campaign_access),
            "api_keys_enabled": bool(u.api_keys_enabled),
            **_share_fields(db, u, share_defaults),
            "campaign_count": owned_counts.get(u.id, 0),
            "oidc_linked": bool(u.oidc_subject),
            "created_at": u.created_at.isoformat() if u.created_at else None,
            "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None,
            "last_active_at": u.last_active_at.isoformat() if u.last_active_at else None,
        }
        for u in users
    ]


def list_guests(_: CurrentUser = Depends(require_admin), db: Session = Depends(get_db)):
    """List every guest account with the campaign or league it belongs to and who invited it.

    A campaign's guest maps to a CampaignMember, and its inviter is the campaign
    owner (the GM); a league's guest to a LeagueMember, invited by the league's
    organiser. Either may be left with neither once it is deleted.
    """
    guests = (
        db.query(User)
        .filter(User.is_guest == True)  # noqa: E712
        .order_by(User.created_at)
        .all()
    )
    members = {
        m.user_id: m
        for m in db.query(CampaignMember).filter_by(is_guest=True).all()
    }
    league_rows: dict[str, LeagueMember] = {}
    for m in (
        db.query(LeagueMember)
        .filter_by(is_guest=True)
        .order_by(LeagueMember.joined_at.desc(), LeagueMember.id)
    ):
        league_rows[m.user_id] = m  # the earliest wins, as it is written last
    campaigns = {c.id: c for c in db.query(Campaign).all()}
    leagues = {lg.id: lg for lg in db.query(League).all()}
    owners = {u.id: u for u in db.query(User).all()}

    result = []
    for g in guests:
        scope = guest_scope_of(g) or GUEST_SCOPE_TTRPG
        member = members.get(g.id)
        campaign = campaigns.get(member.campaign_id) if member else None
        league_row = league_rows.get(g.id)
        league = leagues.get(league_row.league_id) if league_row else None
        if scope == GUEST_SCOPE_WARGAME:
            inviter = owners.get(league.organizer_id) if league else None
        else:
            inviter = owners.get(campaign.owner_id) if campaign else None
        result.append(
            {
                "id": g.id,
                "display_name": g.display_name,
                "created_at": g.created_at.isoformat() if g.created_at else None,
                "campaign_id": campaign.id if campaign else None,
                "campaign_name": campaign.name if campaign else None,
                "invited_by": (
                    (inviter.display_name or inviter.username) if inviter else None
                ),
                "guest_scope": scope,
                "league_id": league.id if league else None,
                "league_name": league.name if league else None,
            }
        )
    return result


def _assert_session_for_credentials(current_user: CurrentUser, password, role) -> None:
    """Passwords and the admin role are only set from a signed-in session."""
    if password or role == "admin":
        api_keys.assert_session(current_user)


def create_user(
    data: UserCreate,
    current_user: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    _assert_session_for_credentials(current_user, data.password, data.role)
    # The address OIDC can match sign-ins on.
    if data.email:
        api_keys.assert_session(current_user)
    if username_taken(db, data.username):
        raise HTTPException(400, "Username already exists")
    if data.email and db.query(User).filter_by(email=data.email).first():
        raise HTTPException(400, "Email already in use")
    user = User(
        username=data.username.strip(),
        hashed_password=hash_password(data.password) if data.password else None,
        role=data.role,
        email=data.email,
    )
    if data.allow_explicit is not None:
        user.allow_explicit = data.allow_explicit
        # An admin turning it off is a restriction the user can't lift; turning
        # it on leaves the choice with them.
        user.explicit_locked = not data.allow_explicit
    if data.campaign_access is not None:
        user.campaign_access = data.campaign_access
    if data.api_keys_enabled is not None:
        user.api_keys_enabled = data.api_keys_enabled
    if data.share_links is not None:
        user.share_links_enabled = share_policy.override_value(data.share_links)
    db.add(user)
    db.commit()
    db.refresh(user)
    return {
        "id": user.id,
        "username": user.username,
        "email": user.email,
        "role": user.role,
        "allow_explicit": bool(user.allow_explicit) if user.allow_explicit is not None else True,
        "explicit_locked": bool(user.explicit_locked),
        "campaign_access": user.campaign_access is None or bool(user.campaign_access),
        "api_keys_enabled": bool(user.api_keys_enabled),
        **_share_fields(db, user),
        "campaign_count": 0,
        "oidc_linked": bool(user.oidc_subject),
    }


def update_user(
    user_id: str,
    data: UserUpdate,
    current_user: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    user = db.query(User).filter_by(id=user_id).first()
    if not user:
        raise HTTPException(404, "User not found")
    _assert_session_for_credentials(
        current_user, data.password, data.role if data.role != user.role else None
    )
    # The address OIDC can match sign-ins on, and any change of role.
    if data.email is not None and (data.email or None) != user.email:
        api_keys.assert_session(current_user)
    if data.role and data.role != user.role:
        api_keys.assert_session(current_user)

    if data.role and data.role != user.role and user.is_guest:
        # A guest signs in with its invite code, which only works for the guest
        # role, so a guest given any other role could no longer sign in at all.
        # Converting is how a guest becomes a regular account.
        raise HTTPException(400, "Convert a guest to a permanent user to change its role")

    if data.role and data.role != "admin" and user.role == "admin":
        admin_count = db.query(User).filter_by(role="admin").count()
        if admin_count <= 1:
            raise HTTPException(400, "Cannot demote the last admin")

    # A role change or an admin password reset must not leave existing sessions
    # usable — otherwise a demoted user keeps their old role until their token
    # expires, and a password reset does not lock out whoever prompted it
    # (issue #157).
    revoke_reason = (data.role and data.role != user.role) or bool(data.password)

    if data.role:
        if data.role != user.role and user.role == "gm":
            # Access grants are only meaningful for GMs (issue #258), and
            # ``access_control`` ignores them for every other role. Dropping them
            # on demotion keeps the stored state honest, so a user promoted back
            # to GM months later does not silently regain access an admin granted
            # for a campaign that ended.
            db.query(UserAccessGrant).filter_by(user_id=user.id).delete(
                synchronize_session=False
            )
        user.role = data.role
    if data.password:
        user.hashed_password = hash_password(data.password)
    if data.allow_explicit is not None:
        user.allow_explicit = data.allow_explicit
        # An admin turning it off is a restriction the user can't lift; turning
        # it on leaves the choice with them.
        user.explicit_locked = not data.allow_explicit
    if data.campaign_access is not None:
        user.campaign_access = data.campaign_access
    if data.api_keys_enabled is not None:
        user.api_keys_enabled = data.api_keys_enabled
    if data.share_links is not None:
        user.share_links_enabled = share_policy.override_value(data.share_links)
    if data.email is not None:
        new_email = data.email or None  # "" → clear
        if new_email and new_email != user.email:
            conflict = db.query(User).filter_by(email=new_email).first()
            if conflict and conflict.id != user.id:
                raise HTTPException(400, "Email already in use")
        user.email = new_email

    if revoke_reason:
        revoke_user_sessions(db, user.id)
    db.commit()
    return {
        "id": user.id,
        "username": user.username,
        "email": user.email,
        "role": user.role,
        "allow_explicit": bool(user.allow_explicit)
        if user.allow_explicit is not None
        else True,
        "explicit_locked": bool(user.explicit_locked),
        "campaign_access": user.campaign_access is None or bool(user.campaign_access),
        "api_keys_enabled": bool(user.api_keys_enabled),
        **_share_fields(db, user),
    }


def convert_guest(
    user_id: str, data: GuestConvert, current_user: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Promote a guest account to a permanent user.

    Clears the guest flag and its campaign codes but keeps the underlying User
    (and its campaign membership, notes, and character), so the player keeps
    everything they built up as a guest. A password is only set when password
    auth is enabled on the server; otherwise the account is OIDC/password-reset
    only, matching how admin-created accounts behave.
    """
    user = db.query(User).filter_by(id=user_id).first()
    if not user:
        raise HTTPException(404, "User not found")
    if not user.is_guest:
        raise HTTPException(400, "User is not a guest")
    # Converting always gives the account a new role (and, with password
    # sign-in on, a password), and a role is only changed from a session.
    api_keys.assert_session(current_user)

    new_username = data.username.strip()
    if username_taken(db, new_username, exclude_id=user.id):
        raise HTTPException(400, "Username already exists")

    password_enabled = password_auth_effective(get_raw(db))
    if password_enabled:
        if not data.password:
            raise HTTPException(400, "Password is required")
        user.hashed_password = hash_password(data.password)

    user.username = new_username
    user.role = data.role
    user.is_guest = False
    was_league_guest = user.guest_scope == GUEST_SCOPE_WARGAME
    user.guest_scope = None
    # A league guest's code is on the account; it must not sign in as the
    # now-real user any more than a campaign guest's may.
    user.guest_code = None
    if was_league_guest:
        # Made without campaigns, which a full account has.
        user.campaign_access = True
    for row in db.query(LeagueMember).filter_by(user_id=user.id).all():
        row.is_guest = False

    # The membership stays, but it's no longer a guest membership — drop the
    # invite code so the old code can't mint a token for this now-real user.
    for member in db.query(CampaignMember).filter_by(user_id=user.id).all():
        member.is_guest = False
        member.guest_code = None

    # The account's role and credentials both changed — end the guest sessions
    # so the next request re-authenticates as the promoted user.
    revoke_user_sessions(db, user.id)
    db.commit()
    db.refresh(user)
    return {
        "id": user.id,
        "username": user.username,
        "display_name": user.display_name,
        "email": user.email,
        "role": user.role,
        "allow_explicit": bool(user.allow_explicit) if user.allow_explicit is not None else True,
        "explicit_locked": bool(user.explicit_locked),
        "campaign_access": user.campaign_access is None or bool(user.campaign_access),
        "api_keys_enabled": bool(user.api_keys_enabled),
        **_share_fields(db, user),
        "campaign_count": db.query(Campaign).filter_by(owner_id=user.id).count(),
        "oidc_linked": bool(user.oidc_subject),
        "created_at": user.created_at.isoformat() if user.created_at else None,
    }


def merge_guests(
    user_id: str,
    data: GuestMerge,
    current_user: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Fold one or more guest accounts into the account at ``user_id``.

    The same person invited to several campaigns gets a separate guest account
    per campaign, with no way to join them up. This moves every source account's
    memberships, notes, and characters onto the target and deletes the emptied
    source accounts, leaving the person with one login across all their
    campaigns.

    The target may be a guest or an already-converted permanent user, so a guest
    can be merged into the real account the same person already has. Sources
    must be guests — merging away a permanent account would silently destroy a
    login someone is still using.
    """
    # Like converting a guest, this settles who signs in as whom.
    api_keys.assert_session(current_user)
    target = db.query(User).filter_by(id=user_id).first()
    if not target:
        raise HTTPException(404, "User not found")

    if user_id in data.source_ids:
        raise HTTPException(400, "Cannot merge an account into itself")

    sources = db.query(User).filter(User.id.in_(data.source_ids)).all()
    found = {u.id for u in sources}
    missing = [s for s in data.source_ids if s not in found]
    if missing:
        raise HTTPException(404, "Source account not found")
    non_guest = [u for u in sources if not u.is_guest]
    if non_guest:
        raise HTTPException(400, "Only guest accounts can be merged into another account")
    # A guest reaches one side of the app, a campaign's or a league's. Merged
    # into a full account, both may go; into a guest, only its own side.
    if target.is_guest:
        scope = guest_scope_of(target)
        if any(guest_scope_of(u) != scope for u in sources):
            raise HTTPException(
                400, "A campaign's guest and a league's guest cannot be merged into one guest"
            )

    moved = 0
    merged_membership_ids: list[str] = []
    for source in sources:
        # Remember which memberships came across so their invite codes can be
        # retired below — the rows themselves move to the target.
        merged_membership_ids += [
            m.id for m in db.query(CampaignMember).filter_by(user_id=source.id).all()
        ]
        moved += reassign_user_data(db, source.id, target.id)
        # The source's own sessions are minted from its guest code; once the
        # account is gone those tokens must not keep working.
        delete_user_sessions(db, source.id)
        db.delete(source)

    # A merged-away guest's invite code must stop working. The membership row it
    # was attached to now belongs to the target, so leaving the code in place
    # would turn a retired invite into a second working login for the surviving
    # account. Access to the campaign comes from the membership row itself, not
    # the code, so the person still reaches every campaign they were in — they
    # just use the one code (or password) their surviving account already has.
    if merged_membership_ids:
        for member in (
            db.query(CampaignMember).filter(CampaignMember.id.in_(merged_membership_ids)).all()
        ):
            member.guest_code = None
            # Mirrors convert_guest: a membership under a permanent user is not
            # a guest membership.
            member.is_guest = bool(target.is_guest)
    # Likewise a league membership that came across. A league guest's code is on
    # its account, so it went with the source.
    for row in db.query(LeagueMember).filter_by(user_id=target.id).all():
        row.is_guest = bool(target.is_guest)
    # A league guest's one code now signs in to every league it is in. Whoever
    # was shown the target's code before - its league's organiser - must not
    # carry it into the leagues that came across, so the account gets a new
    # code, and the sessions opened with the old one end. The organiser of all
    # its leagues, if there is just one, or an admin, can share the new code.
    if target.is_guest and guest_scope_of(target) == GUEST_SCOPE_WARGAME:
        target.guest_code = generate_guest_code(db)
        revoke_user_sessions(db, target.id)

    db.commit()
    db.refresh(target)
    return {
        "id": target.id,
        "display_name": target.display_name,
        "merged_ids": data.source_ids,
        "memberships_moved": moved,
    }


def delete_user(
    user_id: str,
    current_user: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    user = db.query(User).filter_by(id=user_id).first()
    if not user:
        raise HTTPException(404, "User not found")
    if user.id == current_user.id:
        raise HTTPException(400, "Cannot delete your own account")

    if user.role == "admin":
        admin_count = db.query(User).filter_by(role="admin").count()
        if admin_count <= 1:
            raise HTTPException(400, "Cannot delete the last admin")

    delete_user_sessions(db, user.id)
    purge_user_data(db, user.id)
    db.delete(user)
    db.commit()
