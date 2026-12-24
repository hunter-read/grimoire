"""Book metadata matching for the search API (issue #343).

Complements the FTS5 page-text search in ``core.py``. Where that answers "which
page mentions this?", this answers "do I own this?" — matching a book's own
title, authors, publisher, system, category, tags, and identifiers (ISBN,
product code) rather than the text inside it.

The two run side by side on every unscoped search: a bare query matches titles
*and* page text, and title matches are returned separately so the client can pin
them above the page hits. A ``field:`` filter suppresses the text half entirely
(see ``services.search_query.ParsedQuery.content_query``).
"""
from __future__ import annotations

from typing import Any, Optional

from sqlalchemy import String, case, cast, func, or_
from sqlalchemy.orm import Session

from ..models import Book, GameSystem, ResourceTag, Tag
from ..models.dialect import is_postgres
from . import access_control, book_links, tag_service, variants
from .books.explicit import not_explicit_clause
from .search_query import BOOK_FIELDS, ParsedQuery, year_bounds
from .systems import visible_systems_by_id
from .sql_like import contains, icontains, ilike, iequals, starts_with

# Ceiling on title-match rows. Generous relative to what a person reads, but
# bounded so a one-letter filter (``language:e``) cannot select the library.
TITLE_MATCH_LIMIT = 50


def _system_clause(term: str) -> Any:
    """A system whose name holds ``term``, or whose slug is or holds it.

    A punctuated name's slug ends in a hash of the name (``system_slugs``), so
    a short term like ``5e`` would match those six characters on unrelated
    systems. Only a term that reads as a slug - one with a hyphen - is looked for
    inside slugs; any other matches a whole slug or the name.
    """
    if "-" in term:
        return or_(icontains(GameSystem.name, term), icontains(GameSystem.slug, term))
    return or_(icontains(GameSystem.name, term), iequals(GameSystem.slug, term))


def _tagged_book_ids(db: Session, terms: list[str]) -> set[str]:
    """Book ids carrying a tag matching any of ``terms`` (substring, ILIKE)."""
    clauses = []
    for term in terms:
        like = contains(term)
        clauses.append(or_(ilike(Tag.display, like), ilike(Tag.internal, like)))
    if not clauses:
        return set()
    rows = (
        db.query(ResourceTag.resource_id)
        .join(Tag, Tag.id == ResourceTag.tag_id)
        .filter(ResourceTag.resource_type == "book", or_(*clauses))
        .all()
    )
    return {r[0] for r in rows}


def _json_list_clause(column: Any, term: str) -> Any:
    """Substring match against a JSON list column (``authors``, ``artists``).

    These are stored as JSON arrays rather than a join table, so the match is a
    cast-to-text ILIKE. It can in principle match JSON punctuation, but a term
    of ``["`` is not a search anyone runs, and the alternative — a join table
    migration for two rarely-filtered fields — is not worth the cost.
    """
    return icontains(cast(column, String), term)


def _any_of(column_clause_builder: Any, terms: list[str]) -> Any:
    """OR together one clause per value of a repeated field."""
    return or_(*[column_clause_builder(t) for t in terms])


