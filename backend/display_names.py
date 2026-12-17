"""The name an account is shown by, wherever one is set.

A display name stands in for the username across the app - member lists,
bylines, the MCP tools' output - so the one rule here applies wherever it is
set: a person choosing their own in their preferences, and a GM or organiser
naming a guest.

A name is kept on one line (control characters and every kind of line break
become a space, and runs of space collapse to one), and is at most
``DISPLAY_NAME_MAX_LENGTH`` characters, the column's width and a username's
longest. Characters that show nothing of their own (see
``backend/hidden_chars.py``) are dropped, apart from the joiners and emoji
selectors real names use, which are kept as written but left out when names
are compared. A blank-looking character such as U+2800 counts as a space, and
a name with nothing visible left is no name.

When it is set, a name also may not be the same, compared without those
characters, as another account's username or another full account's display
name, compared as usernames are (NFKC and case folding). Guests' display
names are left out of that comparison: many guests are called "Guest", and
the default must never clash.

The check is made only when a name is set. An account created later may still
be given a username that an existing display name already reads as; creating
an account does not look at display names.

Names stored before this rule are left as they are and still read back; they
are only checked again when someone changes them.
"""
import re
from typing import Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from .models import User
from .security import (
    DISPLAY_NAME_SCOPE,
    account_attempts_blocked,
    record_account_failure,
)
from .hidden_chars import BLANK, NAME_JOINERS, has_visible, strip_ignorable
from .sql_functions import fold_text
from .usernames import USERNAME_MAX_LENGTH

DISPLAY_NAME_MAX_LENGTH = USERNAME_MAX_LENGTH

_CONTROL = re.compile("[\x00-\x1f\x7f-\x9f]")

_BLANK = re.compile("[" + "".join(BLANK) + "]")


def display_name_key(name: str) -> str:
    """``name`` as names are compared: without ignorables, spaced, NFKC, case-folded."""
    spaced = _BLANK.sub(" ", _CONTROL.sub(" ", name))
    return fold_text(" ".join(strip_ignorable(spaced).split())) or ""


class DisplayNameTaken(ValueError):
    """The name is already another account's (username or display name)."""


def clean_display_name(raw: Optional[str]) -> Optional[str]:
    """``raw`` on one line and trimmed; None when it is blank; ``ValueError`` when too long."""
    if raw is None:
        return None
    spaced = _BLANK.sub(" ", _CONTROL.sub(" ", raw))
    # str.split() also breaks on the Unicode line and paragraph separators.
    name = " ".join(strip_ignorable(spaced, keep=NAME_JOINERS).split())
    # Joiners, marks or private-use characters alone show nothing either.
    if not has_visible(name):
        return None
    if len(name) > DISPLAY_NAME_MAX_LENGTH:
        raise ValueError(f"Display name must be at most {DISPLAY_NAME_MAX_LENGTH} characters")
    return name


def _name_taken(db: Session, name: str, user_id: Optional[str]) -> bool:
    """Whether another account's username, or another full account's display
    name, reads as ``name``.

    Every stored name is keyed the same way as ``name``, so a username or an
    older display name holding a hidden character still matches. Scanned in
    Python, since the database can't key them; an instance has few accounts.
    """
    key = display_name_key(name)
    for row in db.query(User.id, User.username):
        if row.id != user_id and display_name_key(row.username) == key:
            return True
    rows = db.query(User.id, User.display_name).filter(
        User.display_name.is_not(None), User.is_guest.is_not(True)
    )
    return any(row.id != user_id and display_name_key(row.display_name) == key for row in rows)


def check_display_name(db: Session, raw: Optional[str], user_id: Optional[str]) -> Optional[str]:
    """``raw`` cleaned; ``DisplayNameTaken`` when another account already goes by it.

    ``user_id`` is the account the name is for, whose own username and display
    name it may be; None for an account not made yet.
    """
    name = clean_display_name(raw)
    if name and _name_taken(db, name, user_id):
        raise DisplayNameTaken("That name is already in use by another account")
    return name


def resolve_display_name(
    db: Session, raw: Optional[str], user_id: Optional[str], actor_id: str
) -> Optional[str]:
    """:func:`check_display_name` for a request by ``actor_id``, as HTTP errors.

    A name refused as taken counts against the person choosing it, in an
    allowance of its own (see ``backend/security.py``), and past it every name
    they try is a 429 for a while.
    """
    key = f"id:{actor_id}"
    if account_attempts_blocked(DISPLAY_NAME_SCOPE, key):
        raise HTTPException(429, "Too many names refused - try again later")
    try:
        return check_display_name(db, raw, user_id)
    except DisplayNameTaken as exc:
        record_account_failure(DISPLAY_NAME_SCOPE, key)
        raise HTTPException(400, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
