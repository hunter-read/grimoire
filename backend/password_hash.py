"""Password hashing: passlib's ``bcrypt_sha256`` scheme, on ``bcrypt`` directly.

Hashes used to be written by passlib 1.7.4, which is unmaintained and breaks on
bcrypt 5 (issue #644). This module reads and writes the same format, so every
stored hash keeps verifying:

    $bcrypt-sha256$v=2,t=2b,r=<rounds>$<22-char salt>$<31-char checksum>

The password is first run through HMAC-SHA256, keyed with the salt string, and
the base64 of that digest (44 bytes, under bcrypt's 72-byte limit) is what
bcrypt hashes, so passwords of any length count in full. The checksum is the
last 31 characters of bcrypt's output.

Older passlib releases wrote a v1 form, ``$bcrypt-sha256$<2a|2b>,<rounds>$...``,
that pre-hashed with plain SHA-256. It still verifies; new hashes are always v2.
"""

import base64
import hashlib
import hmac
import re
from typing import Optional

import bcrypt

PREFIX = "$bcrypt-sha256$"

# passlib's default cost for bcrypt_sha256. Read when a password is hashed, not
# when this module is imported, so the test suite can lower it (conftest.py).
DEFAULT_ROUNDS = 12

# Matched with fullmatch, so nothing - not even a trailing newline - may follow.
_V2_RE = re.compile(
    r"\$bcrypt-sha256\$v=2,t=2b,r=(?P<rounds>[0-9]{1,2})"
    r"\$(?P<salt>[./A-Za-z0-9]{22})\$(?P<checksum>[./A-Za-z0-9]{31})"
)
_V1_RE = re.compile(
    r"\$bcrypt-sha256\$(?P<ident>2[ab]),(?P<rounds>[0-9]{1,2})"
    r"\$(?P<salt>[./A-Za-z0-9]{22})\$(?P<checksum>[./A-Za-z0-9]{31})"
)

#: Hashes that have appeared in the repository's example files. One stored for
#: an account never signs it in, and the user seed refuses one.
PUBLISHED_HASHES = frozenset(
    {
        "$bcrypt-sha256$v=2,t=2b,r=12$QFs8U/QOmIfwGmZkse1aF.$JMGeayMXkCYVKsMmr8q0kaF6ISy2yRS",
    }
)

# Lazily built hash that a ``None`` (or unreadable) hash is checked against, so
# refusing an unknown user costs as much as refusing a wrong password.
_dummy_hash: Optional[str] = None


def _checksum(digest: bytes, ident: str, rounds: int, salt: str) -> str:
    """bcrypt the base64 of ``digest`` and return the 31-character checksum."""
    config = f"${ident}${rounds:02d}${salt}".encode("ascii")
    return bcrypt.hashpw(base64.b64encode(digest), config).decode("ascii")[-31:]


def _v2_digest(password: bytes, salt: str) -> bytes:
    return hmac.new(salt.encode("ascii"), password, hashlib.sha256).digest()


def hash_password(password: str, rounds: Optional[int] = None) -> str:
    """Hash ``password`` in passlib's v2 ``bcrypt_sha256`` format."""
    if rounds is None:
        rounds = DEFAULT_ROUNDS
    # gensalt() gives "$2b$<rounds>$<22-char salt>"; its last salt character
    # never carries the padding bits passlib refuses, since bcrypt encodes
    # exactly 16 random bytes.
    salt = bcrypt.gensalt(rounds).decode("ascii")[-22:]
    checksum = _checksum(_v2_digest(password.encode("utf-8"), salt), "2b", rounds, salt)
    return f"{PREFIX}v=2,t=2b,r={rounds}${salt}${checksum}"


def _parse(hashed: str) -> Optional[tuple[str, str, int, str, str]]:
    """``(version, ident, rounds, salt, checksum)`` of a hash we can read, or None."""
    m = _V2_RE.fullmatch(hashed)
    version, ident = ("2", "2b") if m else ("1", "")
    if not m:
        m = _V1_RE.fullmatch(hashed)
        if not m:
            return None
        ident = m["ident"]
    rounds = m["rounds"]
    # passlib rejects zero-padded rounds; bcrypt itself takes only 4-31.
    if rounds.startswith("0") or not 4 <= int(rounds) <= 31:
        return None
    return version, ident, int(rounds), m["salt"], m["checksum"]


def is_hash(value: str) -> bool:
    """Whether ``value`` is a complete hash in a format this module can check."""
    return _parse(value) is not None


def _matches(plain: str, hashed: str) -> Optional[bool]:
    """Whether ``plain`` matches ``hashed``, or None if ``hashed`` is not ours."""
    parsed = _parse(hashed)
    if parsed is None:
        return None
    version, ident, rounds, salt, checksum = parsed
    secret = plain.encode("utf-8")
    if version == "2":
        digest = _v2_digest(secret, salt)
    else:
        digest = hashlib.sha256(secret).digest()
    expected = _checksum(digest, ident, rounds, salt)
    return hmac.compare_digest(expected, checksum)


def verify_password(plain: str, hashed: Optional[str]) -> bool:
    """Whether ``plain`` matches ``hashed``.

    False for a user with no password (OIDC-only, guest), for a hash in a
    format this module can't read, and for one of ``PUBLISHED_HASHES``. All
    still pay for a full hash, so none can be told apart from a wrong password
    by timing.
    """
    global _dummy_hash
    if hashed:
        result = _matches(plain, hashed)
        if result is not None:
            return result and hashed not in PUBLISHED_HASHES
    if _dummy_hash is None:
        _dummy_hash = hash_password("")
    _matches(plain, _dummy_hash)
    return False

