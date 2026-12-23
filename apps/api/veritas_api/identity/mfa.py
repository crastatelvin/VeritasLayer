"""TOTP (RFC 6238) and recovery codes.

Pure helpers with no I/O so they are easy to test against RFC vectors. Secrets
are 160-bit base32 values; codes are 6 digits with a 30-second step and one step
of clock skew. The server records the accepted counter so a code cannot be
replayed.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import urllib.parse
from datetime import UTC, datetime

DIGITS = 6
STEP_SECONDS = 30
WINDOW = 1
RECOVERY_CODE_COUNT = 10
ISSUER = "VeritasLayer"


def generate_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def _decode_secret(secret: str) -> bytes:
    padding = "=" * (-len(secret) % 8)
    return base64.b32decode(secret.upper() + padding)


def totp_code(secret: str, counter: int) -> str:
    digest = hmac.new(_decode_secret(secret), struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return f"{value % 10**DIGITS:0{DIGITS}d}"


def current_counter(at: datetime | None = None) -> int:
    moment = at or datetime.now(UTC)
    return int(moment.timestamp()) // STEP_SECONDS


def verify_totp(
    secret: str, code: str, *, at: datetime | None = None, window: int = WINDOW
) -> int | None:
    """Return the matched counter, or ``None``. Callers must reject reused counters."""
    cleaned = code.strip().replace(" ", "")
    if len(cleaned) != DIGITS or not cleaned.isdigit():
        return None
    counter = current_counter(at)
    for offset in range(-window, window + 1):
        candidate = counter + offset
        if hmac.compare_digest(totp_code(secret, candidate), cleaned):
            return candidate
    return None


def provisioning_uri(secret: str, *, email: str) -> str:
    label = urllib.parse.quote(f"{ISSUER}:{email}")
    query = urllib.parse.urlencode(
        {
            "secret": secret,
            "issuer": ISSUER,
            "algorithm": "SHA1",
            "digits": DIGITS,
            "period": STEP_SECONDS,
        }
    )
    return f"otpauth://totp/{label}?{query}"


def generate_recovery_codes(count: int = RECOVERY_CODE_COUNT) -> list[str]:
    return [f"{secrets.token_hex(2)}-{secrets.token_hex(2)}" for _ in range(count)]


def hash_recovery_code(code: str) -> str:
    normalized = code.strip().lower().replace(" ", "")
    return hashlib.sha256(normalized.encode()).hexdigest()


__all__ = [
    "DIGITS",
    "ISSUER",
    "RECOVERY_CODE_COUNT",
    "STEP_SECONDS",
    "WINDOW",
    "current_counter",
    "generate_recovery_codes",
    "generate_secret",
    "hash_recovery_code",
    "provisioning_uri",
    "totp_code",
    "verify_totp",
]
