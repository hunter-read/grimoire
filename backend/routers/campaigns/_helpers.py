"""Shared helpers for the campaigns package."""

from typing import NamedTuple, Optional

from fastapi import HTTPException

from ...models import Campaign, CampaignMember, GameSystem, User
from ...auth import CurrentUser
from ...services.campaigns.access import (
    ROLE_GM,
    ROLE_PLAYER,
    campaign_secrets as campaign_secrets,
    gm_ids_by_campaign,
    is_gm as is_gm,
    is_member,
)
from ...services.campaigns.game_sessions import next_date, upcoming_for
from ...services.campaigns.labels import known_labels
from ...services.campaigns.schedule import compute_next_sessions
from ...services.systems import browsable_system_ids, system_browsable
from ...text.gm_secrets import CampaignSecrets, SecretsUnplaced, strip_secrets
# Re-exported: the handlers here take it from this module with the rest.
from ...text.wiki_bodies import escape_player_pipes as escape_player_pipes


def strip_gm_secrets(body: str) -> str:
    """``body`` without any ||secret||, whoever wrote it: what a player reads."""
    return strip_secrets(body)


def save_body(
    secrets: CampaignSecrets, stored: Optional[str], submitted: Optional[str], user: CurrentUser
) -> str:
    """The body to store when ``user`` saves ``submitted`` over ``stored``.

    See ``CampaignSecrets.write``. An edit that would leave somebody else's
    secret in the open is refused rather than stored.
    """
    try:
        return secrets.write(stored, submitted, user.id)
    except SecretsUnplaced:
        raise HTTPException(400, _UNPLACED) from None


_UNPLACED = (
    "This edit leaves a code block or a || secret open, or closes one early. Check "
    "that every ``` or ~~~ line and every || has its match, then save again."
)


def is_gm_or_admin(user: CurrentUser) -> bool:
    return user.role in ("admin", "gm")


def user_has_campaign_access(db, user_id: str) -> bool:
    """Whether a user may create/join/manage campaigns. NULL/missing → enabled."""
    u = db.query(User).filter_by(id=user_id).first()
    if u is None:
        return False
    return u.campaign_access is None or bool(u.campaign_access)


def require_known_users(db, user_ids) -> set[str]:
    """The distinct ids in ``user_ids``, refusing any that names no user.

    A share row for a user who doesn't exist breaks the foreign key at commit;
    this answers 400 first, so nothing of the request is kept.
    """
    wanted = {uid for uid in (user_ids or [])}
    if not wanted:
        return wanted
    found = {uid for (uid,) in db.query(User.id).filter(User.id.in_(wanted))}
    if wanted - found:
        raise HTTPException(400, "Can't share with a user who doesn't exist")
    return wanted


def get_campaign_or_404(db, campaign_id: str) -> Campaign:
    c = db.query(Campaign).filter_by(id=campaign_id).first()
    if not c:
        raise HTTPException(404, "Campaign not found")
    return c


def check_parent_campaign(
    db, parent_id: Optional[str], owner_id: str, campaign_id: Optional[str] = None
) -> Optional[str]:
    """The parent campaign id to store, or None for none.

    A campaign can only sit under another campaign of its owner's - ``owner_id``
    is the campaign's owner, not whoever is editing it; any other id reads as
    missing (404), so ids cannot be probed. A campaign is not its own parent
    (400).
    """
    if not parent_id:
        return None
    if parent_id == campaign_id:
        raise HTTPException(400, "A campaign cannot be its own parent")
    parent = db.query(Campaign).filter_by(id=parent_id).first()
    if parent is None or parent.owner_id != owner_id:
        raise HTTPException(404, "Parent campaign not found")
    return parent.id


def assert_not_archived(campaign: Campaign) -> None:
    """Refuse writes to an archived campaign.

    Archiving freezes a campaign read-only for everyone, owner included — it is
    the "this game is finished" state, so its notes and wiki stay exactly as they
    were left. Every write under ``/campaigns/{campaign_id}/`` is refused by
    ``require_writable_campaign`` (``_writable.py``); reads are not, so an
    archived campaign remains fully browsable. Unarchiving lifts the freeze, so
    this is never a dead end.
    """
    if campaign.is_archived:
        raise HTTPException(409, "Campaign is archived: unarchive it to make changes")


