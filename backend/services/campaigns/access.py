"""Who runs a campaign and who is in it, and what that lets them open.

A campaign has one owner and any number of other GMs: accepted members whose
role is ``gm``. All of them *run* it - its notes, resources, schedule, players
and GM screens. Only the owner archives, deletes or hands on the campaign, and
says who else is a GM. "GM" throughout the app means any of them, so ask
:func:`is_gm` rather than comparing ``owner_id``.

The rest are the membership checks that gate library and media content: a
guest, or anyone else limited to what a campaign or league shares with them,
reaches a book or map by its bare id; these decide whether one of their
campaigns or leagues shares it.
"""
from typing import Iterable

from sqlalchemy.orm import Session

from ...models import Campaign, CampaignMember
from ...text.gm_secrets import CampaignSecrets

ROLE_PLAYER = "player"
ROLE_GM = "gm"


def gm_ids_by_campaign(db: Session, campaigns: Iterable[Campaign]) -> dict[str, frozenset[str]]:
    """Campaign id -> everyone who runs it, its owner included. One query."""
    out = {c.id: {c.owner_id} for c in campaigns}
    if out:
        for campaign_id, user_id in db.query(
            CampaignMember.campaign_id, CampaignMember.user_id
        ).filter(
            CampaignMember.campaign_id.in_(out),
            CampaignMember.role == ROLE_GM,
            CampaignMember.status == "accepted",
        ):
            out[campaign_id].add(user_id)
    return {campaign_id: frozenset(ids) for campaign_id, ids in out.items()}


def gm_ids(db: Session, campaign: Campaign) -> frozenset[str]:
    """Everyone who runs the campaign: its owner and its other GMs."""
    return gm_ids_by_campaign(db, [campaign])[campaign.id]


def is_gm(db: Session, campaign: Campaign, user_id: str) -> bool:
    """Whether ``user_id`` runs the campaign."""
    if campaign.owner_id == user_id:
        return True
    return (
        db.query(CampaignMember.id)
        .filter_by(campaign_id=campaign.id, user_id=user_id, status="accepted", role=ROLE_GM)
        .first()
        is not None
    )


def campaign_ids_run_by(db: Session, user_id: str) -> set[str]:
    """Every campaign ``user_id`` runs, as its owner or as another GM."""
    owned = db.query(Campaign.id).filter(Campaign.owner_id == user_id)
    joined = db.query(CampaignMember.campaign_id).filter(
        CampaignMember.user_id == user_id,
        CampaignMember.status == "accepted",
        CampaignMember.role == ROLE_GM,
    )
    return {row[0] for row in owned} | {row[0] for row in joined}


def campaign_secrets(db: Session, campaign: Campaign) -> CampaignSecrets:
    """Who reads which ``||secret||`` in the campaign's pages."""
    return CampaignSecrets(campaign.owner_id, gm_ids(db, campaign), campaign.secrets_author_id)


def is_member(db: Session, campaign_id: str, user_id: str) -> bool:
    return (
        db.query(CampaignMember)
        .filter_by(campaign_id=campaign_id, user_id=user_id, status="accepted")
        .first()
        is not None
    )


def user_can_access_resource(db: Session, user_id: str, resource_type: str, resource_id: str) -> bool:
    """Whether a user may access a library/media resource through a campaign or league share.

    True when the resource is linked (as a CampaignResource of the given type/id)
    into any campaign the user owns or is an accepted member of, AND the resource's
    visibility permits this user to see it (public → any member; private → only the
    users it's shared with; gm → its GMs only). Mirrors the per-resource visibility
    rule enforced by the resource-listing endpoint (`_can_see_resource`). A book
    shared with a league the user organises or belongs to counts the same way
    (``user_can_access_league_resource``).

    This is the campaign-scoped gate for guests (and any share-limited user) on
    the file/page/download routes, which serve content by bare resource id.
    """
    from ...models import CampaignResource, CampaignResourceShare

    links = (
        db.query(CampaignResource)
        .filter_by(resource_type=resource_type, resource_id=resource_id)
        .all()
    )
    for r in links:
        campaign = db.query(Campaign).filter_by(id=r.campaign_id).first()
        if not campaign:
            continue
        runs_it = is_gm(db, campaign, user_id)
        if not runs_it and not is_member(db, campaign.id, user_id):
            continue
        if runs_it or r.visibility == "public":
            return True
        if r.visibility == "private":
            shared = (
                db.query(CampaignResourceShare)
                .filter_by(resource_id=r.id, user_id=user_id)
                .first()
            )
            if shared is not None:
                return True
        # visibility == "gm": only its GMs (handled above) may see it.
    return user_can_access_league_resource(db, user_id, resource_type, resource_id)


def user_can_access_league_resource(
    db: Session, user_id: str, resource_type: str, resource_id: str
) -> bool:
    """Whether a league shares this item with ``user_id``.

    The league rule mirrors a campaign's: its organiser sees every book shared
    with it; a member sees a ``public`` one, and a ``private`` one shared with
    them; an ``organizer`` one reaches nobody else.
    """
    from ...models import League, LeagueMember, LeagueResource, LeagueResourceShare
    from ...models.leagues import VISIBILITY_PRIVATE, VISIBILITY_PUBLIC

    links = (
        db.query(LeagueResource, League.organizer_id)
        .join(League, League.id == LeagueResource.league_id)
        .filter(
            LeagueResource.resource_type == resource_type,
            LeagueResource.resource_id == resource_id,
        )
        .all()
    )
    for r, organizer_id in links:
        if organizer_id == user_id:
            return True
        joined = (
            db.query(LeagueMember.id).filter_by(league_id=r.league_id, user_id=user_id).first()
        )
        if joined is None:
            continue
        if r.visibility == VISIBILITY_PUBLIC:
            return True
        if r.visibility == VISIBILITY_PRIVATE:
            shared = (
                db.query(LeagueResourceShare.id)
                .filter_by(resource_id=r.id, user_id=user_id)
                .first()
            )
            if shared is not None:
                return True
    return False
