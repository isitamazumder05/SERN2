import hashlib
import hmac
import re
from typing import Tuple

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

# OWASP Argon2id interactive configuration (unique 16-byte CSPRNG salt per hash via argon2-cffi).
_ARGON2_HASHER = PasswordHasher(
    time_cost=2,
    memory_cost=19456,
    parallelism=1,
    hash_len=32,
    salt_len=16,
    type=Type.ID,
)

_LEGACY_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_LEGACY_APP_SALT_PREFIX = "sern-salt-2026-"


def is_argon2id_hash(stored_hash: str) -> bool:
    """Return True if the stored digest uses the Argon2id PHC format."""
    return isinstance(stored_hash, str) and stored_hash.startswith("$argon2id$")


def hash_password(password: str) -> str:
    """Hash a plaintext password using Argon2id with a unique cryptographically random salt."""
    if not isinstance(password, str) or not password:
        raise ValueError("Password must be a non-empty string.")
    return _ARGON2_HASHER.hash(password)


def _verify_legacy_sha256(plain_password: str, stored_hash: str) -> bool:
    """Verify legacy Phase 1 salted SHA-256 hashes strictly during transparent migration."""
    if not isinstance(stored_hash, str) or not _LEGACY_SHA256_RE.match(stored_hash):
        return False
    expected = hashlib.sha256(f"{_LEGACY_APP_SALT_PREFIX}{plain_password}".encode("utf-8")).hexdigest()
    return hmac.compare_digest(expected, stored_hash)


def verify_and_check_rehash(plain_password: str, stored_hash: str) -> Tuple[bool, bool]:
    """
    Verify plain_password against stored_hash and indicate whether stored_hash should be rehashed.

    Returns (verified, needs_rehash). Never raises on malformed or unknown hash strings.
    """
    if not isinstance(plain_password, str) or not isinstance(stored_hash, str) or not stored_hash:
        return False, False

    if stored_hash.startswith("$argon2"):
        try:
            verified = bool(_ARGON2_HASHER.verify(stored_hash, plain_password))
            if not verified:
                return False, False
            needs_rehash = (not is_argon2id_hash(stored_hash)) or _ARGON2_HASHER.check_needs_rehash(stored_hash)
            return True, needs_rehash
        except (VerifyMismatchError, VerificationError, InvalidHashError, ValueError):
            return False, False

    if _verify_legacy_sha256(plain_password, stored_hash):
        return True, True

    return False, False


def verify_password(plain_password: str, stored_hash: str) -> bool:
    """Verify plain_password matches stored Argon2id or legacy SHA-256 hash."""
    verified, _ = verify_and_check_rehash(plain_password, stored_hash)
    return verified
