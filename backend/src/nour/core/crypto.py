"""App-level AES-256-GCM for `enc_*` columns (ADR-12) and token hashing helpers."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from nour.config import Settings


def data_key(settings: Settings) -> bytes:
    if settings.app_data_key is not None:
        raw = base64.b64decode(settings.app_data_key.get_secret_value())
        if len(raw) != 32:
            raise ValueError("APP_DATA_KEY must be 32 bytes (base64)")
        return raw
    # Dev/CI only (config refuses missing APP_DATA_KEY outside local/ci): derive from the JWT secret.
    return HKDF(algorithm=SHA256(), length=32, salt=b"nour-dev-data-key", info=b"enc-columns").derive(
        settings.jwt_secret.get_secret_value().encode()
    )


def encrypt(key: bytes, plaintext: bytes, aad: str) -> bytes:
    nonce = secrets.token_bytes(12)
    return nonce + AESGCM(key).encrypt(nonce, plaintext, aad.encode())


def decrypt(key: bytes, blob: bytes, aad: str) -> bytes:
    return AESGCM(key).decrypt(blob[:12], blob[12:], aad.encode())


def random_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def constant_eq(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())
