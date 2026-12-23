"""``||Secrets||`` in a wiki page: finding them, who reads each, and saving round them.

A secret is a span of a page only a GM reads. Each belongs to the GM who wrote
it, unless it is marked for all of them:

* ``||text||`` - the GM who wrote it, and nobody else;
* ``||@gms text||`` - every GM of the campaign.

A page's text can't say who typed ``||text||``, so what is *stored* names them:
``||@u:<user id> text||``. That form never leaves the server. Reading a page
turns the reader's own secrets back into ``||text||`` and drops the ones that
are not theirs without a trace; saving names the new ones and puts the dropped
ones back. A campaign has always had one GM until now, so a stored secret naming
nobody belongs to the campaign's *unmarked author*: its owner, or whoever owned
it before it was first handed over.

A secret whose GM no longer runs the campaign is read by the owner, so it is
never left where nobody can see it.

:class:`CampaignSecrets` holds one campaign's answer to all of this; build one
with ``services.campaigns.access.campaign_secrets``.
"""

import re
from bisect import bisect_right
from dataclasses import dataclass
from typing import Optional

from .align import map_offsets
from .wiki_bodies import escape_player_pipes
from .wikilinks import FENCE_RE

#: Reads a secret marked for every GM.
ALL_GMS_TAG = "@gms"

# What a secret's text starts with when it is for every GM, however it is cased,
# with or without a colon or space around it, and when it is stored under its author.
_ALL_GMS_RE = re.compile(r"\s*@gms:?(?=\s|$)", re.IGNORECASE)
_AUTHOR_RE = re.compile(r"@u:([0-9A-Za-z-]{1,36}) ")


class SecretsUnplaced(ValueError):
    """An edit after which the secrets its editor can't see would not be hidden."""


# A GM-only secret span in a wiki body: ||text the players must never see||.
# Non-greedy so adjacent spans on one line don't merge; DOTALL so a secret may
# wrap multiple lines. A ``|`` right after a backslash is a literal pipe, as in
# markdown, so neither marker may follow one: ``\||`` is never a marker. That
# is the form ``escape_player_pipes`` leaves a player's pipes in, and the wiki
# renderer (WikiMarkdown.tsx) reads markers the same way.
_SECRET_RE = re.compile(r"(?<!\\)\|\|.*?(?<!\\)\|\|", re.DOTALL)


def _blank(text: str, spans: list[tuple[int, int]]) -> str:
    """``text`` with each span overwritten by NULs - same length, so offsets hold."""
    out, last = [], 0
    for start, end in sorted(spans):
        out.append(text[last:start])
        out.append("\0" * (end - start))
        last = end
    out.append(text[last:])
    return "".join(out)


def secret_spans(body: str) -> list[tuple[int, int]]:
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
    spans = [m.span() for m in _SECRET_RE.finditer(_blank(body, fences))]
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
        spans.extend(m.span() for m in _SECRET_RE.finditer(body, start, end))
    # Every leftover marker is outside the spans so far, so a span this finds
    # holds any of those it reaches whole.
    spans.extend(m.span() for m in _SECRET_RE.finditer(_blank(body, spans)))
    merged: list[tuple[int, int]] = []
    for start, end in sorted(spans):
        if merged and start < merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return merged


def strip_secrets(body: str) -> str:
    """Remove every ||...|| span (markers and enclosed text) from a body.

    This is what a player receives: the hidden text is gone without a trace -
    no placeholder, no marker - so they never learn a secret exists or where
    it sits, whether in the rendered page, the raw editor body, or a search
    snippet. An unterminated trailing ``||`` (no closing pair) is left as-is.
    """
    return _without(body or "", secret_spans(body or ""))


def _without(body: str, spans: list[tuple[int, int]]) -> str:
    """``body`` less ``spans``, which are in order and don't overlap."""
    out, last = [], 0
    for start, end in spans:
        out.append(body[last:start])
        last = end
    out.append(body[last:])
    return "".join(out)


def _author_of(secret: str) -> Optional[str]:
    """The user id a stored ``||...||`` span names, if it names one."""
    m = _AUTHOR_RE.match(secret, 2)
    return m.group(1) if m else None


def is_for_all_gms(secret: str) -> bool:
    """Whether a ``||...||`` span is marked for every GM."""
    return _ALL_GMS_RE.match(secret[2:-2]) is not None


