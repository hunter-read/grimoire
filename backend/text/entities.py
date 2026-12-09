"""Decoding the HTML entities left in a description once its tags are gone.

``html.unescape`` also decodes the old entities that need no closing ``;``, so
a link written into a description - ``?a=1&copy=2`` - would come out as
``?a=1©=2``. Only an entity that ends in ``;`` is decoded here: ``&amp;``,
``&nbsp;``, ``&#38;`` and ``&#x26;`` are, ``&copy=2`` stays as it is.
"""
import re
from html import unescape
from html.entities import html5

__all__ = ["decode_entities"]

_ENTITY = re.compile(r"&(?:#[0-9]{1,7}|#[xX][0-9a-fA-F]{1,6}|[A-Za-z][A-Za-z0-9]{1,31});")


def _decode(match: "re.Match[str]") -> str:
    entity = match.group(0)
    if entity[1] == "#":
        return unescape(entity)
    # Looked up whole, so "&ampx;" stays as it is rather than reading as "&" + "x;".
    return html5.get(entity[1:], entity)


def decode_entities(text: str) -> str:
    """``text`` with each ``;``-terminated entity decoded, and no-break spaces made plain.

    A no-break space is spacing in a description, not a character worth keeping.
    """
    return _ENTITY.sub(_decode, text).replace("\xa0", " ")
