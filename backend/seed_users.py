"""Seed users from {DATA_PATH}/users.json on first startup.

Plaintext passwords in the file are held to the same rules as any new password
(``backend/passwords.py``), and usernames to the same rules as a name chosen
anywhere else (``clean_username``); an entry that fails them, or isn't an
object of text fields, is logged and skipped. Once the seed
has run, the file is replaced by ``users.json.imported``, a record of what was
seeded (with the stored hash, never the plaintext) and what was skipped, so no
plaintext password is left on disk.
"""

import json
import os
import uuid
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from sqlalchemy.orm import Session

from . import passwords
from .models import User
from .auth import hash_password
from .password_hash import PUBLISHED_HASHES, is_hash
from .usernames import clean_username, username_taken

log = logging.getLogger("grimoire.seed")

VALID_ROLES = {"admin", "gm", "player"}


def _is_hashed(password: str) -> bool:
    """Return True if password is already a passlib bcrypt_sha256 hash."""
    return password.startswith("$bcrypt-sha256$")


def seed_users(db: Session, data_path: str) -> None:
    """Seed users from users.json, then move it aside so the seed never runs again.

    Runs at start-up, so whatever goes wrong is logged rather than raised: a
    file that can't be read or moved aside (a read-only mount, say) leaves the
    server starting without it, and the seed is tried again next start.
    """
    try:
        _seed_users(db, data_path)
    except Exception:
        log.exception("Seeding users from users.json failed - starting without it")
        try:
            db.rollback()
        except Exception:
            log.exception("Rolling back the failed user seed failed too")


def _seed_users(db: Session, data_path: str) -> None:
    src = Path(data_path) / "users.json"
    if not src.exists():
        return

    log.info("Found users.json - starting user seed")

    try:
        raw = json.loads(src.read_text(encoding="utf-8"))
    except Exception as exc:
        log.error(f"users.json could not be parsed: {exc} - skipping seed")
        return

    if not isinstance(raw, list) or len(raw) == 0:
        log.error("users.json must be a non-empty JSON array - skipping seed")
        return

    entries = [_entry(item) for item in raw]

    if not any(e.role == "admin" for e in entries):
        log.error(
            "users.json contains no admin entry - "
            "at least one user must have role 'admin'. Skipping seed."
        )
        return

    # Check entries up front, so an admin that would be refused stops the whole
    # seed - seeding only the others would leave an instance nobody can
    # administer and no setup screen to fix it from. The file stays in place to
    # be corrected.
    if not any(e.role == "admin" and not e.problem for e in entries):
        log.error(
            "No admin entry in users.json can be seeded - each needs a valid username "
            "and a password at least PASSWORD_MIN_LENGTH characters long that is not a "
            "commonly used one. Skipping seed; fix the file and restart."
        )
        return

    created = skipped = 0
    for number, entry in enumerate(entries, 1):
        if entry.problem or entry.item is None:
            log.warning(f"Skipping entry {number} in users.json: {entry.problem}")
            skipped += 1
            continue

        username = entry.username
        password = entry.item["password"]
        role = entry.role
        deny_explicit = bool(entry.item.get("denyExplicit", False))

        if username_taken(db, username):
            log.info(f"User '{username}' already exists - skipping")
            entry.problem = "the user already exists"
            skipped += 1
            continue

        hashed = password if _is_hashed(password) else hash_password(password)
        entry.hashed = hashed

        db.add(
            User(
                id=str(uuid.uuid4()),
                username=username,
                hashed_password=hashed,
                role=role,
                allow_explicit=not deny_explicit,
                explicit_locked=deny_explicit,
            )
        )
        log.info(f"Seeded user '{username}' (role={role})")
        created += 1

    db.commit()
    log.info(f"Seed complete - {created} created, {skipped} skipped")

    dest = src.parent / "users.json.imported"
    try:
        _write_imported(dest, entries)
        src.unlink()
    except OSError as exc:
        log.error(
            f"The users were seeded, but users.json could not be moved aside ({exc}). "
            "It still holds any plaintext passwords written in it - remove it by hand."
        )
        return
    log.info("Moved users.json to users.json.imported, keeping no plaintext passwords")