def assert_not_locked(campaign: Campaign, db) -> None:
    """Refuse writes to a campaign that is read-only for everyone: its owner's
    campaign access is disabled, or it is archived (the ``locked`` flag).

    The campaigns router applies this to every write through
    ``require_writable_campaign``; handlers call it directly only where that
    check is skipped (see ``writable_while``) or the campaign is not in the path.
    """
    if not user_has_campaign_access(db, campaign.owner_id):
        raise HTTPException(
            403, "Campaign is locked: the GM's campaign access has been disabled"
        )
    assert_not_archived(campaign)


def is_locked(db, campaign: Campaign) -> bool:
    """Whether the campaign is read-only for everyone: `assert_not_locked` as a
    question, for saying what to offer."""
    return bool(campaign.is_archived) or not user_has_campaign_access(db, campaign.owner_id)


def assert_can_manage(campaign: Campaign, user: CurrentUser, db):
    """A campaign's GMs manage it: its owner and its other GMs, each only while
    their own campaign access is enabled. A disabled owner locks the campaign
    read-only for everyone; another GM who is disabled only loses their part.

    Archived campaigns are frozen for the GMs too — see [[assert_not_archived]],
    which write handlers call alongside this.
    """
    if not is_gm(db, campaign, user.id):
        raise HTTPException(403, "Not authorised to manage this campaign")
    assert_not_locked(campaign, db)
    if campaign.owner_id != user.id and not user_has_campaign_access(db, user.id):
        raise HTTPException(403, "Your campaign access has been disabled")


def runs_now(db, campaign: Campaign, user: CurrentUser) -> bool:
    """Whether ``user`` is a GM of the campaign who may act as one: another GM
    whose own campaign access is off still reads what the GMs do, and no more.
    The owner's being off locks the campaign, which is checked apart from this."""
    if campaign.owner_id == user.id:
        return True
    return is_gm(db, campaign, user.id) and user_has_campaign_access(db, user.id)


def assert_is_owner(campaign: Campaign, user: CurrentUser) -> None:
    """What stays with the owner whoever else runs the campaign: archiving and
    deleting it, handing it on, and saying who its GMs are."""
    if campaign.owner_id != user.id:
        raise HTTPException(403, "Only the campaign's owner can do this")


def can_view(campaign: Campaign, user: CurrentUser, db) -> bool:
    """Owner or accepted members can view the full campaign."""
    if campaign.owner_id == user.id:
        return True
    return is_member(db, campaign.id, user.id)


def can_see_resource(r, runs_it: bool, user_id: str, share_map) -> bool:
    """Per-resource visibility check for a campaign member.

    public → any member; private → only users in the resource's share set;
    gm → its GMs only. A GM (`runs_it`) sees them all: resources are the
    campaign's, whichever GM linked them. `share_map` maps resource.id →
    set(user_id) of its shares.
    """
    if runs_it:
        return True
    if r.visibility == "public":
        return True
    if r.visibility == "private":
        return user_id in share_map.get(r.id, set())
    return False  # gm


def clamp_visibility_for_access(db, resource_type: str, resource_id: str, visibility: str) -> str:
    """Force a restricted book's campaign share down to GM-only (issue #258).

    A restricted book may be linked into a campaign — the GM running the
    adventure needs it — but never at a visibility that would show it to the
    campaign's players, since that is precisely who it is being withheld from.
    Anything other than ``gm`` is clamped rather than rejected, so linking one is
    a silent, correct downgrade instead of an error the GM has to decode.

    Books carry access levels, and so do maps, tokens and audio read from a
    book folder, which answer to their shelf (issue #1008). Every other
    resource type passes through.
    """
    if visibility == "gm":
        return visibility
    from ...models.access import LEVEL_OPEN
    from ...services import access_control
    from ...services.media import book_folders

    if resource_type in book_folders.MODELS:
        if book_folders.required_level_id(db, resource_type, resource_id) == LEVEL_OPEN:
            return visibility
        return "gm"
    if resource_type != "book":
        return visibility
    from ...models import Book

    book = db.query(Book).filter_by(id=resource_id).first()
    if book is None:
        return visibility
    if access_control.resolve_level(db, book) == LEVEL_OPEN:
        return visibility
    return "gm"


