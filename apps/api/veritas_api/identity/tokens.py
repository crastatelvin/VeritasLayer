"""Opaque session, CSRF and API-key tokens.

Raw secrets are returned to the caller exactly once; only hashes are stored
(``sessions.token_hash``, ``sessions.csrf_hash``, ``api_keys.key_hash``).
"""

from __future__ import annotations

import hashlib
import secrets

SESSION_COOKIE = "vl_session"
CSRF_COOKIE = "vl_csrf"
API_KEY_SCOPES = frozenset(
    {
        "ingest",
        "read",
        "write",
        "policy:evaluate",
        "policy:activate",
        "payload:reveal",
        "admin",
    }
)
API_KEY_PREFIX = "vl_live"

_SESSION_BYTES = 32
_CSRF_BYTES = 32
_KEY_SECRET_BYTES = 32
_KEY_PREFIX_BYTES = 4


def new_session_token() -> str:
    return secrets.token_urlsafe(_SESSION_BYTES)


def new_csrf_token() -> str:
    return secrets.token_urlsafe(_CSRF_BYTES)


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _hash_api_key(pepper: str, full_key: str) -> str:
    return hashlib.sha256(f"{pepper}{full_key}".encode()).hexdigest()


def generate_api_key(pepper: str) -> tuple[str, str, str, str]:
    """Return ``(full_key, key_prefix, last4, key_hash)`` for a new scoped key.

    Format: ``vl_live_<8 hex prefix>_<43 char secret>``. The full key is shown once.
    """
    prefix = f"{API_KEY_PREFIX}_{secrets.token_hex(_KEY_PREFIX_BYTES)}"
    secret = secrets.token_urlsafe(_KEY_SECRET_BYTES)
    full_key = f"{prefix}_{secret}"
    return full_key, prefix, full_key[-4:], _hash_api_key(pepper, full_key)


def api_key_hash(pepper: str, full_key: str) -> str:
    return _hash_api_key(pepper, full_key)
