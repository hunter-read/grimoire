"""Usernames for accounts registered by an OIDC sign-in.

A new account is named after the first claim that makes a valid username. When
another account has that name, a suffix from the subject tells them apart, in
the order :func:`_username_candidates` gives (documented in docs/oidc.md).
"""
import hashlib
import itertools
from typing import Collection, Iterator, Optional

from sqlalchemy.orm import Session

from ...usernames import USERNAME_MAX_LENGTH, clean_username, username_taken


def _sub_digest(sub: str) -> str:
    """A hex digest of ``sub``, for names that must differ between subjects."""
    return hashlib.sha256(sub.encode("utf-8", "surrogatepass")).hexdigest()


def _new_username(candidates: list[Optional[str]], sub: str) -> str:
    """The first candidate that makes a valid username, else one from ``sub``."""
    for candidate in candidates:
        if not candidate:
            continue
        try:
            return clean_username(candidate)
        except ValueError:
            continue
    try:
        return clean_username(f"oidc-{sub[:8]}")
    except ValueError:
        return f"oidc-{_sub_digest(sub)[:8]}"


def _with_suffix(name: str, suffix: str) -> str:
    """``name`` with ``suffix`` added, cut short so the whole still fits."""
    return f"{name[: USERNAME_MAX_LENGTH - len(suffix)]}{suffix}"


def _username_candidates(base: str, sub: str) -> Iterator[str]:
    """Names to try for a new account, best first, without end.

    The name itself, then with the start of the subject (readable, but many
    providers start every subject alike - Auth0's all begin "auth0|"), then
    with a hash of the whole subject, then that hash with a counter.
    """
    digest = _sub_digest(sub)
    yield base
    for suffix in (f"-{sub[:6]}", f"-{digest[:8]}", f"-{digest[:16]}"):
        yield _with_suffix(base, suffix)
    for n in itertools.count(2):
        yield _with_suffix(base, f"-{digest[:8]}-{n}")


def _free_username(
    db: Session, candidates: list[Optional[str]], sub: str, refused: Collection[str] = ()
) -> str:
    """A valid username no other account has, for a newly registered one.

    ``refused`` are names the database has already turned down for this
    sign-in. They are passed over even where :func:`username_taken` sees them
    as free, as it can when the database folds two names together that the
    application's comparison keeps apart.
    """
    for name in _username_candidates(_new_username(candidates, sub), sub):
        try:
            name = clean_username(name)
        except ValueError:
            continue
        if name not in refused and not username_taken(db, name):
            return name
    raise AssertionError("ran out of usernames to try")  # pragma: no cover - endless
