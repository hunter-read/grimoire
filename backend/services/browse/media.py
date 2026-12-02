"""Paged, server-side browsing of the media galleries (issue #221).

Maps, tokens, audio and 3D models used to arrive whole - every row streamed to
the browser, which then filtered, sorted and grouped by folder. On a library of
a few hundred thousand files that is tens of megabytes before the search box
sees everything. Here the same filters, sorts and folder grouping run in SQL,
and the gallery asks for one folder's items, or one page of the flat list, at a
time.

One :class:`MediaBrowse` describes what the gallery is showing. ``query`` turns
it into the filtered row query, :func:`page` slices and orders it, and
:func:`groups` returns the folder structure with per-folder counts - all three
reading the same filters, so a folder's count always matches what opening it
lists.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from types import SimpleNamespace
from typing import Any, Optional

from sqlalchemy import false, func, literal_column, nullslast, or_, select
from sqlalchemy.orm import Query, Session

from ...clock import to_naive_utc
from ...models import Favorite
from ...models.collections import COLLECTIONS
from ...models.dialect import is_postgres
from ..search_query import MEDIA_FIELDS, parse_query
from .. import variants
from ..media import book_folders
from .paths import folder_column, media_exact_clause, media_prefixes, media_relative_folder
from .tag_query import TagMatcher
from ..sql_like import contains, icontains, ilike

# Accepted ``sort`` values. ``path`` is folder order (the grouped gallery's
# reading order); the rest are the gallery's sort menu.
# ``track`` is album order - folder, then disc and track number, then name - for
# collections that read those tags (audio, issue #494); elsewhere it is ``path``.
SORTS = frozenset({"path", "name", "size", "added_at", "title", "duration", "track"})

# The sorts the jump index (:meth:`MediaBrowser.index`) follows: the first letter
# of the stored natural key, or the month an item was added. The others - size,
# duration, album order - have no landmarks a reader would jump between.
INDEXED_SORTS = frozenset({"name", "added_at"})


def index_letter(sort_key: Optional[str]) -> str:
    """The rail letter for a stored natural sort key: its first letter, or ``#``.

    The key is already case- and accent-folded (``models/browse.natural_key``),
    so "Élan" and "elan" both land on ``E``; digits (stored length-prefixed) and
    punctuation share ``#``. A letter from another script keeps its own entry.
    """
    if sort_key and sort_key[0].isalpha():
        return sort_key[0].upper()
    return "#"


@dataclass
class MediaBrowse:
    """What a gallery is showing: its filters and its order."""

    q: str = ""
    tags: list = field(default_factory=list)
    favorites: bool = False
    added_since: Optional[datetime] = None
    # Exact folder, collection-relative ("" is the collection root); None for
    # the whole collection.
    folder: Optional[str] = None
    sort: str = "path"
    order: str = "asc"
    # Collection-specific clauses on top (the map list's ``map_type``).
    extra: list = field(default_factory=list)


def rowid(model: Any, db: Session) -> Any:
    """The last-resort tie-break for ``model``'s sorts.

    SQLite's rowid, the implicit last column of every index there, so the sort
    stays an index walk. PostgreSQL has no rowid; the primary key does the same
    job (every row has a distinct one).
    """
    if is_postgres(db):
        return model.id
    return literal_column(f"{model.__tablename__}.rowid")


class MediaBrowser:
    """Builds the browse queries for one collection and one user."""

    def __init__(self, db: Session, resource_type: str, user: Any, *, hide_explicit: bool):
        """``user`` is the caller (anything with ``id`` and ``role``); a bare id
        string is read as a user with no role, which sees what a player sees."""
        self.db = db
        self.resource_type = resource_type
        self.model = COLLECTIONS[resource_type].model
        self.user = SimpleNamespace(id=user, role=None) if isinstance(user, str) else user
        self.user_id = self.user.id
        self.hide_explicit = hide_explicit
        self._prefixes: Optional[list[str]] = None
        self._tags: Optional[TagMatcher] = None

    # -- building blocks -----------------------------------------------------

    @property
    def prefixes(self) -> list[str]:
        """The collection's top-level directory as stored (``tokens/``, ``Tokens/``).

        Book shelf folders feeding the gallery (issue #1008) are not among
        them: theirs is the whole path, see ``paths.media_starts``.
        """
        if self._prefixes is None:
            self._prefixes = media_prefixes(
                self.db, self.model, [variants.parent_filter(self.model)]
            )
        return self._prefixes

    @property
    def tag_matcher(self) -> TagMatcher:
        if self._tags is None:
            self._tags = TagMatcher(self.db, self.resource_type, self.model, folder_tags=True)
        return self._tags

    def _folders_matching(self, text: str) -> list[str]:
        """Stored folders whose collection-relative path contains ``text``.

        Matched against the distinct folder list in Python rather than with a
        LIKE over every row's path.
        """
        needle = text.lower()
        return [
            f for f in self.tag_matcher.all_folders() if needle in media_relative_folder(f).lower()
        ]

    def _name_columns(self) -> list:
        """Columns a ``title:``/free-text search matches as the item's name."""
        cols = [self.model.filename]
        if hasattr(self.model, "title"):
            cols.append(self.model.title)
        return cols

    def _search_clause(self, raw: str) -> Any:
        """The search box, with the main search's ``field:value`` syntax.

        Bare text matches the name, the folder path, or a tag (own or a
        folder's) - what the gallery's client-side search matched. A field
        filter narrows to that field: ``tag:``, ``title:``/``filename:``, and
        ``artist:``/``album:`` where the collection has them. A book-only field
        (``author:``, ``year:``...) describes nothing a gallery item has, so it
        matches nothing rather than being ignored.
        """
        parsed = parse_query(raw)
        clauses = []
        if parsed.free_text:
            text = parsed.free_text
            like = contains(text)
            any_of = [ilike(c, like) for c in self._name_columns()]
            folders = self._folders_matching(text)
            if folders:
                any_of.append(self.tag_matcher.in_folders(folders))
            any_of.append(self.tag_matcher.like(text))
            clauses.append(or_(*any_of))
        for name, values in parsed.filters.items():
            if name not in MEDIA_FIELDS:
                return false()
            if name in ("title", "filename"):
                columns = self._name_columns()
                clauses.append(or_(*[icontains(c, v) for v in values for c in columns]))
            elif name == "tag":
                clauses.append(or_(*[self.tag_matcher.like(v) for v in values]))
            else:  # artist / album
                column = getattr(self.model, name, None)
                if column is None:
                    return false()
                clauses.append(or_(*[icontains(column, v) for v in values]))
        return clauses

    # -- queries -------------------------------------------------------------

    def query(self, params: MediaBrowse, *, columns: Optional[list] = None) -> Query:
        """The filtered rows (unordered), or ``columns`` of them."""
        model = self.model
        q = self.db.query(*columns) if columns else self.db.query(model)
        q = q.filter(variants.parent_filter(model))
        if self.hide_explicit and hasattr(model, "is_explicit"):
            q = q.filter(model.is_explicit != True)  # noqa: E712
        # Rows read from a book folder answer to that shelf's restrictions, and
        # its explicit flag. Maps and audio have no flag of their own, so their
        # routes pass ``hide_explicit=False``: the preference is looked up then.
        shelf = book_folders.visible_clause(
            self.db,
            self.user,
            model,
            hide_explicit=self.hide_explicit if hasattr(model, "is_explicit") else None,
        )
        if shelf is not None:
            q = q.filter(shelf)
        if params.favorites:
            favs = select(Favorite.item_id).where(
                Favorite.user_id == self.user_id, Favorite.item_type == self.resource_type
            )
            q = q.filter(model.id.in_(favs))
        if params.added_since is not None:
            q = q.filter(model.added_at >= to_naive_utc(params.added_since))
        if params.tags:
            q = q.filter(self.tag_matcher.clause(params.tags))
        if params.q and params.q.strip():
            search = self._search_clause(params.q)
            q = q.filter(*search) if isinstance(search, list) else q.filter(search)
        if params.folder is not None:
            q = q.filter(media_exact_clause(model, self.prefixes, params.folder))
        if params.extra:
            q = q.filter(*params.extra)
        return q

    def order_by(self, params: MediaBrowse) -> list:
        """ORDER BY terms for ``params.sort``, ties broken to match an index.

        Every sort is made total (so pages never overlap or skip), and each
        tie-break follows the column order of the index that serves that sort -
        ``models/media.py``'s ``_browse_indexes``. Matching it exactly lets
        SQLite read a page straight off the index; a tie-break the index does
        not end in (the ``id``, say) makes it sort every preceding row instead,
        which at offset 150k cost a third of a second to two seconds. The size
        and date indexes end in ``sort_name`` and then, as every SQLite index
        does, the rowid.
        """
        model = self.model
        desc = params.order == "desc"

        def directed(*columns: Any) -> list:
            return [c.desc() if desc else c.asc() for c in columns]

        sort = params.sort if params.sort in SORTS else "path"
        folder = folder_column(model)
        if sort == "name":
            return directed(model.sort_name, folder, model.filename, model.id)
        if sort == "track" and hasattr(model, "track_number"):
            # Untagged files (0) sort ahead of numbered ones and then by name,
            # so a folder with no tags reads exactly as the ``path`` order.
            return directed(
                folder,
                model.disc_number,
                model.track_number,
                model.sort_name,
                model.filename,
                model.id,
            )
        if sort in ("path", "track"):
            return directed(folder, model.sort_name, model.filename, model.id)
        tail = directed(model.sort_name, rowid(model, self.db))
        if sort == "added_at":
            # Undated items (added before tracking began) last either way.
            return [nullslast(*directed(model.added_at)), *tail]
        if sort == "title" and hasattr(model, "title"):
            title = func.coalesce(func.nullif(model.title, ""), model.filename)
            # Case-insensitive: SQLite's NOCASE collation, lower() on PostgreSQL
            # (which has no NOCASE).
            folded = func.lower(title) if is_postgres(self.db) else title.collate("NOCASE")
            return [*directed(folded), *tail]
        column = {"size": model.file_size, "duration": getattr(model, "duration", None)}.get(sort)
        if column is None:
            return directed(model.sort_name, folder, model.filename, model.id)
        return [*directed(column), *tail]

    def page(self, params: MediaBrowse, limit: int, offset: int) -> tuple[int, list]:
        """``(total, rows)``: the matching count and one ordered page of rows."""
        q = self.query(params)
        total = q.order_by(None).count()
        rows = q.order_by(*self.order_by(params)).offset(offset).limit(limit).all()
        return total, rows

    def groups(self, params: MediaBrowse) -> tuple[int, list[dict]]:
        """``(total, [{path, count}])``: every folder holding matching items.

        ``path`` is collection-relative, ``""`` for items at the collection
        root. Grouped from the indexed folder expression, then merged by
        relative path, since a library can hold the same tree under two casings
        of the top-level directory.
        """
        column = folder_column(self.model)
        rows = (
            self.query(params, columns=[column, func.count(literal_column("*"))])
            .group_by(column)
            .all()
        )
        merged: dict[str, int] = {}
        for folder, count in rows:
            path = media_relative_folder(folder or "")
            merged[path] = merged.get(path, 0) + count
        groups = [{"path": p, "count": n} for p, n in sorted(merged.items())]
        return sum(merged.values()), groups

    def index(self, params: MediaBrowse) -> list[dict]:
        """Where each letter (or added month) starts in the flat list.

        ``[{key, label, count, offset}]`` in display order: each run of items
        sharing a first letter (``name``) or an added month (``added_at``), how
        many it holds, and its offset in what :meth:`page` returns for the same
        params - so the gallery can open the list right there. Any other sort
        returns no entries.

        The runs come from one grouped count over an indexed column. The stored
        sort key is compared as raw code points (SQLite's binary text, ``C`` on
        PostgreSQL), so sorting the groups by their first character in Python
        gives the same order the list query does.
        """
        if params.sort not in INDEXED_SORTS:
            return []
        model = self.model
        desc = params.order == "desc"
        if params.sort == "name":
            column = func.substr(model.sort_name, 1, 1)
        elif is_postgres(self.db):
            column = func.to_char(model.added_at, "YYYY-MM")
        else:
            column = func.strftime("%Y-%m", model.added_at)
        rows = (
            self.query(params, columns=[column, func.count(literal_column("*"))])
            .group_by(column)
            .all()
        )
        counts: dict[str, int] = {}
        undated = 0
        for raw, count in rows:
            if params.sort == "added_at" and not raw:
                undated += count
                continue
            counts[raw or ""] = counts.get(raw or "", 0) + count
        runs: list[tuple[str, int]] = []
        for raw, count in sorted(counts.items(), reverse=desc):
            label = index_letter(raw) if params.sort == "name" else raw
            # Adjacent groups that share a label are one run ("1" and "(" are
            # both "#"); a label seen again further on is a run of its own.
            if runs and runs[-1][0] == label:
                runs[-1] = (label, runs[-1][1] + count)
            else:
                runs.append((label, count))
        if undated:
            # Undated items sort last whichever way (``order_by``).
            runs.append(("", undated))
        entries = []
        offset = 0
        seen: dict[str, int] = {}
        for label, count in runs:
            repeat = seen.get(label, 0)
            seen[label] = repeat + 1
            key = label if not repeat else f"{label}~{repeat}"
            entries.append({"key": key, "label": label, "count": count, "offset": offset})
            offset += count
        return entries
