"""Shared helpers for the character endpoints: access, export, import."""
import os
from typing import Any, Iterable, NamedTuple, Optional

from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ...config import CHARACTER_PORTRAIT_DIR
from ...models import (
    Campaign,
    CampaignMember,
    Character,
    ContentEntry,
    Ruleset,
    RulesetEntry,
    User,
)
from ...services import characters as svc
from ...services.campaigns.access import acting_gm_ids, gm_ids, gm_ids_by_campaign
from ...services.characters import images as char_images
from ...services.characters import rulesets as rs
from ...services.characters.access import locked, readable_filter as readable_filter

#: The file format a character exports as.
EXPORT_SCHEMA = "grimoire://character/v1"

MAX_IMPORT_BYTES = 8 * 1024 * 1024

#: Where a character stands in their story. "active" is the default; the others
#: keep a sheet around once the character is no longer the one being played.
CHARACTER_STATUSES = ("active", "retired", "dead")


def character_status(value: Any) -> str:
    """A status from the closed set; anything else reads as "active"."""
    return value if value in CHARACTER_STATUSES else "active"


def readable_character_or_404(db: Session, character_id: str, user_id: str) -> Character:
    row = (
        db.query(Character)
        .filter(Character.id == character_id)
        .filter(readable_filter(db, user_id))
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Character not found")
    return row


def gm_may_edit(character: Character, campaign: Optional["CampaignLabel"], user_id: str) -> bool:
    """Whether ``user_id`` edits this sheet as a GM of its campaign.

    Only when the player has switched ``gm_can_edit`` on, and only for the
    campaign's GMs whose own campaign access is on - the other players at the
    table still just read it. The owner of their own personal campaign is the
    player, who edits anyway.
    """
    return bool(character.gm_can_edit and campaign and user_id in campaign.acting_gm_ids)


def editable_character_or_404(
    db: Session, character_id: str, user_id: str, *, for_update: bool = False
) -> Character:
    """The character, if this user may edit it: its owner, or a GM let in.

    Anyone else gets the same 404 as a character that does not exist, which is
    what a party member trying to write has always got. A GM let in whose own
    campaign access is off can see it is there, so they are told why (403).

    ``for_update`` holds off every other save of the character until this one
    commits, and reads it as the last one left it. Ask for it before merging
    into ``data``, once anything slow is done: SQLite has one writer at a time.
    """
    query = db.query(Character).filter_by(id=character_id)
    row = (locked(query) if for_update else query).first()
    if row and row.user_id != user_id:
        campaign = campaign_labels(db, [row.campaign_id]).get(row.campaign_id or "")
        if not gm_may_edit(row, campaign, user_id):
            if campaign and row.gm_can_edit and user_id in campaign.gm_ids:
                raise HTTPException(
                    status_code=403, detail="Your campaign access has been disabled"
                )
            row = None
    if not row:
        raise HTTPException(status_code=404, detail="Character not found")
    return row


def assert_in_campaign(db: Session, user_id: str, campaign_id: Optional[str]) -> None:
    """A character may only be placed in a campaign its owner is at the table
    for — one they own (a GM campaign or a personal one) or have joined."""
    if not campaign_id:
        return
    campaign = db.query(Campaign).filter_by(id=campaign_id).first()
    if campaign and campaign.owner_id == user_id:
        return
    member = (
        db.query(CampaignMember)
        .filter_by(campaign_id=campaign_id, user_id=user_id, status="accepted")
        .first()
    )
    if not campaign or not member:
        raise HTTPException(status_code=403, detail="You are not in that campaign")


def transfer_candidates(db: Session, character: Character, viewer_id: str) -> list[dict]:
    """The players this viewer may hand the character to.

    Only a character's owner hands it on, and only at a table they run: a GM
    preparing a pregen for one of their players. The recipients are everyone
    else at it: its owner and its accepted members - an invitation not yet answered is not a seat
    at the table, the same line ``assert_in_campaign`` draws. Guests count:
    they are often exactly who a GM prepares a character for.
    """
    if character.user_id != viewer_id or not character.campaign_id:
        return []
    campaign = db.query(Campaign).filter_by(id=character.campaign_id).first()
    if not campaign or viewer_id not in acting_gm_ids(db, gm_ids(db, campaign)):
        return []
    rows = (
        db.query(User.id, User.display_name, User.username)
        .filter(
            or_(
                User.id == campaign.owner_id,
                User.id.in_(
                    select(CampaignMember.user_id).where(
                        CampaignMember.campaign_id == campaign.id,
                        CampaignMember.status == "accepted",
                    )
                ),
            )
        )
        .filter(User.id != viewer_id)
        .all()
    )
    people = [{"user_id": row[0], "name": row[1] or row[2]} for row in rows]
    return sorted(people, key=lambda person: person["name"].lower())


class CampaignLabel(NamedTuple):
    """What a character's payload needs to know about its campaign."""

    name: str
    gm_ids: frozenset[str]
    #: The GMs who may act as one now; see ``acting_gm_ids``.
    acting_gm_ids: frozenset[str]


def campaign_labels(db: Session, campaign_ids: Iterable[Any]) -> dict[str, CampaignLabel]:
    """Campaign id → name and GMs, for labelling characters without a query each.

    The GMs decide whether a sheet is the viewer's to edit, and whether there
    is one to offer edit access to at all.
    """
    wanted = {cid for cid in campaign_ids if cid}
    if not wanted:
        return {}
    campaigns = db.query(Campaign).filter(Campaign.id.in_(wanted)).all()
    gms = gm_ids_by_campaign(db, campaigns)
    acting = acting_gm_ids(db, frozenset().union(*gms.values()))
    return {c.id: CampaignLabel(c.name, gms[c.id], gms[c.id] & acting) for c in campaigns}


def owner_names(db: Session, user_ids: Iterable[Any]) -> dict[str, str]:
    """User id → the name to show for a character's player.

    A campaign groups its characters under the people who play them, and a
    player who has since left the table is no longer in its member list - so
    the name travels with the character rather than being looked up there.
    """
    wanted = {uid for uid in user_ids if uid}
    if not wanted:
        return {}
    rows = db.query(User.id, User.display_name, User.username).filter(User.id.in_(wanted)).all()
    return {row[0]: row[1] or row[2] for row in rows}


# --- export / import -----------------------------------------------------


def export_character(
    db: Session, character: Character, document: dict, *, schema_document: Optional[dict]
) -> dict:
    """Bundle a character into a self-contained file.

    Every reference is **denormalised**: the entry's full data is embedded
    alongside the id. That is the portability guarantee — a character shared
    with someone whose instance has neither the pack nor the ruleset still
    opens and still reads correctly. Importing prefers whatever the receiving
    instance has installed and falls back to the embedded copy, so the file is
    a floor rather than a ceiling.

    The schema travels too, for the same reason: a sheet is unreadable without
    the document that describes it. So do the pictures - the portrait and every
    image field's - as data URLs, since a link back to this server would not
    open anywhere else.
    """
    data = character.data if isinstance(character.data, dict) else {}
    return {
        "$schema": EXPORT_SCHEMA,
        "name": character.name or "",
        "status": character_status(character.status),
        "schema_id": character.schema_ref,
        "schema": schema_document or {},
        "data": data,
        "entries": embedded_entries(db, character, document),
        "portrait": (
            char_images.encode_data_url(
                os.path.join(CHARACTER_PORTRAIT_DIR, character.portrait_path)
            )
            if character.portrait_path
            else None
        ),
        "portrait_crop": character.portrait_crop if character.portrait_path else None,
        "images": char_images.export_images(character),
    }


def embedded_entries(db: Session, character: Character, document: dict) -> dict[str, Any]:
    """Every entry the character refers to, in full, keyed by entry id.

    Read as the character's owner: these are the entries their sheet shows,
    including any from a ruleset only they can read.
    """
    data = character.data if isinstance(character.data, dict) else {}
    entry_ids = referenced_ids(document, data)
    embedded: dict[str, Any] = {}
    if not entry_ids:
        return embedded
    for row in (
        db.query(ContentEntry)
        .filter(ContentEntry.schema_id == character.schema_ref)
        .filter(ContentEntry.entry_id.in_(entry_ids))
        .all()
    ):
        embedded[row.entry_id] = {
            "content_type": row.content_type,
            "source": row.source,
            "name": row.name,
            "data": row.data if isinstance(row.data, dict) else {},
        }
    for entry in (
        db.query(RulesetEntry)
        .join(Ruleset, Ruleset.id == RulesetEntry.ruleset_id)
        .filter(RulesetEntry.schema_id == character.schema_ref)
        .filter(RulesetEntry.entry_id.in_(entry_ids))
        .filter(rs.readable_filter(db, character.user_id))
        .all()
    ):
        embedded.setdefault(
            entry.entry_id,
            {
                "content_type": entry.content_type,
                "source": "ruleset",
                "name": entry.name,
                "data": entry.data if isinstance(entry.data, dict) else {},
            },
        )
    return embedded


def referenced_ids(document: dict, data: dict) -> set:
    """Every catalog entry id a character's references point at."""
    fields = (document or {}).get("fields") or {}
    wanted: set = set()
    for name, definition in fields.items():
        if not isinstance(definition, dict):
            continue
        if definition.get("type") not in ("content_ref", "content_list"):
            continue
        value = data.get(name)
        items = value if isinstance(value, list) else [value]
        for item in items:
            if isinstance(item, dict) and not item.get("_inline"):
                entry_id = item.get("_ref")
                if isinstance(entry_id, str) and entry_id:
                    wanted.add(entry_id)
    return wanted


def import_embedded_entries(
    db: Session,
    payload: dict,
    *,
    owner_id: str,
    schema_id: str,
    document: Optional[dict],
    description: str = "Recreated from an imported character.",
) -> int:
    """Recreate an exported file's embedded entries in a ruleset.

    Only entries this instance does not already have: an import should adopt
    local content where it exists — that is how an erratum reaches an imported
    character — and fall back to the embedded copy only for what is genuinely
    missing.

    The recreated entries go into a **personal** ruleset named after the
    import, which only the importer reads. Anywhere wider would publish the
    file's content to people who never asked for it - and a server ruleset is
    otherwise the admin's alone to create.
    """
    embedded = payload.get("entries")
    if not isinstance(embedded, dict) or not embedded:
        return 0

    created = 0
    # Created lazily, so an import that needs no entries adds no ruleset.
    target: Optional[Ruleset] = None
    for entry_id, entry in embedded.items():
        if not isinstance(entry, dict):
            continue
        content_type = entry.get("content_type")
        if not isinstance(content_type, str) or not content_type:
            continue
        if len(entry_id) > rs.MAX_ENTRY_ID_LENGTH:
            continue

        # Already in the catalog, or already theirs: leave it alone.
        if (
            db.query(ContentEntry.id)
            .filter_by(schema_id=schema_id, content_type=content_type, entry_id=entry_id)
            .first()
        ):
            continue
        if (
            db.query(RulesetEntry.id)
            .join(Ruleset, Ruleset.id == RulesetEntry.ruleset_id)
            .filter(RulesetEntry.schema_id == schema_id)
            .filter(RulesetEntry.content_type == content_type)
            .filter(RulesetEntry.entry_id == entry_id)
            .filter(rs.readable_filter(db, owner_id))
            .first()
        ):
            continue

        raw_data = entry.get("data")
        data = raw_data if isinstance(raw_data, dict) else {}
        try:
            cleaned = (
                rs.validate_entry(document, content_type, data)
                if document
                else rs.check_entry_size(dict(data))
            )
        except (rs.RulesetError, svc.SchemaError):
            # An entry that does not fit this instance's schema is skipped
            # rather than failing the whole import: the character still opens,
            # and the reference simply reads as missing.
            continue

        if target is None:
            target = Ruleset(
                owner_id=owner_id,
                schema_id=schema_id,
                name=str(payload.get("name") or "Imported content")[:200],
                description=description,
                created_by_id=owner_id,
            )
            db.add(target)
            db.flush()

        db.add(
            RulesetEntry(
                ruleset_id=target.id,
                schema_id=schema_id,
                content_type=content_type,
                entry_id=entry_id,
                name=str(entry.get("name") or entry_id)[:500],
                data=cleaned,
            )
        )
        created += 1
    return created
