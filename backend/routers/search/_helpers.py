"""Shared search helpers and category prioritization for the search router."""
from html import escape
from typing import Any, Optional

from sqlalchemy import String, cast, or_

from ...models import (
    Audio,
    AudioFolder,
    GenericMap,
    MapFolder,
    Model3D,
    Model3DFolder,
    ResourceTag,
    Tag,
    Token,
    TokenFolder,
)
from ...models.dialect import is_postgres
from ...services import pg_search, tag_service, variants
from ...services.books.explicit import EXPLICIT_BOOK_IDS_SQL
from ...services.media import book_folders
from ...services.search_query import MEDIA_FIELDS, ParsedQuery
from ...services.sql_like import LIKE_ESCAPE, contains, icontains, ilike, starts_with


# Most results a media section of the search returns.
MEDIA_RESULT_LIMIT = 50
# Most folders one query asks for. Each adds two conditions, and SQLite refuses
# an expression nested more than 1,000 deep.
_FOLDERS_PER_QUERY = 200

def _ids_matching_tag(db, resource_type: str, term: str) -> set:
    """Ids of resources of ``resource_type`` whose shared tag matches ``term``.

    Matches the tag's display OR internal value against the ILIKE ``term``
    (``%q%``), so tag search works off the join table rather than the legacy JSON
    column.
    """
    rows = (
        db.query(ResourceTag.resource_id)
        .join(Tag, Tag.id == ResourceTag.tag_id)
        .filter(
            ResourceTag.resource_type == resource_type,
            or_(ilike(Tag.display, term), ilike(Tag.internal, term)),
        )
        .all()
    )
    return {r[0] for r in rows}


# FTS5 snippet() wraps matches in these sentinels rather than literal <mark>
# tags. The snippet's surrounding text comes from a PDF's text layer and is
# untrusted; it is HTML-escaped below before the sentinels are swapped for real
# <mark> tags, so injected markup (e.g. "<script>" in a scanned page) is rendered
# inert while our own highlight markup survives.
#
# The sentinels are private-use-area codepoints (U+E000..): they survive a SQL
# string literal (unlike NUL, which SQLite's driver rejects) and html.escape()
# untouched, and don't occur in real document text. Even if a document did embed
# one, the worst case is a stray (already-escaped) highlight — never markup
# injection, since escaping runs first.
_SNIPPET_OPEN = "\ue000"
_SNIPPET_CLOSE = "\ue001"

# The snippet() column call callers embed in their FTS query. Column index 2 is
# ``content``; ``40`` is the token budget; ``...`` is the ellipsis for truncation.
# Variants (printer-friendly cuts, older versions, gridless maps) collapse into
# their parent entry everywhere else, so search hides them too — one book, one
# result. Applied in SQL rather than in the Python enrichment loop below because
# the FTS LIMIT runs first: filtering afterwards would silently shrink a full
# page of results (issues #304, #306).
#
# A lookup per matching page, not ``IN (SELECT id ...)``: nearly every book is
# visible, so SQLite would list the whole library's ids for each search. It is
# not ``NOT IN (variants)`` either, which would let a page whose book is gone
# use up a place in the LIMIT.
VISIBLE_BOOKS_SQL = (
    "EXISTS (SELECT 1 FROM books "
    "WHERE books.id = book_pages.book_id AND books.variant_parent_id IS NULL)"
)


# Appended to an FTS query when the user has explicit content off. A subquery
# rather than an id list: it holds no request input, and the explicit set can be
# large where the restricted set is small.
EXPLICIT_BOOKS_CLAUSE = f"AND book_id NOT IN ({EXPLICIT_BOOK_IDS_SQL})"


def access_clause(excluded_book_ids) -> tuple[str, dict]:
    """Build the ``AND book_id NOT IN (...)`` fragment hiding restricted books.

    Returns ``(sql, params)``. The ids are emitted as **bound parameters**, one
    per id, never interpolated: these strings come from the database rather than
    the request, but this fragment is spliced into an f-string alongside
    user-supplied search text, and a query builder that interpolates *some* of
    its values is one refactor away from interpolating the wrong one.

    An empty list yields an empty fragment rather than ``NOT IN ()``, which is a
    syntax error in SQLite — and is also the overwhelmingly common case, since
    an unrestricted library excludes nothing and an admin excludes nothing.
    """
    ids = list(excluded_book_ids)
    if not ids:
        return "", {}
    names = [f"excl_{i}" for i in range(len(ids))]
    placeholders = ", ".join(f":{n}" for n in names)
    return (
        f"AND book_id NOT IN ({placeholders})",
        dict(zip(names, ids)),
    )


