"""The text of a catalog entry's values, as a search reads them."""
import re
from typing import Any

_TITLE = r"""(?:[ \t]+(?:"[^"\n]*"|'[^'\n]*'))?[ \t]*"""

#: Where a Markdown link or image points: the `](/library/book/1?page=2)` after
#: its text, with one level of brackets and an optional title.
_LINK_TARGET = re.compile(
    r"\]\((?:<[^<>\n]*>|(?:[^()\s]|\([^()\s]*\))*)" + _TITLE + r"\)"
)

#: A line that only says where a `[text][ref]` link points: `[ref]: /library`.
_LINK_DEFINITION = re.compile(
    r"^ {0,3}\[[^\[\]\n]+\]:[ \t]*(?:<[^<>\n]*>|\S+)" + _TITLE + "$", re.MULTILINE
)

#: The underscores that open emphasis. Every other mark separates words already.
_OPENING_UNDERSCORES = re.compile(r"(?<!\w)_+")


def is_markdown(definition: Any) -> bool:
    """Whether a field is a text area whose value is written in Markdown."""
    return (
        isinstance(definition, dict)
        and definition.get("type") == "textarea"
        and definition.get("format") == "markdown"
    )


def searched_values(data: dict, content_type: dict) -> list[Any]:
    """An entry's values that a search looks in, per its type's ``search_fields``.

    A type that names none falls back to every value, because a catalog you
    cannot search is barely a catalog - better to over-index than to ship
    entries nobody can find. A Markdown value loses the marks that are not words
    on the page, so it is found by what the reader sees.
    """
    names = content_type.get("search_fields")
    if not isinstance(names, list) or not names:
        names = list(data)
    fields = content_type.get("fields")
    fields = fields if isinstance(fields, dict) else {}
    return [
        _without_marks(value)
        if isinstance(value, str) and is_markdown(fields.get(name))
        else value
        for name, value in ((name, data.get(name)) for name in names)
    ]


def _without_marks(value: str) -> str:
    value = _LINK_DEFINITION.sub("", _LINK_TARGET.sub("] ", value))
    return _OPENING_UNDERSCORES.sub("", value)
