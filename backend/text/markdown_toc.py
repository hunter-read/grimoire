"""A table of contents from the headings of a paged Markdown book.

Headings are read page by page, not from the whole file, because the reader
draws each page on its own: what counts as a heading has to agree with what the
page shows, and a heading's position on its page is how the reader finds it.
"""
import html
import re
from typing import Any

from .wikilinks import FENCE_RE, _heading_text

_ATX_RE = re.compile(r"^ {0,3}(#{1,6})[ \t]+(\S.*)$")
# A line of = or - under a line of text (`Title` over `=====`).
_UNDERLINE_RE = re.compile(r"^ {0,3}(=+|-+)[ \t]*$")
# A rule, drawn with three or more of one mark (`* * *`).
_RULE_RE = re.compile(r"^ {0,3}([-*_])[ \t]*(?:\1[ \t]*){2,}$")
# Lines that an underline does not turn into a heading: other headings, quotes,
# list items, table rows, HTML tags and indented code.
_NOT_TITLE_RE = re.compile(
    r"^(?: {4}|\t| {0,3}(?:#{1,6}[ \t]|>|\||</?[A-Za-z]|<!|[-*+][ \t]|\d{1,9}[.)][ \t]))"
)

# `[text](address "title")`, where the address may hold a pair of brackets, and
# `[text][label]`.
_IMAGE_OR_LINK_RE = re.compile(
    r"!?\[([^\[\]]*)\](?:\((?:[^()\s]|\([^()\s]*\))*(?:[ \t]+\"[^\"]*\")?\)|\[[^\[\]]*\])"
)
_BREAK_RE = re.compile(r"<br[ \t]*/?>", re.IGNORECASE)
# A run of underscores is matched from its start only: tried from each one in
# turn, a long run takes minutes.
_MARKS_RE = re.compile(
    r"\*+|~~|`+|(?<!\w)_+(?=\S)|(?<=[^\s_])_+(?!\w)|(?<=_)_(?!\w)"
)
# Only with its semicolon, as Markdown reads them: `Cats&notes` has none.
_ENTITY_RE = re.compile(r"&#?\w+;")
_ESCAPE_RE = re.compile(r"\\([!-/:-@\[-`{-~])")


def _plain(heading: str) -> str:
    """A heading's text without its links, emphasis and code marks."""
    # Escaped characters are set aside so `\\*` keeps its asterisk.
    kept: list[str] = []

    def set_aside(m: re.Match) -> str:
        kept.append(m.group(1))
        return "\x00"

    text = _ESCAPE_RE.sub(set_aside, heading)
    text = _IMAGE_OR_LINK_RE.sub(r"\1", text)
    text = _MARKS_RE.sub("", _BREAK_RE.sub(" ", text))
    text = _ENTITY_RE.sub(lambda m: html.unescape(m.group()), text)
    restored = iter(kept)
    text = re.sub("\x00", lambda _: next(restored, ""), text)
    return " ".join(text.split())


def _without_frontmatter(page: str) -> str:
    """Drop a YAML block that opens the file, whose last line would read as a heading."""
    lines = page.split("\n")
    if lines[0].rstrip() != "---" or len(lines) < 2 or not lines[1].strip():
        return page
    for i, line in enumerate(lines[1:], start=1):
        if line.rstrip() == "---":
            return "\n".join(lines[i + 1:])
        if line.startswith("#"):
            break
    return page


def _ends_block(line: str) -> bool:
    """Whether the next line starts afresh: after a blank, a heading or a rule."""
    return not line.strip() or any(
        pattern.match(line) for pattern in (_ATX_RE, _UNDERLINE_RE, _RULE_RE)
    )


def page_headings(page: str) -> list[tuple[int, str]]:
    """The ``(level, text)`` of each heading on one page, in order."""
    lines = FENCE_RE.sub(lambda m: "\n" * m.group(0).count("\n"), page).split("\n")
    # A page indexed before line endings were tidied still has them (migration 0099).
    lines = [line.rstrip("\r") for line in lines]
    found: list[tuple[int, str]] = []
    for i, line in enumerate(lines):
        atx = _ATX_RE.match(line)
        if atx:
            title = _plain(_heading_text(atx.group(2)))
            level = len(atx.group(1))
        else:
            underline = _UNDERLINE_RE.match(line)
            above = lines[i - 1] if i else ""
            if not underline or _ends_block(above) or _NOT_TITLE_RE.match(above):
                continue
            # Under several lines of text, it is that whole paragraph that would
            # be the heading: a rule typed too close, not a title.
            if i > 1 and not _ends_block(lines[i - 2]):
                continue
            title = _plain(above)
            level = 1 if underline.group(1)[0] == "=" else 2
        if title:
            found.append((level, title))
    return found


def markdown_toc(pages: list[tuple[int, str]]) -> list[dict[str, Any]]:
    """Nest the headings of ``(page number, text)`` pages into a TOC tree.

    A heading belongs to the closest one above it with a lower level, so a file
    that goes from ``#`` straight to ``###`` loses nothing. ``position`` counts
    the headings of a page from 0.
    """
    toc: list[dict[str, Any]] = []
    parents: list[dict[str, Any]] = []
    for number, content in pages:
        body = _without_frontmatter(content) if number == 1 else content
        for position, (level, title) in enumerate(page_headings(body)):
            entry: dict[str, Any] = {
                "title": title,
                "page": number,
                "level": level,
                "position": position,
                "children": [],
            }
            while parents and parents[-1]["level"] >= level:
                parents.pop()
            (parents[-1]["children"] if parents else toc).append(entry)
            parents.append(entry)
    return toc
