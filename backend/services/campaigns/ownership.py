"""Handing a campaign on to somebody else.

The new owner is one of its members; the old one stays on as a GM, with their
notes, their GM screen and their own ``||secrets||`` still theirs. What hangs off
*being* the owner rather than off the person has to move:

* the owner has no membership, so the old one is given one, and the new one's is
  kept but unused (``CampaignMember``) - their character art and sheet are there
  again if the campaign is ever handed on;
* the owner's VTT token is kept on the campaign and a member's on their
  membership, so the two change places, and share links to them follow;
* a session note of the old kind has no author, the GM's being the owner's, so
  those are made into wiki pages first, as they would be at the next start;
* a campaign only sits under another of its owner's, so it stands on its own
  afterwards, and so do the ones under it.

Who may hand a campaign on, and to whom, is the router's to check.
"""
import os
from typing import Any, NamedTuple, Optional

from sqlalchemy.orm import Session

from ...models import Campaign, CampaignCategory, CampaignMember, SessionNote, ShareLink
from ...wiki_category_migration import migrate_categories
from ...wiki_migration import migrate_sessions
from ..share_links.pictures import MEMBER_TOKEN, OWNER_TOKEN
from .access import ROLE_GM
from .token_recipes import TOKEN_SOURCE_DIR
from .upload_files import TOKEN_DIR, remove_after_commit
from .user_data import detach_child_campaigns


class _File(NamedTuple):
    path: str
    data: bytes


class _Token(NamedTuple):
    """A stored token, read whole so that two can change places."""

    picture: Optional[_File]
    source: Optional[_File]
    recipe: Optional[dict[str, Any]]


def _read(directory: str, name: Optional[str]) -> Optional[_File]:
    path = os.path.join(directory, os.path.basename(name or ""))
    if not name or not os.path.isfile(path):
        return None
    with open(path, "rb") as handle:
        return _File(path, handle.read())


def _read_token(name: Optional[str], recipe: Optional[dict[str, Any]]) -> _Token:
    source = ((recipe or {}).get("source") or {}).get("path")
    return _Token(_read(TOKEN_DIR, name), _read(TOKEN_SOURCE_DIR, source), recipe)


def _store(file: _File, stem: str) -> str:
    """Write ``file`` beside itself under another stem; returns its new name."""
    name = f"{stem}{os.path.splitext(file.path)[1]}"
    with open(os.path.join(os.path.dirname(file.path), name), "wb") as handle:
        handle.write(file.data)
    return name


def _store_token(
    token: _Token, stem: str, source_stem: str
) -> tuple[Optional[str], Optional[dict[str, Any]]]:
    """Write a token under new names; returns the two columns naming it."""
    if token.picture is None:
        return None, None
    recipe = token.recipe
    if recipe and token.source is not None:
        path = _store(token.source, source_stem)
        recipe = {**recipe, "source": {**recipe["source"], "path": path}}
    return _store(token.picture, stem), recipe


def _swap_tokens(
    db: Session, campaign: Campaign, incoming: CampaignMember, outgoing: CampaignMember
) -> None:
    """Put the new owner's token on the campaign and the old one's on their membership."""
    theirs = _read_token(incoming.character_token_path, incoming.character_token_recipe)
    ours = _read_token(campaign.owner_token_path, campaign.owner_token_recipe)
    campaign.owner_token_path, campaign.owner_token_recipe = _store_token(
        theirs, f"owner-{campaign.id}", f"owner-{campaign.id}"
    )
    outgoing.character_token_path, outgoing.character_token_recipe = _store_token(
        ours, outgoing.id, f"member-{outgoing.id}"
    )
    incoming.character_token_path = None
    incoming.character_token_recipe = None
    kept = {
        os.path.join(directory, name)
        for directory, name in (
            (TOKEN_DIR, campaign.owner_token_path),
            (TOKEN_DIR, outgoing.character_token_path),
            (TOKEN_SOURCE_DIR, _source_name(campaign.owner_token_recipe)),
            (TOKEN_SOURCE_DIR, _source_name(outgoing.character_token_recipe)),
        )
        if name
    }
    old = [f.path for t in (theirs, ours) for f in (t.picture, t.source) if f is not None]
    remove_after_commit(db, [path for path in old if path not in kept])


def _swap_token_links(
    db: Session, campaign: Campaign, incoming: CampaignMember, outgoing: CampaignMember
) -> None:
    """Keep each share link on the token it was made for.

    A link names where a token is kept, so once the tokens have changed places
    it would show the other person's.
    """
    links = db.query(ShareLink)
    ours = links.filter_by(resource_type=OWNER_TOKEN, resource_id=campaign.id).all()
    theirs = links.filter_by(resource_type=MEMBER_TOKEN, resource_id=incoming.id).all()
    for link in ours:
        link.resource_type, link.resource_id = MEMBER_TOKEN, outgoing.id
    for link in theirs:
        link.resource_type, link.resource_id = OWNER_TOKEN, campaign.id


def _source_name(recipe: Optional[dict[str, Any]]) -> Optional[str]:
    return ((recipe or {}).get("source") or {}).get("path")


def transfer_ownership(db: Session, campaign: Campaign, member: CampaignMember) -> None:
    """Make ``member`` the campaign's owner, and its owner one of its GMs. Does not commit."""
    previous_id = campaign.owner_id
    # While they are still the owner, whose pages the GM's notes become.
    sessions = db.query(SessionNote).filter_by(campaign_id=campaign.id).all()
    if sessions:
        migrate_sessions(db, sessions)
        db.flush()
        # That files them under a note category, which is a parent page now.
        migrate_categories(
            db, db.query(CampaignCategory).filter_by(campaign_id=campaign.id, kind="note").all()
        )
    outgoing = (
        db.query(CampaignMember)
        .filter_by(campaign_id=campaign.id, user_id=previous_id)
        .first()
    )
    if outgoing is None:
        outgoing = CampaignMember(campaign_id=campaign.id, user_id=previous_id)
        db.add(outgoing)
    outgoing.status = "accepted"
    outgoing.role = ROLE_GM
    member.role = ROLE_GM
    if campaign.secrets_author_id is None:
        campaign.secrets_author_id = previous_id
    campaign.owner_id = member.user_id
    campaign.parent_campaign_id = None
    detach_child_campaigns(db, [campaign.id])
    db.flush()
    _swap_tokens(db, campaign, member, outgoing)
    _swap_token_links(db, campaign, member, outgoing)