# book_search indexes book_pages.content (external content, migration 0059), so
# a hit's book and page come from the row it points at. ``book_id`` and
# ``page_number`` exist only on book_pages, so the clauses above can name them
# unqualified; ``content`` is on both, which is why queries match on the table.
SEARCH_FROM_SQL = "FROM book_search JOIN book_pages ON book_pages.id = book_search.rowid"

SNIPPET_SQL = f"snippet(book_search, 0, '{_SNIPPET_OPEN}', '{_SNIPPET_CLOSE}', '...', 40)"


def page_search_sql(db: Any, fts_query: str, where_sql: str, params: dict) -> Optional[str]:
    """The ranked page-text query: ``book_id, page_number, snippet, rank`` rows.

    ``fts_query`` comes from ``search_query.to_fts_query``; ``where_sql`` holds
    the scope and access clauses (``AND ...``, naming ``book_id`` unqualified or
    as ``book_pages.book_id``), applied before the LIMIT so a page never comes
    back short. ``rank`` is lower for a better match on both databases. Values
    are added to ``params``.

    SQLite runs it on the FTS5 index; PostgreSQL on ``book_pages.search``
    (``services.pg_search``), building the snippet only for the rows that
    survive the LIMIT. Returns None when the query holds no term to search for.
    """
    params["query"] = fts_query
    if not is_postgres(db):
        return f"""
            SELECT book_id, page_number, {SNIPPET_SQL} AS snippet, rank
            {SEARCH_FROM_SQL}
            WHERE book_search MATCH :query {where_sql}
            ORDER BY rank
            LIMIT :limit
        """
    del params["query"]
    tsq = pg_search.tsquery(fts_query, params)
    if tsq is None:
        return None
    headline = pg_search.headline_sql("book_pages.content", "q.q")
    return f"""
        WITH q AS (SELECT {tsq} AS q),
        hits AS (
            SELECT book_pages.id, book_id, page_number,
                   ts_rank_cd(book_pages.search, q.q, 1) AS score
            FROM book_pages, q
            WHERE book_pages.search @@ q.q {where_sql}
            ORDER BY score DESC, book_pages.id
            LIMIT :limit
        )
        SELECT hits.book_id, hits.page_number, {headline} AS snippet, -hits.score AS rank
        FROM hits JOIN book_pages ON book_pages.id = hits.id, q
        ORDER BY hits.score DESC, hits.id
    """


def escape_snippet(raw: str) -> str:
    """Make an FTS5 snippet() result safe for dangerouslySetInnerHTML.

    HTML-escapes the whole snippet (the surrounding text is untrusted document
    content), then replaces the escaped highlight sentinels with real
    ``<mark>``/``</mark>`` tags. Returns "" for a None/empty snippet.
    """
    if not raw:
        return ""
    return (
        escape(raw)
        .replace(escape(_SNIPPET_OPEN), "<mark>")
        .replace(escape(_SNIPPET_CLOSE), "</mark>")
    )


# Lower number = shown first in results
_CATEGORY_PRIORITY = {
    "core": 0,
    "supplement": 1,
    "adventure": 2,
    "character-sheet": 3,
    "map": 4,
    "handout": 5,
    "homebrew": 6,
    "magazine": 7,
}


def _media_filter_terms(parsed: ParsedQuery, field_name: str) -> list[str]:
    """Values a media row should match for ``field_name``, honouring aliases.

    ``title:`` and ``filename:`` both land on a media row's filename — a map has
    no title of its own, and "the map called Swamp" is what a user means by
    either word.
    """
    if field_name == "filename":
        return parsed.values("title") + parsed.values("filename")
    return parsed.values(field_name)


# Columns beyond ``filename`` that a ``title:``/``filename:`` term should also
# match on a given collection. Audio carries an embedded track title, which is
# the name a user actually sees in the player, so a title search has to reach it.
_TITLE_ALIAS_COLUMNS = {"audio": "title"}


