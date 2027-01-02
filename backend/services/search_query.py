"""Field-scoped query parsing for the search API (issue #343).

A search box that only ever matched indexed page text made "do I own this book?"
the one question it could not answer: typing a title returned every page that
happened to mention it, and the book itself was nowhere near the top. This module
adds a ``field:value`` prefix syntax — ``title:avatar``, ``author:"Ben Robbins"``,
``tag:dungeon`` — so a query can name what it is searching over.

The parse is deliberately forgiving. An unknown prefix (``foo:bar``) is *not* an
error: it falls through to the free-text terms, because a colon is ordinary
punctuation in book titles ("Vaesen: Nordic Horror") and a search box that
rejects a title is worse than one that searches for it literally.

Two rules drive everything downstream:

* **A metadata filter suppresses content search.** ``title:avatar`` searches book
  titles, never page text — that is the entire point of the issue. Only free
  text (or an explicit ``text:``/``content:``) reaches FTS5.
* **Filters are ANDed, values within a repeated field are ORed.** ``system:pbta
  category:core`` narrows; ``tag:forest tag:swamp`` widens.
"""
from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from itertools import zip_longest
from typing import Optional


# Every accepted prefix, mapped to its canonical field name. Aliases exist where
# users will reasonably reach for a different word than the schema uses
# ("system" is the field, but "game" reads naturally in a search box).
FIELD_ALIASES: dict[str, str] = {
    "title": "title",
    "name": "title",
    "author": "author",
    "authors": "author",
    "artist": "artist",
    "artists": "artist",
    "publisher": "publisher",
    "system": "system",
    "game": "system",
    "category": "category",
    "tag": "tag",
    "tags": "tag",
    "year": "year",
    "isbn": "isbn",
    # The publisher's catalogue number (issue #479). "sku" and "code" are the
    # words a store listing and a cover actually use.
    "code": "code",
    "sku": "code",
    "product_code": "code",
    "language": "language",
    "lang": "language",
    "description": "description",
    "desc": "description",
    "album": "album",
    "filename": "filename",
    "file": "filename",
    "text": "text",
    "content": "text",
    "page": "text",
}

# Fields that only a book can satisfy. When one is used, the maps/tokens/audio
# sections are suppressed entirely rather than returned unfiltered — a query
# saying "author:gygax" is asking about books, and a full list of every map
# would read as though the filter had been ignored.
BOOK_ONLY_FIELDS = frozenset(
    {
        "author",
        "publisher",
        "category",
        "year",
        "isbn",
        "code",
        "language",
        "description",
        "text",
    }
)

# Fields a book row can match. The complement of the media-only fields
# (``album``, ``artist``): a filter naming none of these describes nothing a
# book has, and must return no books rather than an unfiltered list.
BOOK_FIELDS = frozenset(
    {
        "title",
        "author",
        "artist",
        "publisher",
        "system",
        "category",
        "tag",
        "year",
        "isbn",
        "code",
        "language",
        "description",
        "filename",
    }
)

# Fields a map/token/audio row can match. ``title`` maps onto a filename (and an
# audio track's embedded title), which is why a bare ``title:`` search still
# turns up the map you were thinking of.
MEDIA_FIELDS = frozenset({"title", "tag", "filename", "artist", "album"})

# Split on whitespace, keeping "quoted phrases" (single or double) as one token.
# Group 1 is a field prefix, groups 2/3/4 the double-quoted, single-quoted, and
# bare value forms respectively.
_TOKEN_RE = re.compile(
    r"""
    (?:(?P<field>[A-Za-z_]+):)?      # optional field prefix
    (?: "(?P<dq>[^"]*)"              # "double quoted value"
      | '(?P<sq>[^']*)'              # 'single quoted value'
      | (?P<bare>\S+)                # bare-word value
    )
    """,
    re.VERBOSE,
)


# FTS5 bareword syntax treats plenty of ordinary punctuation as operators: a
# hyphen introduces a column filter ("coverage-compendium" -> "no such column"),
# "&" is a syntax error, and a trailing AND/OR/NEAR is an incomplete expression.
# Real book titles are full of all three ("D&D", "Star Wars - Edge of the
# Empire"), so an unquoted user string reaching MATCH is a 500 waiting to happen.
_FTS_BAREWORD = re.compile(r"^[A-Za-z0-9_]+$")

