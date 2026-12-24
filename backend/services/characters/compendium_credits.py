"""The credits a compendium entry must be shown under.

Open licences ask for their notice beside the content it covers, in the exact
words given, so an entry carries its own: its page needs nothing else to credit
it correctly.

A pack's entry is credited by its pack. A ruleset's entry is credited by the
ruleset, and by any installed pack it may be a copy of: a ruleset takes on the
credit of the first pack imported into it only, and a single entry forked from
a pack brings no credit along. Where that can't be told for certain, a pack is
credited rather than left out.
"""
import re
from itertools import islice
from typing import Optional, Union

from sqlalchemy.orm import Session

from ...models import ContentEntry, ContentPack, Ruleset, RulesetEntry
from .catalog_query import CatalogRow

__all__ = ["entry_credits"]

#: What ``rulesets.unique_entry_id`` adds to an id its ruleset already has.
_COPY_SUFFIX = re.compile(r"-\d+$")

#: How many numbers are taken back off an id, and how many of ``forked_from``'s
#: colons may be the one that ends its source. Real entries have one or two of
#: each; the ids tried are bound parameters of one query, so both are bounded.
_MAX_COPIES = 8
_MAX_COLONS = 4


def entry_credits(db: Session, row: CatalogRow) -> list[dict]:
    """Each credit ``row`` needs, a pack's before its ruleset's."""
    sources: list[Union[ContentPack, Ruleset]] = []
    if row.ruleset:
        entry = db.get(RulesetEntry, row.row_id)
        ruleset = db.get(Ruleset, row.ruleset_id)
        if entry:
            sources += _copied_from(db, entry)
        if ruleset:
            sources.append(ruleset)
    else:
        sources += db.query(ContentPack).filter_by(pack_id=row.origin).all()

    credits: list[dict] = []
    for source in sources:
        credit = _credit(source)
        # A ruleset holding a pack's own words says nothing the pack didn't.
        if credit and credit["attribution"] not in [c["attribution"] for c in credits]:
            credits.append(credit)
    return credits


def _credit(source: Union[ContentPack, Ruleset]) -> Optional[dict]:
    if not (source.license or source.attribution):
        return None
    name = source.name or (source.pack_id if isinstance(source, ContentPack) else "")
    return {
        "name": name,
        "license": source.license or "",
        "license_url": source.license_url or "",
        "attribution": source.attribution or "",
    }


def _original_ids(entry_id: str) -> set[str]:
    """``entry_id``, and each id it may have been before a number was added."""
    ids = {entry_id}
    for _ in range(_MAX_COPIES):
        original = _COPY_SUFFIX.sub("", entry_id)
        if original == entry_id:
            break
        entry_id = original
        ids.add(entry_id)
    return ids


def _candidate_ids(entry_id: str, forked_from: str) -> set[str]:
    """The pack entry ids a ruleset's entry may have been copied from."""
    ids = _original_ids(entry_id)
    # "<source>:<entry_id>", where either half may hold a colon of its own.
    for colon in islice(re.finditer(":", forked_from), _MAX_COLONS):
        ids |= _original_ids(forked_from[colon.end():])
    return ids


def _copied_from(db: Session, entry: RulesetEntry) -> list[ContentPack]:
    """The installed packs a ruleset's entry may be a copy of.

    An import keeps the pack's entry id, a fork records it, and either may have
    had a number added to keep it unique - again for each copy of a copy.
    """
    forked_from = entry.forked_from or ""
    ids = _candidate_ids(entry.entry_id, forked_from)
    packs = {
        pack.id: pack
        for pack in db.query(ContentPack)
        .filter_by(schema_id=entry.schema_id)
        .order_by(ContentPack.name)
        .all()
    }
    if not packs:
        return []
    found = (
        db.query(ContentEntry.pack_id, ContentEntry.source, ContentEntry.entry_id)
        .filter(ContentEntry.pack_id.in_(list(packs)))
        .filter(ContentEntry.content_type == entry.content_type)
        .filter(ContentEntry.entry_id.in_(ids))
        .all()
    )
    # A fork of a pack's entry names the very entry it was taken from.
    named = {pack_id for pack_id, source, id_ in found if f"{source}:{id_}" == forked_from}
    wanted = named or {pack_id for pack_id, _source, _id in found}
    return [pack for pack_id, pack in packs.items() if pack_id in wanted]