def _media_terms(parsed: ParsedQuery) -> Optional[dict]:
    """Resolve a parsed query into the terms a media search should apply.

    Returns ``None`` when this query cannot match media at all — a book-only
    filter is in play, or a recognised filter names no media field. That is
    distinct from an empty result: the caller skips the section entirely rather
    than running a query that would return everything.
    """
    if parsed.books_only:
        return None
    if parsed.has_filters:
        used = parsed.metadata_fields
        if not (used & MEDIA_FIELDS):
            return None
        return {
            "filename": _media_filter_terms(parsed, "filename"),
            "tag": parsed.values("tag"),
            "artist": parsed.values("artist"),
            "album": parsed.values("album"),
            # Leftover free text alongside a filter narrows the filename further.
            "free": [parsed.free_text] if parsed.free_text else [],
        }
    if not parsed.free_text:
        return None
    return {"free_any": [parsed.free_text]}


def _tag_ids_for_terms(db, resource_type: str, terms: list[str]) -> set:
    """Union of :func:`_ids_matching_tag` over several terms."""
    ids: set = set()
    for term in terms:
        ids |= _ids_matching_tag(db, resource_type, contains(term))
    return ids


def _media_clauses(db, model, resource_type: str, terms: dict, extra_fields: dict) -> list:
    """Build the AND-ed SQLAlchemy clauses for one media collection.

    ``extra_fields`` maps a field name (``artist``, ``album``) to its column, so
    audio can be filtered on metadata that maps and tokens do not have.
    """
    clauses = []

    # Unprefixed query: filename OR tag OR any of the collection's own metadata.
    for term in terms.get("free_any", []):
        like = contains(term)
        any_of = [
            ilike(model.filename, like),
            model.id.in_(_ids_matching_tag(db, resource_type, like)),
        ]
        for column in extra_fields.values():
            any_of.append(ilike(column, like))
        clauses.append(or_(*any_of))

    alias_column = extra_fields.get(_TITLE_ALIAS_COLUMNS.get(resource_type, ""))
    for term in terms.get("filename", []) + terms.get("free", []):
        like = contains(term)
        name_match = ilike(model.filename, like)
        clauses.append(
            or_(name_match, ilike(alias_column, like)) if alias_column is not None else name_match
        )

    if tag_terms := terms.get("tag"):
        clauses.append(model.id.in_(_tag_ids_for_terms(db, resource_type, tag_terms)))

    for name, column in extra_fields.items():
        if name == _TITLE_ALIAS_COLUMNS.get(resource_type):
            continue  # already applied above, via the filename terms
        for term in terms.get(name, []):
            clauses.append(icontains(column, term))

    return clauses


def _folder_matches(
    db,
    model,
    folder_model,
    terms: dict,
    seen: set,
    limit: int = MEDIA_RESULT_LIMIT,
    visible=None,
) -> list:
    """Rows living under a folder whose path or tags match the query.

    Only applies to the filename-ish terms: a folder has no artist, and matching
    ``artist:`` against a folder path would be a coincidence, not a result.

    One query for many matching folders at once, on the stored ``folder_path``
    and stopped at ``limit`` (issue #221). This used to load every item of each
    matching folder in turn - thousands of full rows for a search that shows
    fifty - which was most of a library-wide search on a large token library.
    """
    words = terms.get("free_any", []) + terms.get("filename", []) + terms.get("free", [])
    words += terms.get("tag", [])
    if not words or limit <= 0:
        return []
    paths: set[str] = set()
    for word in words:
        like = contains(word)
        for (path,) in db.query(folder_model.path).filter(
            or_(
                ilike(folder_model.path, like),
                ilike(cast(folder_model.tags, String), like),
            )
        ):
            paths.add(path)
    if not paths:
        return []
    # Folder records are collection-relative ("Swamps") while folder_path keeps
    # the collection prefix ("maps/Swamps/Bog/"); anything at or below the
    # folder has "/Swamps/" inside its folder_path.
    # A folder read from a book shelf (issue #1008) is keyed by its whole path
    # ("books/D&D 5e/Maps"), which starts the stored folder_path instead.
    folders = _outermost(paths)
    found: list = []
    for start in range(0, len(folders), _FOLDERS_PER_QUERY):
        under = or_(
            *[
                like
                for p in folders[start : start + _FOLDERS_PER_QUERY]
                for like in (
                    model.folder_path.like(contains(f"/{p}/"), escape=LIKE_ESCAPE),
                    model.folder_path.like(starts_with(f"{p}/"), escape=LIKE_ESCAPE),
                )
            ]
        )
        q = db.query(model).filter(under, variants.parent_filter(model))
        if visible is not None:
            q = q.filter(visible)
        if seen:
            q = q.filter(~model.id.in_(seen))
        rows = q.limit(limit - len(found)).all()
        seen.update(row.id for row in rows)
        found += rows
        if len(found) >= limit:
            break
    return found


