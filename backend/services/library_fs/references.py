"""Rows that point at a library record but no foreign key will clean up.

Deleting a book, map, token, or audio row leaves behind everything that
referenced it by id. Nothing in the schema removes those rows for us:

* ``Bookmark.book_id`` is a real foreign key with no ``ondelete``, and
  connections run ``PRAGMA foreign_keys=ON`` (``models/db.py``), so deleting a
  bookmarked book *raises IntegrityError* rather than cascading.
* ``Favorite``, ``ResourceTag``, ``CampaignResource`` and ``LeagueResource`` are polymorphic —
  ``item_type``/``resource_type`` plus a bare id — so they carry no foreign key
  at all and their rows are simply orphaned.
* ``book_pages`` (the page text the ``book_search`` FTS index covers) holds a
  soft ``book_id``.

This module is the single place that knows the full list. It was previously
open-coded in two places that each knew a different subset: the cleanup sweep in
``services/library_cleanup`` (books only) and migration 0024. The media
cleanup loops knew none of it, so every cleanup run orphaned favorites and tags
for missing maps, tokens, and audio.
"""
from typing import Any, Iterator, Sequence

from sqlalchemy import func, text
from sqlalchemy.orm import Session

from ...models.collections import iter_specs
from ...models import (
    Book,
    CampaignResource,
    Favorite,
    GameSystem,
    GenericMap,
    LeagueResource,
    LeagueResourceShare,
    ResourceTag,
)
from ...models.users import Bookmark
from ..campaigns.map_copies import keep_campaign_copies
from .thumbnails import _section_for_model

# The polymorphic discriminator each collection uses in `favorites.item_type`,
# `resource_tags.resource_type`, and `campaign_resources.resource_type`. These
# are singular where the library folders (and `COLLECTIONS`) are plural, so the
# mapping cannot just reuse the section name.
# SQLite caps host variables per statement (999 by default); chunk below it.
_ID_CHUNK = 400

_ITEM_TYPES: dict[str, str] = {
    spec.section: spec.singular for spec in iter_specs()
}


def item_type_for(model: Any) -> str:
    """The polymorphic type string for ``model``, or "" when it has none.

    ``GameSystem`` is not a collection — it owns no files and has no folder table
    — but it *is* tagged and favorited under ``resource_type="system"``, so it
    needs the same cleanup as the collections. Left out, the cascade behind
    ``GameSystem.books`` deleted a whole shelf while every tag link on it and its
    books survived, which is what made a tag count rows that no longer existed
    (issue #445).
    """
    if model is GameSystem:
        return "system"
    return _ITEM_TYPES.get(_section_for_model(model), "")


def _chunks(ids: Sequence[str]) -> Iterator[list[str]]:
    ids = list(ids)
    for i in range(0, len(ids), _ID_CHUNK):
        yield ids[i : i + _ID_CHUNK]


def purge_search_rows(db: Session, book_ids: Sequence[str]) -> None:
    """Delete the indexed page text of ``book_ids``. Does not commit.

    The rows go from ``book_pages`` through its ``(book_id, page_number)``
    index, and its delete trigger takes them out of the ``book_search`` FTS
    index. One ``IN`` list per :data:`_ID_CHUNK` books keeps each statement
    under SQLite's host-variable limit.
    """
    for chunk in _chunks(book_ids):
        params = {f"id{i}": book_id for i, book_id in enumerate(chunk)}
        placeholders = ", ".join(f":{key}" for key in params)
        db.execute(text(f"DELETE FROM book_pages WHERE book_id IN ({placeholders})"), params)


def purge_references(db: Session, model: Any, record_id: str) -> None:
    """Delete every row pointing at ``record_id`` that no foreign key removes.

    Deliberately does **not** commit: a delete that is later rolled back must not
    have already destroyed the user's bookmarks. The caller owns the transaction.

    Safe to call for a record that has no references — every query is a no-op
    delete — so callers do not need to know what a given record accumulated.
    """
    purge_many_references(db, model, [record_id])


def purge_many_references(
    db: Session, model: Any, record_ids: Sequence[str], *, search: bool = True
) -> None:
    """:func:`purge_references` for many records of one model at once.

    ``search=False`` leaves the books' page text for the caller to delete with
    :func:`purge_search_rows`, so a caller removing many books in several steps
    can drop it in one pass for all of them.
    """
    item_type = item_type_for(model)
    if not item_type or not record_ids:
        return

    if model is GenericMap:
        # Campaigns using a map keep their own copy before its links go, while
        # the file can still be read (issue #578). A map whose file is already
        # gone - the cleanup sweep's case - leaves its map pages showing the
        # missing-map placeholder instead.
        for chunk in _chunks(record_ids):
            keep_campaign_copies(db, db.query(GenericMap).filter(GenericMap.id.in_(chunk)).all())

    if model is Book:
        # Soft reference: no constraint ties book_pages rows to the book, so
        # nothing else will ever collect them.
        if search:
            purge_search_rows(db, record_ids)
        for chunk in _chunks(record_ids):
            db.query(Bookmark).filter(Bookmark.book_id.in_(chunk)).delete(
                synchronize_session=False
            )

    for chunk in _chunks(record_ids):
        db.query(Favorite).filter(
            Favorite.item_type == item_type, Favorite.item_id.in_(chunk)
        ).delete(synchronize_session=False)
        db.query(ResourceTag).filter(
            ResourceTag.resource_type == item_type, ResourceTag.resource_id.in_(chunk)
        ).delete(synchronize_session=False)

        # ORM delete per row rather than a bulk delete: CampaignResourceShare hangs
        # off CampaignResource through a relationship cascade, not a DB constraint,
        # so a bulk delete would leave the shares stranded.
        for resource in (
            db.query(CampaignResource)
            .filter(
                CampaignResource.resource_type == item_type,
                CampaignResource.resource_id.in_(chunk),
            )
            .all()
        ):
            db.delete(resource)
        # A league's books likewise; their shares have no relationship to
        # cascade through, so they go first.
        shared = db.query(LeagueResource.id).filter(
            LeagueResource.resource_type == item_type, LeagueResource.resource_id.in_(chunk)
        )
        db.query(LeagueResourceShare).filter(LeagueResourceShare.resource_id.in_(shared)).delete(
            synchronize_session=False
        )
        db.query(LeagueResource).filter(
            LeagueResource.resource_type == item_type, LeagueResource.resource_id.in_(chunk)
        ).delete(synchronize_session=False)