def can_link_resource(
    db, user: CurrentUser, campaign_id: str, resource_type: str, resource_id: str
) -> bool:
    """Whether ``user`` may link this item into the campaign.

    A book must be one the user can read themselves, and a campaign file must
    belong to this campaign. Other library media is open to every non-guest,
    except a map, token or track read from a book folder the user cannot see, or
    marked explicit when they have that turned off - what the picker leaves out.
    """
    from ...services.books.explicit import hides_explicit
    from ...services.media import book_folders

    if book_folders.is_marked_explicit(db, resource_type, resource_id) and hides_explicit(db, user):
        return False
    if resource_type in book_folders.MODELS:
        return book_folders.can_read_id(db, user, resource_type, resource_id)
    if resource_type == "book":
        from ...models import Book
        from ...services.books.access import can_read_book

        book = db.query(Book).filter_by(id=resource_id).first()
        return book is not None and can_read_book(db, book, user)
    if resource_type == "file":
        from ...models import CampaignFile

        return (
            db.query(CampaignFile).filter_by(id=resource_id, campaign_id=campaign_id).first()
            is not None
        )
    return True


# The resource types whose rows carry an access level of their own: books, and
# library media read from a book folder (issue #1008).
GATED_RESOURCE_TYPES = frozenset({"book", "map", "token", "audio"})


def readable_book_ids(db, user: CurrentUser, resources) -> set[str]:
    """The ids of the gated resources among ``resources`` that ``user`` can read.

    A book stays linked when its access level changes later, so each viewer's
    resource list is narrowed to the books they can open - and to the maps,
    tokens and tracks whose book shelf they can see. Filter with
    :data:`GATED_RESOURCE_TYPES`: a resource of another type is not listed here.
    """
    from ...models import Book
    from ...services.books.access import can_read_book
    from ...services.media import book_folders

    readable: set[str] = set()
    ids = {r.resource_id for r in resources if r.resource_type == "book"}
    if ids:
        books = db.query(Book).filter(Book.id.in_(ids)).all()
        readable |= {b.id for b in books if can_read_book(db, b, user)}
    for rtype in book_folders.MODELS:
        media_ids = [r.resource_id for r in resources if r.resource_type == rtype]
        if media_ids:
            readable |= book_folders.readable_ids(db, user, rtype, media_ids)
    return readable


def may_own(user: Optional[User]) -> bool:
    """Whether a group campaign may be this account's: a GM's or an admin's,
    never a guest's, with its campaign access on."""
    return bool(
        user
        and not user.is_guest
        and user.role in ("admin", "gm")
        and user.campaign_access is not False
    )


def build_members(c: Campaign, db) -> list:
    """Full member list for a campaign: the owner, then the other GMs, then players."""
    rows = [
        m
        for m in db.query(CampaignMember).filter_by(campaign_id=c.id).all()
        # A row the owner had before the campaign was theirs; see CampaignMember.
        if m.user_id != c.owner_id
    ]
    # A stable sort, so each group stays in the order people joined.
    rows.sort(key=lambda m: m.role != ROLE_GM)
    # Only the people in this campaign, never the whole users table.
    wanted = {c.owner_id, *(m.user_id for m in rows)}
    all_users = {u.id: u for u in db.query(User).filter(User.id.in_(wanted)).all()}
    owner = all_users.get(c.owner_id)
    def _access(u) -> bool:
        return u is None or u.campaign_access is None or bool(u.campaign_access)

    members = []
    if owner:
        members.append(
            {
                "user_id": c.owner_id,
                "username": owner.username,
                "display_name": owner.display_name,
                "status": "accepted",
                "character_name": c.gm_title,
                "is_owner": True,
                "role": ROLE_GM,
                "campaign_access": _access(owner),
                # The owner's token is on the campaign, not a membership.
                "has_token": bool(c.owner_token_path),
                "token_editable": bool(c.owner_token_path and c.owner_token_recipe),
            }
        )
    members += [
        {
            "id": m.id,
            "user_id": m.user_id,
            "username": all_users[m.user_id].username if m.user_id in all_users else "",
            "display_name": all_users[m.user_id].display_name if m.user_id in all_users else None,
            "status": m.status,
            "character_name": m.character_name,
            "is_owner": False,
            "role": m.role or ROLE_PLAYER,
            "is_guest": bool(m.is_guest),
            "guest_code": m.guest_code if m.is_guest else None,
            "campaign_access": _access(all_users.get(m.user_id)),
            "can_own": m.status == "accepted" and may_own(all_users.get(m.user_id)),
            "has_art": bool(m.character_art_path),
            # A token is a separate picture from the art, so it gets its own
            # flag rather than being inferred from `has_art`.
            "has_token": bool(m.character_token_path),
            "token_editable": bool(m.character_token_path and m.character_token_recipe),
            "has_sheet": bool(m.character_sheet_path),
            "character_sheet_filename": m.character_sheet_filename,
            "character_sheet_url": m.character_sheet_url,
        }
        for m in rows
    ]
    return members