def weave_secrets(stored: str, hidden: list[tuple[int, int]], new_body: str) -> str:
    """Put the ``hidden`` spans of ``stored`` back into an edit made without them.

    Whoever can't read a secret never receives it: they edit the body without
    it, with no marker or trace of the hidden text. Storing what they send
    verbatim would delete it. This restores each by position:

    * the text they were shown is aligned against ``new_body``
      (``backend.text.align.map_offsets``: common ends, then lines, then a
      character diff of the changed stretches). Each secret sat at a known
      boundary in it; that boundary is mapped forward through the alignment to
      the corresponding spot in ``new_body``, and the secret goes back there.
    * This holds the secret in place when the text above and/or below it is
      edited - it does not drift past later paragraphs.
    * If the text on *both* sides of a secret's boundary was rewritten (the
      anchor is gone), the secret is appended at the end so it is preserved,
      never lost. So is one in a changed stretch too large to compare character
      by character within the alignment's budget, which keeps a save on a long
      page fast however much of it was rewritten.
    * One that would land inside a secret of the editor's own goes after it.

    Raises :class:`SecretsUnplaced` when the merged body no longer reads as the
    same secrets - the edit's code fences, or a ``||`` with no partner, now cut
    across one - rather than letting it be stored in the open.
    """
    # Where each sat within the text the editor saw: its start, less the length
    # of the hidden ones before it. Adjacent secrets share one boundary, and
    # both go back there in order.
    positioned = []
    removed = 0
    for start, end in hidden:
        positioned.append((stored[start:end], start - removed))
        removed += end - start
    seen = _without(stored, hidden)

    # A boundary that falls inside or at the edge of unchanged text maps exactly;
    # one with changed text on both sides has no stable image -> treat as lost.
    mapped = map_offsets(seen, new_body, [offset for _, offset in positioned])

    own = secret_spans(new_body)
    own_starts = [start for start, _ in own]

    def settled(pos: int) -> int:
        """``pos``, moved to where a secret can stand without being broken."""
        while True:
            i = bisect_right(own_starts, pos) - 1
            if i >= 0 and own[i][0] < pos < own[i][1]:
                return own[i][1]
            if i >= 0 and pos == own[i][1]:
                return pos
            # A backslash right before a secret's opening marker would make it a
            # literal pipe, and a lone pipe there would be read as part of the
            # marker, so the secret goes in before either.
            if pos > 0 and new_body[pos - 1] in "\\|":
                pos -= 1
                continue
            return pos

    placed = []
    orphans = []
    for i, ((secret, _), pos) in enumerate(zip(positioned, mapped)):
        if pos is None:
            orphans.append(secret)
        else:
            placed.append((settled(pos), i, secret))

    # Splice the secrets in by position. Ties (adjacent secrets at one boundary)
    # are broken by document index so their original order is preserved.
    pieces = []
    last = 0
    for pos, _, secret in sorted(placed):
        pieces.append(new_body[last:pos])
        pieces.append(secret)
        last = pos
    pieces.append(new_body[last:])
    result = "".join(pieces)

    if orphans:
        sep = "" if not result or result.endswith("\n") else "\n"
        result = result + sep + "\n".join(orphans)

    # The secrets go back whole, but the text around them is the editor's now,
    # and it decides which markers pair. If the edit has re-cut them - a code
    # block opened above a secret that holds one, say - the hidden text would
    # no longer read as secret, or the editor's own would no longer end where
    # they ended it.
    expected = sorted([secret for secret, _ in positioned] + [new_body[s:e] for s, e in own])
    if sorted(result[s:e] for s, e in secret_spans(result)) != expected:
        raise SecretsUnplaced
    return result


@dataclass(frozen=True)
class CampaignSecrets:
    """Who reads which ``||secret||`` in one campaign's pages."""

    owner_id: str
    #: Everyone who runs the campaign, its owner included.
    gm_ids: frozenset[str]
    #: Whose a stored secret naming nobody is; None for the owner.
    unmarked_author_id: Optional[str] = None

    def is_gm(self, user_id: str) -> bool:
        return user_id in self.gm_ids

    def readers(self, secret: str) -> frozenset[str]:
        """Who reads a stored ``||...||`` span."""
        author = _author_of(secret)
        if author is None:
            if is_for_all_gms(secret):
                return self.gm_ids
            author = self.unmarked_author_id or self.owner_id
        return frozenset({author if author in self.gm_ids else self.owner_id})

    def _hidden(self, body: str, user_id: str) -> list[tuple[int, int]]:
        return [
            (start, end)
            for start, end in secret_spans(body)
            if user_id not in self.readers(body[start:end])
        ]

    def read(self, body: Optional[str], user_id: str) -> str:
        """A stored body as ``user_id`` gets it: their secrets as they wrote
        them, those for every GM if they are one, and no trace of any other."""
        body = body or ""
        if "||" not in body:
            return body
        out, last = [], 0
        for start, end in secret_spans(body):
            out.append(body[last:start])
            secret = body[start:end]
            if user_id in self.readers(secret):
                m = _AUTHOR_RE.match(secret, 2)
                out.append("||" + secret[m.end() :] if m else secret)
            last = end
        out.append(body[last:])
        return "".join(out)

    def _named(self, body: str, user_id: str) -> str:
        """``body`` with each of ``user_id``'s own secrets stored under them."""
        unmarked = user_id == (self.unmarked_author_id or self.owner_id)
        out, last = [], 0
        for start, end in secret_spans(body):
            secret = body[start:end]
            # One that happens to start the way a stored name does is named
            # anyway, so it can't be read as somebody else's.
            if not is_for_all_gms(secret) and not (unmarked and _author_of(secret) is None):
                out.append(body[last:start])
                out.append(f"||@u:{user_id} {secret[2:]}")
                last = end
        out.append(body[last:])
        return "".join(out)

    def write(self, stored: Optional[str], submitted: Optional[str], user_id: str) -> str:
        """The body to store when ``user_id`` saves ``submitted`` over ``stored``.

        Two things happen, in this order. First the editor's own ``||pipes||``
        are settled. A GM's become secrets of theirs. A player's are escaped to
        literal text: the editor only offers the secret button to a GM, but a
        player can still type the characters, and honouring them would store a
        secret that the next read strips from its own author's view.

        Then the stored secrets the editor can't read are woven back in. They
        never received those, so their body has none and storing it verbatim
        would delete them - and any GM or player may be the one saving over a
        shared page. Settling the pipes first is what keeps the two apart.

        Raises :class:`SecretsUnplaced` when the edit can't hold them safely.
        """
        stored = stored or ""
        body = submitted or ""
        body = self._named(body, user_id) if self.is_gm(user_id) else escape_player_pipes(body)
        hidden = self._hidden(stored, user_id)
        return weave_secrets(stored, hidden, body) if hidden else body