def purge_system_references(db: Session, system_id: str, *, search: bool = True) -> list[str]:
    """:func:`purge_references` for a system *and* every book it will cascade to.

    ``GameSystem.books`` is ``cascade="all, delete-orphan"``, so deleting a
    system deletes its books through the ORM rather than through the delete paths
    that know to clean up after them. Each book's references have to be collected
    here, before the cascade fires, or they outlive the row that explained them.

    Returns the ids of those books. With ``search=False`` their page text is
    left for the caller to pass to :func:`purge_search_rows`.
    """
    book_ids = [
        book_id for (book_id,) in db.query(Book.id).filter(Book.game_system_id == system_id)
    ]
    purge_many_references(db, Book, book_ids, search=search)
    purge_references(db, GameSystem, system_id)
    return book_ids


def reference_counts(db: Session, model: Any, record_id: str) -> dict[str, int]:
    """How many rows of each kind point at ``record_id``.

    The read-only counterpart to :func:`purge_references`, over the same list.
    Deciding which of two duplicate files to keep turns almost entirely on this —
    "that copy has three bookmarks and two campaign links, this one has none" is
    invisible from the filesystem and is the question the compare view answers.
    """
    item_type = item_type_for(model)
    if not item_type:
        return {}

    counts = {
        "favorites": db.query(Favorite)
        .filter_by(item_type=item_type, item_id=record_id)
        .count(),
        "tags": db.query(ResourceTag)
        .filter_by(resource_type=item_type, resource_id=record_id)
        .count(),
        "campaigns": db.query(CampaignResource)
        .filter_by(resource_type=item_type, resource_id=record_id)
        .count(),
    }
    if model is Book:
        counts["bookmarks"] = db.query(Bookmark).filter_by(book_id=record_id).count()
        counts["leagues"] = (
            db.query(LeagueResource).filter_by(resource_type=item_type, resource_id=record_id).count()
        )
    return counts


def reference_counts_for(
    db: Session, model: Any, record_ids: Sequence[str]
) -> dict[str, dict[str, int]]:
    """:func:`reference_counts` for many records at once, keyed by record id.

    The duplicate review page asks for these counts for every member of every
    group on screen. Done one record at a time that is four COUNT queries each -
    a page of 200 groups issued well over a thousand of them, which is what made
    the list slow to come back. Four grouped queries answer the same question
    regardless of how many records are asked about.

    Every requested id is present in the result, so callers can index the return
    value directly; a record with no references maps to explicit zeros rather
    than to a missing key.
    """
    item_type = item_type_for(model)
    ids = list(dict.fromkeys(record_ids))
    if not item_type:
        # Mirrors reference_counts, which answers {} for a model with no
        # polymorphic type rather than inventing zeroed keys for it.
        return {rid: {} for rid in ids}
    if not ids:
        return {}

    keys = ["favorites", "tags", "campaigns"] + (["bookmarks", "leagues"] if model is Book else [])
    counts: dict[str, dict[str, int]] = {rid: {k: 0 for k in keys} for rid in ids}

    def tally(key: str, rows: Any) -> None:
        for record_id, total in rows:
            if record_id in counts:
                counts[record_id][key] = total

    # Chunked to stay under SQLite's variable limit on a large page.
    for chunk in _chunks(ids):
        tally(
            "favorites",
            db.query(Favorite.item_id, func.count())
            .filter(Favorite.item_type == item_type, Favorite.item_id.in_(chunk))
            .group_by(Favorite.item_id)
            .all(),
        )
        tally(
            "tags",
            db.query(ResourceTag.resource_id, func.count())
            .filter(
                ResourceTag.resource_type == item_type, ResourceTag.resource_id.in_(chunk)
            )
            .group_by(ResourceTag.resource_id)
            .all(),
        )
        tally(
            "campaigns",
            db.query(CampaignResource.resource_id, func.count())
            .filter(
                CampaignResource.resource_type == item_type,
                CampaignResource.resource_id.in_(chunk),
            )
            .group_by(CampaignResource.resource_id)
            .all(),
        )
        if model is Book:
            tally(
                "bookmarks",
                db.query(Bookmark.book_id, func.count())
                .filter(Bookmark.book_id.in_(chunk))
                .group_by(Bookmark.book_id)
                .all(),
            )
            tally(
                "leagues",
                db.query(LeagueResource.resource_id, func.count())
                .filter(
                    LeagueResource.resource_type == item_type,
                    LeagueResource.resource_id.in_(chunk),
                )
                .group_by(LeagueResource.resource_id)
                .all(),
            )
    return counts