# FTS5's boolean keywords are barewords, so quoting punctuation alone still
# leaves "trailing AND" a syntax error. They are kept as operators where they
# are well-formed — "fireball OR lightning" is a genuinely useful query — and
# quoted into literals only where FTS5 would reject them: leading, trailing, or
# adjacent to another operator, which is always a half-typed query rather than
# an intended one.
_FTS_OPERATORS = frozenset({"AND", "OR", "NOT", "NEAR"})

# The longest search box string the API takes, and the most terms (operators
# included) that reach the full-text index. Unbounded, a long query fails inside
# the database rather than matching nothing: FTS5 refuses an expression nested
# more than 256 deep - a chain of NOTs nests one level per term - and
# PostgreSQL runs out of stack building the tsquery for a few thousand. No real
# search needs anywhere near either; terms past the cap are dropped.
MAX_QUERY_LENGTH = 500
MAX_FTS_TERMS = 64
# The most field filters (``tag:``, ``system:`` …) one query keeps, all fields
# together. Each becomes a clause of its own, and SQLite refuses an expression
# past a fixed depth; a search with this many is already far past useful.
MAX_FILTER_TERMS = 64

# Words so common that finding them in page text means scoring most of the
# library's pages, for a result that says nothing. Typed bare they are left out
# of the page-text search (see ``ParsedQuery.content_query``). Kept short on
# purpose: "will", "not" and "all" are common too, but they are also game terms.
COMMON_WORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "in",
        "is",
        "it",
        "of",
        "on",
        "or",
        "that",
        "the",
        "this",
        "to",
        "was",
        "with",
    }
)

# Punctuation around a word, which the full-text index does not see: "the," is
# the same search as "the".
_EDGE_PUNCTUATION = re.compile(r"^[\W_]+|[\W_]+$")


def _is_prefix_term(token: str) -> bool:
    """Whether ``token`` is a prefix search, such as ``fire*``."""
    return token.endswith("*") and bool(_FTS_BAREWORD.fullmatch(token[:-1]))


def _is_common_word(token: str) -> bool:
    """Whether a bare ``token`` is one of ``COMMON_WORDS``. ``the*`` is not."""
    if _is_prefix_term(token):
        return False
    return _EDGE_PUNCTUATION.sub("", token).lower() in COMMON_WORDS


def to_fts_query(raw: str | Sequence[str], as_typed: Optional[Sequence[bool]] = None) -> str:
    """Turn user text into an FTS5 expression that cannot be a syntax error.

    Each token becomes a quoted phrase unless it is a plain bareword, which is
    left alone so FTS5 prefix search (``fire*``) keeps working. Embedded double
    quotes are doubled, per FTS5 string escaping.

    Pass a sequence to state the token boundaries yourself; a plain string is
    split on whitespace, which cannot represent a phrase. That distinction is
    the fix for issue #473: a quoted ``"lucky feat"`` survives the parse as one
    token, and re-splitting it here turned it back into an implicit AND. A token
    holding whitespace can only have come from a quoted phrase — a bare one is
    ``\\S+`` by construction — so it fails the bareword test and is quoted into
    an FTS5 phrase by the same branch that already handles ``D&D``.

    Quoting loses the boolean operators, which is the right trade: a search box
    that 500s on "D&D" is broken in a way that a search box which takes "AND"
    literally is not.

    Only the first ``MAX_FTS_TERMS`` tokens are kept (see there).

    ``as_typed`` turns on leaving out ``COMMON_WORDS``. It says, for each token
    of a sequence, whether that token must be searched for whatever it is
    (because it was quoted, say). A common word beside a working operator stays
    too: dropping it would leave the operator joining different terms. Returns
    "" when no other word is left.
    """
    if not raw:
        return ""
    raw_tokens = raw.split() if isinstance(raw, str) else [t for t in raw if t]
    operator_at = [t.upper() in _FTS_OPERATORS for t in raw_tokens]

    tokens = []
    for i, token in enumerate(raw_tokens):
        if operator_at[i]:
            # Well-formed only with a non-operator term on both sides.
            has_left = i > 0 and not operator_at[i - 1]
            has_right = i + 1 < len(raw_tokens) and not operator_at[i + 1]
            tokens.append(token if has_left and has_right else f'"{token}"')
        elif _is_prefix_term(token) and token[:-1] in _FTS_OPERATORS:
            # "NOT*" is a prefix search, but FTS5 reads the operator first. It
            # only knows them in capitals, and the index ignores case.
            tokens.append(token.lower())
        elif _FTS_BAREWORD.fullmatch(token) or _is_prefix_term(token):
            tokens.append(token)
        else:
            escaped = token.replace('"', '""')
            tokens.append(f'"{escaped}"')
    if as_typed is not None:
        tokens = _without_common_words(raw_tokens, tokens, as_typed)
    if len(tokens) > MAX_FTS_TERMS:
        # Capped last, so dropped words use up no places. An operator left
        # dangling at the cut is quoted into a literal like any other.
        tokens = tokens[:MAX_FTS_TERMS]
        if tokens[-1].upper() in _FTS_OPERATORS:
            tokens[-1] = f'"{tokens[-1]}"'
    return " ".join(tokens)


