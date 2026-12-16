"""Rules for what a wiki page body may hold, shared by the routers and migrations.

Kept outside ``backend/routers`` so code that writes wiki pages without going
through a route - the startup migration of legacy session notes - holds them
to the same rules a save does.
"""

import re

# The longest wiki page body accepted, in characters. Far beyond any real note
# (a long session log runs to tens of thousands), but it keeps each save, and
# the link and heading parsing done on it, a bounded amount of work.
WIKI_BODY_MAX_LENGTH = 1_000_000


def normalize_newlines(text: str) -> str:
    """``text`` with each Windows (``\\r\\n``) or old Mac (``\\r``) line ending as ``\\n``.

    Wiki bodies are stored with ``\\n`` line endings only, whatever wrote them:
    the editor sends ``\\n``, but a file imported from Windows or an Obsidian
    vault, or a body sent through the API, may carry ``\\r\\n``. The parsing done
    on a body - code fences, headings, ||secrets|| - then reads every page the
    same way.
    """
    if not text or "\r" not in text:
        return text
    return text.replace("\r\n", "\n").replace("\r", "\n")


def escape_player_pipes(body: str) -> str:
    """Neutralise ``||`` a player typed, so it is stored as literal text.

    Secrets are a GM tool and the editor only offers the button to the GM, but
    nothing stops a player typing the characters. Left alone, that text would be
    stored as a real secret span and then stripped from its own author's view on
    the next read — they would write a sentence, save, and watch it vanish with
    no explanation.

    So a player's pipes are escaped rather than honoured or rejected: each ``|``
    in a run of two or more becomes ``\\|``, which markdown renders as a literal
    ``|`` and which ``_GM_SECRET_RE`` (``routers/campaigns/_helpers.py``) no
    longer matches. What they typed is what they see. Runs are matched rather
    than exact pairs so ``||||`` can't survive as a pair once alternate
    characters are escaped.

    Only ever applied to a non-GM's submission — see ``update_page``. A pipe
    right after a backslash is left alone, so a player re-saving their own page
    doesn't accumulate backslashes. That leaves ``\\||`` as typed, which is safe
    only because ``_GM_SECRET_RE`` never takes a ``||`` after a backslash as a
    marker: every ``||`` this returns has one in front of it.
    """
    if not body:
        return body

    def esc(m: re.Match) -> str:
        return "".join(ch if ch == "\\" else f"\\{ch}" for ch in m.group(0))

    # A run of 2+ pipes, ignoring any that are already backslash-escaped: the
    # negative lookbehind keeps a re-save idempotent.
    return re.sub(r"(?<!\\)\|(?:\\?\|)+", esc, body)