def apply_field_filters(
    db: Session,
    query: Any,
    parsed: ParsedQuery,
    user: Any,
    category_column: Optional[Any] = None,
) -> Optional[Any]:
    """AND every recognised book filter onto ``query``.

    ``user`` is who is searching: ``system:`` matches only the systems they can
    see, so a book that is open inside a hidden system cannot be used to spell
    out that system's name a letter at a time.

    ``category_column`` is what ``category:`` matches, the book's own category
    when omitted. Searching one system's shelf passes
    ``book_links.shelf_category``, so a linked book matches the category it
    stands under there (issue #1062).

    Returns ``None`` when a filter cannot possibly match a book (a ``year:``
    range that is empty, say), so the caller can skip the query entirely rather
    than run one guaranteed to return nothing.
    """
    for field_name, values in parsed.filters.items():
        if field_name == "text":
            continue  # handled by FTS, not here
        elif field_name == "title":
            query = query.filter(_any_of(lambda t: icontains(Book.title, t), values))
        elif field_name == "author":
            query = query.filter(_any_of(lambda t: _json_list_clause(Book.authors, t), values))
        elif field_name == "artist":
            query = query.filter(_any_of(lambda t: _json_list_clause(Book.artists, t), values))
        elif field_name == "publisher":
            query = query.filter(_any_of(lambda t: icontains(Book.publisher, t), values))
        elif field_name == "category":
            column = Book.category if category_column is None else category_column
            query = query.filter(_any_of(lambda t: icontains(column, t), values))
        elif field_name == "isbn":
            query = query.filter(_any_of(lambda t: icontains(Book.isbn, t), values))
        elif field_name == "code":
            query = query.filter(_any_of(_product_code_clause, values))
        elif field_name == "language":
            query = query.filter(_any_of(lambda t: icontains(Book.language, t), values))
        elif field_name == "description":
            query = query.filter(_any_of(lambda t: icontains(Book.description, t), values))
        elif field_name == "filename":
            query = query.filter(_any_of(lambda t: icontains(Book.filename, t), values))
        elif field_name == "system":
            # Match the system by name or slug. A subquery rather than a join so
            # repeated filters stay composable and books with no system simply
            # fail the IN rather than dropping out of a join.
            sub = access_control.visible_systems(
                db,
                db.query(GameSystem.id).filter(_any_of(_system_clause, values)),
                user,
            )
            query = query.filter(Book.game_system_id.in_(sub))
        elif field_name == "tag":
            ids = _tagged_book_ids(db, values)
            if not ids:
                return None
            query = query.filter(Book.id.in_(ids))
        elif field_name == "year":
            low, high = year_bounds(values)
            if low is not None and high is not None and low > high:
                return None
            if low is not None:
                query = query.filter(Book.year >= low)
            if high is not None:
                query = query.filter(Book.year <= high)
    return query


def _compact(column: Any) -> Any:
    """``column`` with spaces and hyphens removed, for separator-blind matching."""
    return func.replace(func.replace(column, " ", ""), "-", "")


def _product_code_clause(term: str) -> Any:
    """Substring match on the product code, ignoring spaces and hyphens.

    Publishers print one code several ways - "TSR 9247" on the cover, "TSR9247"
    in a store listing, "DDAL05-01" beside "DDAL0501" - so both sides are
    compacted before comparing (issue #479). A term that is nothing but
    separators compacts to "" and would match every coded book, so it is kept
    as typed instead.
    """
    compact = term.replace(" ", "").replace("-", "") or term
    return icontains(_compact(Book.product_code), compact)


def free_text_clause(term: str) -> Any:
    """What a bare (unprefixed) query matches on a book row.

    Title first and foremost — that is what someone typing "Avatar" means — plus
    the filename, so a book whose title never got cleaned up is still findable
    by the name on disk, and the product code, so the code printed on a cover
    finds the book it belongs to (issue #479).
    """
    like = contains(term)
    return or_(
        ilike(Book.title, like),
        ilike(Book.filename, like),
        _product_code_clause(term),
    )