def _outermost(paths: set[str]) -> list[str]:
    """``paths`` without their outer slashes, less any inside another of them."""
    bare = {p.strip("/") for p in paths}
    return sorted(
        p for p in bare if not any(p[:i] in bare for i, c in enumerate(p) if c == "/")
    )


def _search_media(
    db,
    parsed: ParsedQuery,
    model,
    folder_model,
    resource_type: str,
    *,
    extra_fields: Optional[dict] = None,
    serialize=None,
    hide_explicit: bool = False,
    user: Any = None,
) -> list:
    """Shared body of the map/token/audio searches.

    The three differed only in their model, their folder table, and (for audio)
    a few extra metadata columns; with field filters to thread through all
    three, keeping them as one function is what keeps the filter semantics
    identical across collections.
    """
    terms = _media_terms(parsed)
    if terms is None:
        return []
    extra_fields = extra_fields or {}

    clauses = _media_clauses(db, model, resource_type, terms, extra_fields)
    if not clauses:
        return []
    if hide_explicit and hasattr(model, "is_explicit"):
        clauses.append(model.is_explicit.isnot(True))
    # A row read from a book folder answers to its shelf's restrictions (issue
    # #1008), so a search must not list what the gallery hides.
    visible = book_folders.visible_clause(db, user, model, hide_explicit=hide_explicit)
    if visible is not None:
        clauses.append(visible)

    direct = (
        db.query(model)
        .filter(*clauses, variants.parent_filter(model))
        .limit(MEDIA_RESULT_LIMIT)
        .all()
    )
    seen = {row.id for row in direct}
    extra = _folder_matches(
        db,
        model,
        folder_model,
        terms,
        seen,
        limit=MEDIA_RESULT_LIMIT - len(direct),
        visible=visible,
    )

    results = (direct + extra)[:MEDIA_RESULT_LIMIT]
    tags = tag_service.display_tags_for_resources(db, resource_type, [r.id for r in results])
    return [serialize(row, tags.get(row.id, [])) for row in results]


def _search_maps(
    db, parsed: ParsedQuery, *, hide_explicit: bool = False, user: Any = None
) -> list:
    return _search_media(
        db,
        parsed,
        GenericMap,
        MapFolder,
        "map",
        hide_explicit=hide_explicit,
        user=user,
        serialize=lambda m, tags: {
            "id": m.id,
            "filename": m.filename,
            "relative_path": m.relative_path,
            "has_thumbnail": bool(m.has_thumbnail),
            "tags": tags,
        },
    )


def _search_tokens(
    db, parsed: ParsedQuery, hide_explicit: bool = False, user: Any = None
) -> list:
    return _search_media(
        db,
        parsed,
        Token,
        TokenFolder,
        "token",
        hide_explicit=hide_explicit,
        user=user,
        serialize=lambda t, tags: {
            "id": t.id,
            "filename": t.filename,
            "relative_path": t.relative_path,
            "has_thumbnail": bool(t.has_thumbnail),
            "tags": tags,
        },
    )


def _search_audio(
    db, parsed: ParsedQuery, *, hide_explicit: bool = False, user: Any = None
) -> list:
    return _search_media(
        db,
        parsed,
        Audio,
        AudioFolder,
        "audio",
        hide_explicit=hide_explicit,
        user=user,
        extra_fields={
            "title": Audio.title,
            "artist": Audio.artist,
            "album": Audio.album,
        },
        serialize=lambda a, tags: {
            "id": a.id,
            "filename": a.filename,
            "relative_path": a.relative_path,
            "title": a.title,
            # Either embedded/folder artwork or a UI-set cover gives the row a
            # thumbnail; the artwork endpoint serves whichever is present.
            "has_thumbnail": bool(a.has_artwork or a.cover_image),
            "tags": tags,
        },
    )


def _search_models(db, parsed: ParsedQuery, hide_explicit: bool = False) -> list:
    return _search_media(
        db,
        parsed,
        Model3D,
        Model3DFolder,
        "model",
        hide_explicit=hide_explicit,
        serialize=lambda m, tags: {
            "id": m.id,
            "filename": m.filename,
            "relative_path": m.relative_path,
            "has_thumbnail": bool(m.has_thumbnail),
            "tags": tags,
        },
    )
