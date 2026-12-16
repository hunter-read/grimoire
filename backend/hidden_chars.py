"""Characters that show nothing of their own, for text that names an account.

Unicode sets aside a group of code points that a renderer may draw as nothing
at all - its ``Default_Ignorable_Code_Point`` property: zero-width spaces and
joiners, direction marks and overrides, the soft hyphen, variation selectors,
tag characters, Hangul fillers. Two names that differ only by them look the
same. Python's ``unicodedata`` has no lookup for the property, so its ranges
are listed here, from Unicode's ``DerivedCoreProperties.txt``.

A few of them do work in real names and are kept where they are written:

* U+200C and U+200D (zero-width non-joiner and joiner), which shape Persian
  and Indic script and build emoji such as a family from single people;
* U+FE0E and U+FE0F, which ask for a character to be drawn as text or emoji;
* the tag sequences after U+1F3F4 (a black flag) that spell the subdivision
  flags of England, Scotland and Wales.

Whether a name has anything visible in it at all is a separate question:
:func:`has_visible` asks for one character that draws something.
"""
import re
import unicodedata

__all__ = ["NAME_JOINERS", "has_ignorable", "has_visible", "strip_ignorable"]

# Default_Ignorable_Code_Point, Unicode 16.0, with neighbouring ranges merged,
# plus the interlinear annotation marks (U+FFF9-FFFB), which are not in it but
# show nothing either.
_IGNORABLE_RANGES = (
    (0x00AD, 0x00AD),
    (0x034F, 0x034F),
    (0x061C, 0x061C),
    (0x115F, 0x1160),
    (0x17B4, 0x17B5),
    (0x180B, 0x180F),
    (0x200B, 0x200F),
    (0x202A, 0x202E),
    (0x2060, 0x206F),
    (0x3164, 0x3164),
    (0xFE00, 0xFE0F),
    (0xFEFF, 0xFEFF),
    (0xFFA0, 0xFFA0),
    (0xFFF0, 0xFFFB),
    (0x1BCA0, 0x1BCA3),
    (0x1D173, 0x1D17A),
    (0xE0000, 0xE0FFF),
)

#: Ignorable characters a name keeps where they are written (see above).
NAME_JOINERS = frozenset("\u200c\u200d\ufe0e\ufe0f")

# The subdivision flags Unicode recommends - England, Scotland and Wales: a
# black flag, the region's code spelled in tag characters, and a cancel tag.
# Tag characters anywhere else are dropped like any other ignorable.
_FLAG, _CANCEL_TAG = chr(0x1F3F4), chr(0xE007F)
_TAG_SEQUENCE = re.compile(
    "|".join(
        re.escape(_FLAG + "".join(chr(0xE0000 + ord(c)) for c in code) + _CANCEL_TAG)
        for code in ("gbeng", "gbsct", "gbwls")
    )
)

# Characters that draw as blank space without being one of the above or
# whitespace to str.split(): the Braille blank, the musical null notehead and
# the Khitan small script filler.
BLANK = frozenset("\u2800\U0001d159\U00016fe4")

# General categories that draw nothing by themselves: marks (which sit on the
# character before them), separators, format characters, and code points that
# are unassigned, private or half a surrogate pair.
_UNSEEN_CATEGORIES = frozenset({"Cc", "Cf", "Cn", "Co", "Cs"})


def _ignorable(ch: str) -> bool:
    cp = ord(ch)
    return any(lo <= cp <= hi for lo, hi in _IGNORABLE_RANGES)


def _drop(text: str, keep: frozenset[str]) -> str:
    return "".join(ch for ch in text if ch in keep or not _ignorable(ch))


def strip_ignorable(text: str, *, keep: frozenset[str] = frozenset()) -> str:
    """``text`` without its default-ignorable characters, apart from ``keep``.

    A subdivision flag's tag sequence is always kept whole.
    """
    out, pos = [], 0
    for m in _TAG_SEQUENCE.finditer(text):
        out.append(_drop(text[pos : m.start()], keep))
        out.append(m.group())
        pos = m.end()
    out.append(_drop(text[pos:], keep))
    return "".join(out)


def has_ignorable(text: str) -> bool:
    """Whether ``text`` holds a default-ignorable character outside a flag."""
    return strip_ignorable(text) != text


def has_visible(text: str) -> bool:
    """Whether ``text`` has at least one character that draws something."""
    for ch in text:
        if ch in BLANK or _ignorable(ch):
            continue
        category = unicodedata.category(ch)
        if category[0] in "MZ" or category in _UNSEEN_CATEGORIES:
            continue
        return True
    return False