def members_for(c: Campaign, user: CurrentUser, db) -> list:
    """``build_members`` as ``user`` may see it.

    A guest's code is their login: only the GMs, who hand codes out, see them,
    from a signed-in session - never another member or guest (issue #519), and
    never through an API key. Whom the campaign could be handed to is the
    owner's to know, as it says what kind of account somebody has.
    """
    members = build_members(c, db)
    if user.id != c.owner_id:
        for m in members:
            m.pop("can_own", None)
    if user.is_api_key or not runs_now(db, c, user):
        for m in members:
            if m.get("guest_code"):
                m["guest_code"] = None
    return members


def member_summaries(db, campaigns: list[Campaign]) -> dict[str, list[dict]]:
    """The members the campaign list shows, for every campaign in it at once.

    Two queries however many campaigns are listed (issue #707), and only the
    users who are members are loaded.
    """
    out: dict[str, list[dict]] = {c.id: [] for c in campaigns}
    owner_of = {c.id: c.owner_id for c in campaigns}
    if not out:
        return out
    rows = db.query(CampaignMember).filter(CampaignMember.campaign_id.in_(out)).all()
    user_ids = {m.user_id for m in rows}
    users = {u.id: u for u in db.query(User).filter(User.id.in_(user_ids)).all()} if user_ids else {}
    for m in rows:
        if m.user_id == owner_of[m.campaign_id]:
            continue  # As in build_members.
        user = users.get(m.user_id)
        out[m.campaign_id].append(
            {
                "user_id": m.user_id,
                "username": user.username if user else "",
                "display_name": user.display_name if user else None,
                "status": m.status,
                "role": m.role or ROLE_PLAYER,
                "character_name": m.character_name,
            }
        )
    return out


class CampaignLookups(NamedTuple):
    """What ``serialize_campaign`` reads besides the campaign, keyed by id."""

    # Every GM's account, owners included.
    owners: dict
    schedules: dict
    # Only the linked systems the viewer may see: see visible_campaign_system.
    systems: dict
    # Campaign id -> everyone who runs it.
    gm_ids: dict
    # Campaign id -> the dated sessions ahead the viewer runs or has a seat in.
    sessions: dict


def campaign_lookups(db, campaigns: list[Campaign], viewer) -> CampaignLookups:
    """GMs, schedules and visible systems for ``campaigns``, a few queries in all.

    Shared by a whole list so serializing it costs the same however long it is
    (issue #707).
    """
    from ...models import CampaignSchedule

    gms = gm_ids_by_campaign(db, campaigns)
    people = frozenset().union(*gms.values())
    owners = {u.id: u for u in db.query(User).filter(User.id.in_(people)).all()} if people else {}
    campaign_ids = [c.id for c in campaigns]
    schedules = (
        {
            s.campaign_id: s
            for s in db.query(CampaignSchedule)
            .filter(CampaignSchedule.campaign_id.in_(campaign_ids))
            .all()
        }
        if campaign_ids
        else {}
    )
    systems = {}
    system_ids = {c.system_id for c in campaigns if c.system_id}
    if system_ids:
        linked = db.query(GameSystem).filter(GameSystem.id.in_(system_ids)).all()
        visible = browsable_system_ids(db, linked, viewer)
        systems = {s.id: s for s in linked if s.id in visible}
    sessions = upcoming_for(db, campaign_ids, viewer.id)
    return CampaignLookups(owners, schedules, systems, gms, sessions)


def visible_campaign_system(db, c: Campaign, viewer) -> Optional[GameSystem]:
    """The game system ``c`` is linked to, if ``viewer`` may see it.

    A GM can link a system their players cannot see - one restricted to GMs, or
    explicit for a player who has that off. Players in the campaign then get
    the campaign as if it had no system linked, rather than the name of a
    system the library hides from them.
    """
    if not c.system_id:
        return None
    system = db.query(GameSystem).filter_by(id=c.system_id).first()
    if system is None or not system_browsable(db, system, viewer):
        return None
    return system