@dataclass
class _Entry:
    """One users.json entry, and what the seed decided about it.

    Kept apart from the object as written, so no key in the file can pose as
    one of the seed's decisions.
    """

    #: The object as written, or None when the entry isn't an object.
    item: Optional[dict]
    #: The role it is seeded with; None for an entry that isn't an object.
    role: Optional[str]
    #: Why the entry is skipped, or None.
    problem: Optional[str]
    #: The username as cleaned, once it has passed.
    username: str = ""
    #: The hash the account was stored with, once it is seeded.
    hashed: Optional[str] = None


def _entry(item: Any) -> _Entry:
    """Check one users.json entry: an object of text fields, with a valid username."""
    if not isinstance(item, dict):
        return _Entry(item=None, role=None, problem="not an object")
    role = item.get("role")
    entry = _Entry(
        item=item,
        role=role if isinstance(role, str) and role in VALID_ROLES else "player",
        problem=None,
    )
    username = item.get("username")
    password = item.get("password")
    if username is not None and not isinstance(username, str):
        entry.problem = "the username is not text"
    elif password is not None and not isinstance(password, str):
        entry.problem = "the password is not text"
    elif not username or not password:
        entry.problem = "the username or password is missing"
    else:
        try:
            entry.username = clean_username(username)
        except ValueError as exc:
            entry.problem = f"the username {username!r} is refused: {exc}"
        else:
            problem = _refusal_reason(password)
            if problem:
                entry.problem = f"user '{entry.username}': {problem}"
    return entry


def _refusal_reason(password: str) -> str | None:
    """Why a seed entry's password is refused, or None.

    A hash is taken as it is, unless it is incomplete (the example file's
    placeholder) or one published in the example file.
    """
    if not password:
        return None
    if _is_hashed(password):
        if not is_hash(password):
            return "the password is not a complete $bcrypt-sha256$ hash"
        if password in PUBLISHED_HASHES:
            return "the password hash is one from an example file - generate your own"
        return None
    # The rules of passwords.problem, with fixed wording: the reason is logged.
    if len(password) < passwords.PASSWORD_MIN_LENGTH:
        return "the password is shorter than PASSWORD_MIN_LENGTH"
    if passwords.is_common(password):
        return "the password is too common - choose one that is harder to guess"
    return None


def _write_imported(dest: Path, entries: list[_Entry]) -> None:
    """Record what was imported, with no plaintext password left in it.

    Only what the seed itself decided is written, never the entry as given -
    a password could hide anywhere in that, under another key or nested in a
    value. A seeded entry is its username, role, explicit-content setting and
    the hash it was stored with; a skipped one is why it was skipped, and its
    username when that was text.
    """
    out: list[dict] = []
    for entry in entries:
        if entry.hashed is not None and entry.item is not None:
            out.append(
                {
                    "username": entry.username,
                    "password": entry.hashed,
                    "role": entry.role,
                    "denyExplicit": bool(entry.item.get("denyExplicit", False)),
                }
            )
            continue
        record: dict = {"skipped": entry.problem}
        username = entry.item.get("username") if entry.item is not None else None
        if isinstance(username, str):
            record["username"] = username
        out.append(record)
    partial = dest.with_name(dest.name + ".tmp")
    partial.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    os.chmod(partial, 0o600)
    os.replace(partial, dest)


def warn_published_hashes(db: Session) -> None:
    """Log each account whose stored password hash is one of ``PUBLISHED_HASHES``.

    Such an account can't sign in with a password (``verify_password`` refuses
    the hash) until an admin sets it a new one. Its existing sessions and API
    keys are left alone.
    """
    rows = db.query(User.username).filter(User.hashed_password.in_(PUBLISHED_HASHES))
    for (username,) in rows:
        log.warning(
            f"User '{username}' has the password hash from an example file, so it can't "
            "sign in with a password until an admin sets a new one. Sessions and API keys "
            "it already has keep working until then"
        )