def _without_common_words(
    raw_tokens: Sequence[str], tokens: list[str], as_typed: Sequence[bool]
) -> list[str]:
    """``tokens`` less the common words, or [] when no other word is left.

    Works on the finished FTS5 ``tokens``, where an operator that would be a
    syntax error is already a quoted literal, so dropping its neighbour cannot
    turn it back into an operator.
    """

    def is_operator(i: int) -> bool:
        # Uppercase only: FTS5 reads a lowercase "and" as the word. NEAR is
        # missing because without its brackets FTS5 reads that as a word too.
        return 0 <= i < len(tokens) and tokens[i] in ("AND", "OR", "NOT")

    kept = []
    has_word = False
    for i, (raw_token, token) in enumerate(zip(raw_tokens, tokens)):
        if not (as_typed[i] or is_operator(i) or is_operator(i - 1) or is_operator(i + 1)):
            if _is_common_word(raw_token):
                continue
            # A lone "&" or "-" is no word, so it does not make a search.
            has_word = has_word or any(c.isalnum() for c in raw_token)
        else:
            has_word = True
        kept.append(token)
    return kept if has_word or len(kept) == len(tokens) else []


@dataclass
class ParsedQuery:
    """The result of parsing a raw search box string.

    ``filters`` maps a canonical field name to the list of values given for it.
    ``free_terms`` is everything that carried no recognised prefix, one entry per
    token the user typed — so a quoted phrase stays a single entry. That is the
    part which reaches FTS5 when no metadata filter is present.
    """

    raw: str
    filters: dict[str, list[str]] = field(default_factory=dict)
    free_terms: list[str] = field(default_factory=list)
    # Which of ``free_terms`` were quoted, by position.
    free_quoted: list[bool] = field(default_factory=list)

    @property
    def free_text(self) -> str:
        """The free terms as one string, for the SQL ``LIKE`` search paths.

        the systems and books routers match free text with ``ilike`` on whole
        columns, where a substring comparison is already a phrase match and the
        token boundaries carry no meaning. Only FTS5 needs them, so this stays
        derived rather than stored alongside them.
        """
        return " ".join(self.free_terms)

    @property
    def has_filters(self) -> bool:
        return bool(self.filters)

    @property
    def metadata_fields(self) -> set[str]:
        """Filter fields other than the content-search ``text:``."""
        return {f for f in self.filters if f != "text"}

    @property
    def content_query(self) -> str:
        """The string to hand FTS5, or "" when no content search should run.

        Free text alone searches content (today's behaviour). An explicit
        ``text:``/``content:`` always searches content, and combines with free
        text. A metadata filter with neither suppresses content search — the
        heart of issue #343.

        Common words ("the", "of") typed bare are left out, so ``the lost mine``
        searches for ``lost mine``. A quoted word and a ``text:`` value are
        searched as asked.
        """
        # Passed as token lists, never joined into a string: a ``text:"lucky
        # feat"`` value is one token for the same reason a free-text phrase is,
        # and joining here would flatten it exactly as issue #473 describes.
        explicit = self.filters.get("text", [])
        if not explicit and self.metadata_fields:
            return ""
        quoted = [q for _, q in zip_longest(self.free_terms, self.free_quoted, fillvalue=False)]
        return to_fts_query(
            [*explicit, *self.free_terms], as_typed=[*(True for _ in explicit), *quoted]
        )

    @property
    def common_words_only(self) -> bool:
        """True when page text is not searched because only common words were typed."""
        return bool(self.free_terms) and not self.metadata_fields and not self.content_query

    @property
    def books_only(self) -> bool:
        """True when a filter in play can only be satisfied by a book."""
        return bool(self.metadata_fields & BOOK_ONLY_FIELDS) or "text" in self.filters

    def values(self, field_name: str) -> list[str]:
        return self.filters.get(field_name, [])