def search_book_metadata(
    db: Session,
    parsed: ParsedQuery,
    user: Any,
    *,
    system_id: Optional[str] = None,
    limit: int = TITLE_MATCH_LIMIT,
    hide_explicit: bool = False,
) -> list[dict]:
    """Books whose own metadata matches the query, best match first.

    Access-restricted books are filtered inside the query via
    ``access_control.visible_books`` rather than afterwards, for the same reason
    the FTS branches do it: the LIMIT runs first, so a post-filter would return a
    short page whose length leaks how many restricted books matched.
    """
    # A filter naming only media fields (``album:``, ``artist:``) describes
    # nothing a book has. Returning an unfiltered book list would answer a
    # question nobody asked — and, since the filter loop below simply skips
    # fields it does not handle, that is exactly what an unguarded query does.
    if parsed.has_filters and not (parsed.metadata_fields & BOOK_FIELDS):
        return []

    query = db.query(Book).filter(variants.parent_filter(Book))
    if system_id:
        # The system's shelf, books linked onto it included (issue #446).
        query = query.filter(book_links.on_shelf(system_id))

    if parsed.has_filters:
        # A link's category belongs to its system: matched only when the
        # searcher can see that system, the book's own otherwise.
        category = (
            book_links.shelf_category(system_id)
            if system_id and visible_systems_by_id(db, [system_id], user)
            else None
        )
        filtered = apply_field_filters(db, query, parsed, user, category)
        if filtered is None:
            return []
        query = filtered
        # A filtered query may still carry free text ("title:avatar legends"):
        # treat the leftovers as an additional title constraint rather than
        # dropping them, which would silently widen the search.
        if parsed.free_text and parsed.metadata_fields:
            query = query.filter(free_text_clause(parsed.free_text))
    elif parsed.free_text:
        query = query.filter(free_text_clause(parsed.free_text))
    else:
        return []

    query = access_control.visible_books(db, query, user)
    if hide_explicit:
        query = query.filter(not_explicit_clause())
    # Ranked in SQL before the LIMIT: when more books match than the limit
    # allows, the ones kept must be the best matches, not whichever rows the
    # database happened to return first - an exact title could otherwise be
    # cut before it was ranked.
    books = query.order_by(*_title_order(db, parsed)).limit(limit).all()

    # The SQL order chooses the rows; this settles their order with Python's
    # Unicode lower(), which SQLite's ASCII-only lower() only approximates.
    ranked = sorted(books, key=lambda b: _title_rank(b, parsed))
    return _serialize(db, ranked, user)


def _rank_needle(parsed: ParsedQuery) -> str:
    """The text a title is ranked against: the ``title:`` values, else free text."""
    return (" ".join(parsed.values("title")) or parsed.free_text).strip()


def _title_order(db: Session, parsed: ParsedQuery) -> list[Any]:
    """ORDER BY terms putting rows in :func:`_title_rank` order, in SQL.

    Exact title, then prefix, then anything else, then alphabetical by
    lowercased title, then id so the cut at the LIMIT is stable. Exact and
    prefix use the same case-insensitive match the WHERE clause does (ILIKE on
    PostgreSQL, ASCII-folding LIKE on SQLite), and the prefix pattern escapes
    the user's ``%``/``_``. The alphabetical key sorts by code point on both
    engines (PostgreSQL's "C" collation; SQLite's default is already binary),
    matching Python's string order rather than a locale's.
    """
    title = func.coalesce(Book.title, "")
    folded = func.lower(title)
    alphabetical = folded.collate("C") if is_postgres(db) else folded
    needle = _rank_needle(parsed)
    if not needle:
        return [alphabetical, Book.id]
    rank = case(
        (iequals(title, needle), 0),
        (ilike(title, starts_with(needle)), 1),
        else_=2,
    )
    return [rank, alphabetical, Book.id]


def _title_rank(book: Book, parsed: ParsedQuery) -> tuple:
    """Sort key: exact title, then prefix, then substring, then alphabetical.

    A search for "Avatar" should put "Avatar Legends" above "The Art of Avatar",
    and an exact title above both. :func:`_title_order` is the same ranking in
    SQL, which picks the rows this then orders.
    """
    title = (book.title or "").lower()
    n = _rank_needle(parsed).lower()
    if not n:
        return (3, title)
    if title == n:
        return (0, title)
    if title.startswith(n):
        return (1, title)
    return (2, title)


def _serialize(db: Session, books: list[Book], user: Any) -> list[dict]:
    ids = [b.id for b in books]
    tags = tag_service.display_tags_for_resources(db, "book", ids)
    systems = visible_systems_by_id(db, (b.game_system_id for b in books), user)
    return [
        {
            "id": b.id,
            "title": b.title,
            "game_system": systems[b.game_system_id].name if b.game_system_id in systems else "",
            "game_system_id": b.game_system_id if b.game_system_id in systems else "",
            "category": b.category,
            "authors": list(b.authors or []),
            "publisher": b.publisher or "",
            "product_code": b.product_code or "",
            "year": b.year,
            "page_count": b.page_count or 0,
            "has_thumbnail": bool(b.has_thumbnail),
            "tags": tags.get(b.id, []),
        }
        for b in books
    ]
