"""Password policy (≥ 10 chars, breached list, no composition rules) and argon2id hashing (§15.2)."""

from __future__ import annotations

import gzip
import unicodedata
from functools import lru_cache
from pathlib import Path

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

MIN_LEN = 10
MAX_LEN = 256
DATA_DIR = Path(__file__).parent / "data"

# OWASP: argon2id, memory >= 64 MiB, time cost 3.
_hasher = PasswordHasher(time_cost=3, memory_cost=64 * 1024, parallelism=2)


class PasswordPolicyError(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def normalise(password: str) -> str:
    return unicodedata.normalize("NFKC", password)


@lru_cache(maxsize=1)
def breached_set() -> frozenset[str]:
    words: set[str] = set()
    for path in sorted(DATA_DIR.glob("breached_passwords*.txt*")):
        opener = gzip.open if path.suffix == ".gz" else open
        with opener(path, "rt", encoding="utf-8") as fh:
            words.update(line.strip().lower() for line in fh if line.strip() and not line.startswith("#"))
    return frozenset(words)


def check_policy(password: str) -> str:
    """Return the normalised password or raise PasswordPolicyError(code)."""
    pw = normalise(password)
    if len(pw) < MIN_LEN:
        raise PasswordPolicyError("password_too_short")
    if len(pw) > MAX_LEN:
        raise PasswordPolicyError("password_too_long")
    if pw.lower() in breached_set():
        raise PasswordPolicyError("password_breached")
    return pw


def hash_password(password: str) -> str:
    return _hasher.hash(normalise(password))


def verify_password(stored_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(stored_hash, normalise(password))
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


_DUMMY_HASH = _hasher.hash("nour-dummy-password-for-timing")


def dummy_verify() -> None:
    """Run a full hash verification so unknown-account logins take as long as real ones."""
    verify_password(_DUMMY_HASH, "not-the-password-0000")


def needs_rehash(stored_hash: str) -> bool:
    return _hasher.check_needs_rehash(stored_hash)