def serialize_campaign(
    c: Campaign, members: list, db, viewer, lookups: Optional[CampaignLookups] = None
) -> dict:
    """The campaign as ``viewer`` sees it.

    A list passes ``lookups`` from ``campaign_lookups`` over all its campaigns;
    a single campaign looks its own up.
    """
    if lookups is None:
        lookups = campaign_lookups(db, [c], viewer)
    owner = lookups.owners.get(c.owner_id)
    owner_display = owner.display_name or owner.username if owner else ""
    owner_has_access = owner is None or owner.campaign_access is None or bool(owner.campaign_access)
    schedule = lookups.schedules.get(c.id)

    # Human-readable system name: the linked game system's name when set, else
    # the free-text system_name. Lets the UI pin the campaign's system without a
    # separate systems lookup. A linked system the viewer cannot see is left
    # out, id and all.
    system = lookups.systems.get(c.system_id) if c.system_id else None
    system_display = system.name if system else (c.system_name or "")

    # The viewer's next session date (YYYY-MM-DD): the enabled schedule's, or that
    # of a session they run or have a seat in, whichever is first.
    next_session = next_date(lookups.sessions.get(c.id, ()))
    if schedule and schedule.enabled and schedule.definition:
        upcoming = compute_next_sessions(schedule.definition, n=1)
        next_session = min(filter(None, (next_session, *upcoming)), default=None)

    gms = lookups.gm_ids.get(c.id, frozenset({c.owner_id}))
    names = {
        uid: lookups.owners[uid].display_name or lookups.owners[uid].username
        for uid in gms
        if uid in lookups.owners
    }
    return {
        "id": c.id,
        "name": c.name,
        "description": c.description,
        "owner_id": c.owner_id,
        "owner_display_name": owner_display,
        # Everyone who runs it: the owner first, then the other GMs by name.
        "gms": [
            {"user_id": uid, "display_name": name}
            for uid, name in sorted(
                names.items(), key=lambda gm: (gm[0] != c.owner_id, (gm[1] or "").lower())
            )
        ],
        # What the viewer may do: run it, and hand it on or delete it.
        "viewer_is_gm": viewer.id in gms,
        "viewer_is_owner": viewer.id == c.owner_id,
        # Whether they may do any of it now; see `assert_can_manage`.
        "viewer_can_manage": viewer.id in gms
        and owner_has_access
        and not c.is_archived
        and getattr(lookups.owners.get(viewer.id), "campaign_access", None) is not False,
        "labels": known_labels(c.labels),
        "is_gm_campaign": c.is_gm_campaign,
        "gm_title": c.gm_title,
        "parent_campaign_id": c.parent_campaign_id,
        "system_id": system.id if system else None,
        "system_name": c.system_name,
        "system_display_name": system_display,
        "has_schedule": schedule is not None,
        "next_session": next_session,
        "has_banner": bool(c.banner_path),
        # Vertical focal point of the banner in the hero, 0-100 (issue #286).
        "banner_focus_y": 50 if c.banner_focus_y is None else int(c.banner_focus_y),
        "resource_group_order": c.resource_group_order or [],
        "is_archived": bool(c.is_archived),
        "archived_at": c.archived_at.isoformat() if c.archived_at else None,
        # True when the campaign is read-only for everyone (players and owner keep
        # view access, lose all writes) — either because the owner's campaign
        # access is disabled or because the campaign is archived. The UI hides
        # every edit affordance off this one flag, so both causes must set it;
        # `is_archived` / `owner_has_campaign_access` say which applies.
        "locked": not owner_has_access or bool(c.is_archived),
        "owner_has_campaign_access": owner_has_access,
        "members": members,
        "created_at": c.created_at.isoformat() if c.created_at else None,
        "updated_at": c.updated_at.isoformat() if c.updated_at else None,
        "last_accessed_at": c.last_accessed_at.isoformat() if c.last_accessed_at else None,
    }


def extract_snippet(content: str, query: str, window: int = 120) -> str:
    """Return a ~window-char excerpt centred on the first match of query."""
    idx = content.lower().find(query.lower())
    if idx == -1:
        return content[:window] + ("…" if len(content) > window else "")
    start = max(0, idx - window // 2)
    end = min(len(content), idx + len(query) + window // 2)
    snippet = content[start:end]
    if start > 0:
        snippet = "…" + snippet
    if end < len(content):
        snippet += "…"
    return snippet

