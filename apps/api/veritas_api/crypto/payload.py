"""Payload sealing: zstd compression plus AES-256-GCM with event-bound AAD.

The ingest path canonicalises the payload (RFC 8785 JCS), hashes it for
``plaintext_hash``, compresses it with zstd and encrypts it with a fresh
per-event key and a random 96-bit nonce. The AEAD associated data binds the
ciphertext to one event so a swapped payload object fails authentication.
"""

from __future__ import annotations

import os

import zstandard
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

KEY_BYTES = 32
NONCE_BYTES = 12
_ZSTD_LEVEL = 3
_DEFAULT_MAX_DECOMPRESSED_BYTES = 64 * 1024 * 1024


class PayloadSealError(ValueError):
    """Payload decryption or decompression failed (tampered, wrong key or corrupt)."""


def payload_aad(event_id: str, org_id: str, stream_id: str, seq: int) -> bytes:
    """Associated data for a payload: ``event_id || org_id || stream_id || seq``.

    Fields are NUL-separated because IDs never contain NUL; plain concatenation
    would be ambiguous (``"a" + "bc"`` equals ``"ab" + "c"``).
    """
    if seq < 1:
        raise ValueError("seq must be >= 1")
    if not event_id or not org_id or not stream_id:
        raise ValueError("event_id, org_id and stream_id are required")
    parts = (event_id, org_id, stream_id, str(seq))
    if any("\x00" in part for part in parts):
        raise ValueError("AAD fields must not contain NUL")
    return b"\x00".join(part.encode("utf-8") for part in parts)


def _require_key(key: bytes) -> None:
    if not isinstance(key, (bytes, bytearray)) or len(key) != KEY_BYTES:
        raise ValueError(f"payload key must be exactly {KEY_BYTES} bytes")


def encrypt_payload(plaintext: bytes, key: bytes, aad: bytes) -> bytes:
    """Encrypt with AES-256-GCM; returns ``nonce || ciphertext || tag``."""
    _require_key(key)
    nonce = os.urandom(NONCE_BYTES)
    return nonce + AESGCM(key).encrypt(nonce, plaintext, aad)


def decrypt_payload(sealed: bytes, key: bytes, aad: bytes) -> bytes:
    """Decrypt and authenticate a sealed payload."""
    _require_key(key)
    if len(sealed) <= NONCE_BYTES:
        raise PayloadSealError("sealed payload is too short")
    nonce, ciphertext = sealed[:NONCE_BYTES], sealed[NONCE_BYTES:]
    try:
        return AESGCM(key).decrypt(nonce, ciphertext, aad)
    except InvalidTag as exc:
        raise PayloadSealError("payload authentication failed") from exc


def compress(data: bytes) -> bytes:
    """Compress with zstd (level 3, content size recorded for bounded decompression)."""
    return zstandard.ZstdCompressor(level=_ZSTD_LEVEL).compress(data)


def decompress(data: bytes, *, max_output_bytes: int = _DEFAULT_MAX_DECOMPRESSED_BYTES) -> bytes:
    """Decompress a zstd frame, refusing output above ``max_output_bytes``.

    The stream is read up to one byte past the limit, so a decompression bomb is
    rejected instead of being silently truncated.
    """
    if max_output_bytes < 1:
        raise ValueError("max_output_bytes must be positive")
    try:
        with zstandard.ZstdDecompressor().stream_reader(data) as reader:
            chunks: list[bytes] = []
            remaining = max_output_bytes + 1
            while remaining > 0:
                chunk = reader.read(remaining)
                if not chunk:
                    break
                chunks.append(chunk)
                remaining -= len(chunk)
    except zstandard.ZstdError as exc:
        raise PayloadSealError("payload decompression failed") from exc
    output = b"".join(chunks)
    if len(output) > max_output_bytes:
        raise PayloadSealError("payload exceeds maximum decompressed size")
    return output
