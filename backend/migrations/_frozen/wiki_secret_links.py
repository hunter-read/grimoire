"""Which of a page's `[[links]]` sit outside the GM's ||secrets||, as migration 0084 reads them.

Copies, on the day 0084 was written, of ``strip_gm_secrets`` and its span
pairing (``backend/routers/campaigns/_helpers.py``), the link and fence
grammar and ``parse_target`` (``backend/text/wikilinks.py``), and the wiki page
slug (``backend/text/slugs.py``, ``chars="words", trim=False,
fallback="untitled"``). Never edited: a later revision that needs other rules
gets a module of its own.
"""

import re
from typing import Iterator, NamedTuple, Optional


class LinkTarget(NamedTuple):
    title: str
    page_id: Optional[str]
    heading: Optional[str]


_NO_OPENER = r"(?:[^\]|\[]|\[(?!\[))"
_NO_OPENER_LABEL = r"(?:[^\]\[]|\[(?!\[))"
LINK_RE = re.compile(rf"\[\[({_NO_OPENER}+?)(?:\|({_NO_OPENER_LABEL}+))?\]\]")

_FENCE_PREFIX = r"(?:[ \t]*(?:>|[-*+](?=[ \t])|\d{1,9}[.)](?=[ \t])))*[ \t]*"
FENCE_RE = re.compile(
    rf"^{_FENCE_PREFIX}(?P<fence>(?P<ch>[`~])(?P=ch){{2,}})"
    r"(?:(?<=`)[^`\n]*|(?<=~)[^\n]*)(?:\n|\Z).*?"
    rf"(?:^{_FENCE_PREFIX}(?P=fence)(?P=ch)*[ \t]*$|\Z)",
    re.MULTILINE | re.DOTALL,
)

EMBED_PREFIXES = ("book:", "map:", "token:", "audio:", "model:", "file:", "image:")

_ID_SUFFIX_RE = re.compile(r":id-([0-9A-Za-z_-]+)$")

_WORDS_PUNCTUATION = re.compile(r"[^\w\s-]")
_WORD_SEPARATORS = re.compile(r"[\s_-]+")


def slugify(title: Optional[str]) -> str:
    """A wiki page's slug."""
    value = (title or "").lower()
    value = _WORDS_PUNCTUATION.sub("", value).strip()
    return _WORD_SEPARATORS.sub("-", value) or "untitled"


def is_embed(target: str) -> bool:
    return target.strip().lower().startswith(EMBED_PREFIXES)


def parse_target(target: str) -> LinkTarget:
    """Split a raw `[[...]]` target into its title / page-id / heading parts.

    Peels the optional `:#Heading` suffix first, then the optional `:id-<id>` that
    may sit between it and the title, so both orders of removal leave the title
    intact. Unmatched suffixes stay part of the title.
    """
    raw = (target or "").strip()

    heading = None
    # Everything after the FIRST ":#" is the heading, so a heading starting with
    # "#" (":##  of coin") needs no escaping.
    hash_at = raw.find(":#")
    if hash_at != -1:
        heading = raw[hash_at + 2 :].strip() or None
        raw = raw[:hash_at]

    page_id = None
    m = _ID_SUFFIX_RE.search(raw)
    if m:
        page_id = m.group(1)
        raw = raw[: m.start()]

    return LinkTarget(raw.strip(), page_id, heading)


def _outside_fences(body: str) -> Iterator[tuple[bool, str]]:
    """Split a body into ``(is_fence, text)`` runs, in order, losing nothing."""
    last = 0
    for m in FENCE_RE.finditer(body):
        if m.start() > last:
            yield False, body[last : m.start()]
        yield True, m.group(0)
        last = m.end()
    if last < len(body):
        yield False, body[last:]


def iter_links(body: str) -> Iterator[re.Match]:
    """Every `[[...]]` match in a body, skipping any inside a fenced code block."""
    for fenced, text in _outside_fences(body if isinstance(body, str) else ""):
        if not fenced:
            yield from LINK_RE.finditer(text)


_GM_SECRET_RE = re.compile(r"(?<!\\)\|\|.*?(?<!\\)\|\|", re.DOTALL)


def _blank(text: str, spans: list[tuple[int, int]]) -> str:
    """``text`` with each span overwritten by NULs - same length, so offsets hold."""
    out, last = [], 0
    for start, end in sorted(spans):
        out.append(text[last:start])
        out.append("\0" * (end - start))
        last = end
    out.append(text[last:])
    return "".join(out)


def _secret_spans(body: str) -> list[tuple[int, int]]:
    """The ``(start, end)`` of every ||...|| GM-only span in ``body``, in order.

    Markers pair within one stretch of text first: prose with prose, and inside
    a fenced code block only with each other. A ``||`` that is part of the code -
    an ER diagram's cardinality, ``a || b`` - then has no partner in its fence
    and stays literal, instead of pairing with the next marker in the prose
    after it. A prose secret may still wrap whole fences; those go with it.

    Markers left without a partner then pair with each other, left to right,
    wherever they sit. Where a fence starts or ends decides which stretch a
    marker is in, so a secret written around a fence's opening or closing line
    - or one a later fence line above it re-cuts - has its two markers in
    different stretches. Pairing the leftovers hides it anyway. A single
    leftover stays literal, which is what keeps one ER ``||`` drawn.
    """
    fences = [m.span() for m in FENCE_RE.finditer(body)]
    spans = [m.span() for m in _GM_SECRET_RE.finditer(_blank(body, fences))]
    prose = list(spans)
    # Both lists are in order and the prose spans don't overlap, so the only
    # one that can hold a fence is the last to start at or before it: one
    # pointer walks the prose spans once for all the fences.
    i = 0
    for start, end in fences:
        while i + 1 < len(prose) and prose[i + 1][0] <= start:
            i += 1
        # A prose span starts and ends in prose, so it holds a fence whole or
        # not at all.
        if prose and prose[i][0] <= start and end <= prose[i][1]:
            continue
        spans.extend(m.span() for m in _GM_SECRET_RE.finditer(body, start, end))
    # Every leftover marker is outside the spans so far, so a span this finds
    # holds any of those it reaches whole.
    spans.extend(m.span() for m in _GM_SECRET_RE.finditer(_blank(body, spans)))
    merged: list[tuple[int, int]] = []
    for start, end in sorted(spans):
        if merged and start < merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return merged


def strip_gm_secrets(body: str) -> str:
    """``body`` without its ||...|| GM-only spans, markers included."""
    src = body or ""
    out, last = [], 0
    for start, end in _secret_spans(src):
        out.append(src[last:start])
        last = end
    out.append(src[last:])
    return "".join(out)


def open_link_keys(body: Optional[str]) -> set:
    """What ``body`` links to outside its secrets: ``("id", page_id)`` for a
    pinned link, ``("slug", slug)`` for an unpinned one. Embeds and links in
    code are not page links."""
    keys = set()
    for m in iter_links(strip_gm_secrets(body or "")):
        target = m.group(1).strip()
        if not target or is_embed(target):
            continue
        link = parse_target(target)
        if link.page_id:
            keys.add(("id", link.page_id))
        elif link.title:
            keys.add(("slug", slugify(link.title)))
    return keys


def links_openly_to(body: Optional[str], page_id: str, slug: str) -> bool:
    """Whether ``body`` links to the page ``page_id`` / ``slug`` outside its secrets."""
    keys = open_link_keys(body)
    return ("id", page_id) in keys or ("slug", slug) in keys