# C0 control characters and DEL. None can be typed into a search box, and a NUL
# reaching SQLite ends the FTS5 query string early ("unterminated string").
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")

# Double quotes as phones, macOS and other languages' keyboards type them. The
# single ones are left alone: a curly apostrophe is part of a title.
_DOUBLE_QUOTES = str.maketrans(dict.fromkeys("“”„‟«»", '"'))


def parse_query(raw: str) -> ParsedQuery:
    """Parse a raw search string into field filters plus free text.

    Unknown prefixes and empty values fall back to free text, so a title
    containing a colon still searches for itself rather than erroring. Control
    characters are read as spaces, so they separate terms like a tab does, and
    curly double quotes and guillemets as plain double quotes.
    Only the first ``MAX_FILTER_TERMS`` field filters are kept.
    """
    raw = _CONTROL_CHARS.sub(" ", raw or "").translate(_DOUBLE_QUOTES)
    parsed = ParsedQuery(raw=raw)
    free: list[str] = []
    free_quoted: list[bool] = []
    kept = 0

    for match in _TOKEN_RE.finditer(raw):
        prefix = match.group("field")
        quoted = match.group("dq") is not None or match.group("sq") is not None
        value = match.group("dq")
        if value is None:
            value = match.group("sq")
        if value is None:
            value = match.group("bare") or ""

        canonical = FIELD_ALIASES.get(prefix.lower()) if prefix else None
        if canonical and value.strip():
            # Past the cap a filter is dropped rather than searched as text.
            if kept < MAX_FILTER_TERMS:
                parsed.filters.setdefault(canonical, []).append(value.strip())
                kept += 1
            continue

        # Not a recognised filter. Put the token back the way the user typed it
        # so an unmatched prefix searches literally rather than vanishing.
        if prefix and not canonical:
            free.append(f"{prefix}:{value}" if not quoted else f'{prefix}:"{value}"')
        elif value.strip():
            # French puts spaces inside its quotes.
            free.append(value.strip())
        else:
            continue
        free_quoted.append(quoted)

    parsed.free_terms = free
    parsed.free_quoted = free_quoted
    return parsed


def year_bounds(values: list[str]) -> tuple[Optional[int], Optional[int]]:
    """Interpret ``year:`` values as an inclusive ``(low, high)`` range.

    Accepts a plain year (``year:1999``), an open range (``year:>1999``,
    ``year:<=2005``), and a closed one (``year:1999-2005``). Anything
    unparseable yields ``(None, None)``, which the caller treats as no
    constraint rather than as an empty result — a typo should not silently hide
    the whole library.
    """
    low: Optional[int] = None
    high: Optional[int] = None
    for value in values:
        v = value.strip()
        try:
            if m := re.fullmatch(r">=?\s*(\d{1,4})", v):
                bound = int(m.group(1)) + (0 if v.startswith(">=") else 1)
                low = bound if low is None else max(low, bound)
            elif m := re.fullmatch(r"<=?\s*(\d{1,4})", v):
                bound = int(m.group(1)) - (0 if v.startswith("<=") else 1)
                high = bound if high is None else min(high, bound)
            elif m := re.fullmatch(r"(\d{1,4})\s*-\s*(\d{1,4})", v):
                lo, hi = int(m.group(1)), int(m.group(2))
                low = lo if low is None else max(low, lo)
                high = hi if high is None else min(high, hi)
            elif m := re.fullmatch(r"\d{1,4}", v):
                exact = int(v)
                low = exact if low is None else max(low, exact)
                high = exact if high is None else min(high, exact)
        except ValueError:  # pragma: no cover - guarded by the regexes above
            continue
    return low, high
