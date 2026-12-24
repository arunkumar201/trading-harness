"""Hashing passwords, and which new ones are refused."""

from __future__ import annotations

import os

from cryptography.exceptions import InvalidKey
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id

# Long enough for the 12 characters that a password needs, and still among the first guesses.
_COMMON = frozenset(
    {
        "administrator",
        "adminadminadmin",
        "changemechangeme",
        "iloveyouiloveyou",
        "letmeinletmein",
        "passwordpassword",
        "qwertyuiopasdfgh",
        "welcomewelcome",
    }
)
_ROWS = (
    "0123456789" * 3,
    "abcdefghijklmnopqrstuvwxyz",  # pragma: allowlist secret
    "qwertyuiopasdfghjklzxcvbnm",  # pragma: allowlist secret
)
_FILLER = "0123456789!@#$*.,_- "


def hash_password(password: str) -> str:
    # The second choice of RFC 9106: 64 MB for each check.
    kdf = Argon2id(salt=os.urandom(16), length=32, iterations=3, lanes=4, memory_cost=64 * 1024)
    return kdf.derive_phc_encoded(password.encode())


def matches(password: str, password_hash: str) -> bool:
    try:
        Argon2id.verify_phc_encoded(password.encode(), password_hash)
    except InvalidKey:
        return False
    return True


def weakness(password: str, name: str = "") -> str | None:
    """Why this password is among the first guesses, or None. The length is checked elsewhere."""
    low = password.lower()
    core = low.strip(_FILLER)
    easy = (
        len(set(low)) < 5
        or low in _COMMON
        or any(low in row for row in _ROWS)
        # Mostly digits and signs around one common word, such as password2026!
        or core in {"password", "passw0rd", "p@ssw0rd", "p@ssword", "welcome", "qwerty", "admin"}
    )
    if easy:
        return "This password is easy to guess. Choose another one, such as four random words."
    if name and name in core and not core.replace(name, "").strip(_FILLER):
        return "The password must be more than your name with some digits."
    return None
