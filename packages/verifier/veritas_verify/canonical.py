"""RFC 8785 JSON Canonicalization Scheme (JCS) helpers and hash formatting.

All VeritasLayer hashes are SHA-256. In JSON they are rendered as lowercase hex
with a ``sha256:`` prefix; inside hash formulas raw 32-byte digests are used.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

import rfc8785

HASH_PREFIX = "sha256:"
_LOWER_HEX_64 = re.compile(r"^[0-9a-f]{64}$")


class CanonicalizationError(ValueError):
    """Raised when a value cannot be canonicalized under RFC 8785."""


def canonicalize(value: Any) -> bytes:
    """Return the RFC 8785 JCS canonical UTF-8 bytes of a JSON-compatible value."""
    try:
        return rfc8785.dumps(value)
    except (rfc8785.CanonicalizationError, TypeError, ValueError) as exc:
        raise CanonicalizationError(str(exc)) from exc


def sha256_bytes(data: bytes) -> bytes:
    return hashlib.sha256(data).digest()


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical_sha256(value: Any) -> bytes:
    """SHA-256 over the JCS canonicalization of a JSON value."""
    return sha256_bytes(canonicalize(value))


def format_hash(digest: bytes) -> str:
    """Format a 32-byte digest as ``sha256:<lowercase hex>``."""
    if len(digest) != 32:
        raise ValueError(f"hash digest must be 32 bytes, got {len(digest)}")
    return f"{HASH_PREFIX}{digest.hex()}"


def parse_hash(value: str | bytes) -> bytes:
    """Parse a ``sha256:<hex>`` string (or raw 32 bytes) into a 32-byte digest."""
    if isinstance(value, (bytes, bytearray)):
        if len(value) != 32:
            raise ValueError(f"hash digest must be 32 bytes, got {len(value)}")
        return bytes(value)
    if not isinstance(value, str):
        raise ValueError("hash must be a string or bytes")
    text = value[len(HASH_PREFIX) :] if value.startswith(HASH_PREFIX) else value
    if not _LOWER_HEX_64.match(text):
        raise ValueError(
            "hash must be 64 lowercase hex characters, optionally prefixed with sha256:"
        )
    return bytes.fromhex(text)


def normalize_hash(value: str) -> str:
    """Return the canonical ``sha256:<hex>`` rendering of a hash string."""
    return format_hash(parse_hash(value))
