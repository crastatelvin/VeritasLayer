"""Canonical event hashing and hash-chain verification.

Formula (spec ``vl:event:v1``)::

    event_hash = SHA-256("vl:event:v1\\n" || prev_hash_bytes || JCS(event_without_event_hash))

``prev_hash_bytes`` is the 32-byte decoding of the envelope's ``prev_hash`` field
(``sha256:<hex>``). For ``seq = 1`` the previous hash is 32 zero bytes.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from .canonical import canonicalize, format_hash, parse_hash, sha256_bytes

EVENT_HASH_DOMAIN = b"vl:event:v1\n"
GENESIS_HASH = b"\x00" * 32


def event_body(event: Mapping[str, Any]) -> dict[str, Any]:
    """Return the envelope fields covered by the event hash (everything but ``event_hash``)."""
    return {key: value for key, value in event.items() if key != "event_hash"}


def compute_event_hash(event: Mapping[str, Any], prev_hash: bytes) -> bytes:
    """Compute the event hash for an envelope (``event_hash`` is ignored if present)."""
    if len(prev_hash) != 32:
        raise ValueError("prev_hash must be 32 bytes")
    return sha256_bytes(EVENT_HASH_DOMAIN + prev_hash + canonicalize(event_body(event)))


def verify_event_hash(event: Mapping[str, Any]) -> bool:
    """Return True when ``event_hash`` matches the envelope content and ``prev_hash``."""
    try:
        prev = parse_hash(event["prev_hash"])
        declared = parse_hash(event["event_hash"])
    except KeyError, ValueError:
        return False
    return compute_event_hash(event, prev) == declared


def verify_event_chain(
    events: Sequence[Mapping[str, Any]],
    *,
    expected_prev_hash: bytes | None = None,
    expected_start_seq: int = 1,
) -> list[str]:
    """Verify seq contiguity, prev_hash links and event hashes for an ordered event slice.

    Returns a list of human-readable errors; an empty list means the chain is valid.
    """
    errors: list[str] = []
    prev_hash = expected_prev_hash if expected_prev_hash is not None else GENESIS_HASH
    if len(prev_hash) != 32:
        raise ValueError("expected_prev_hash must be 32 bytes")
    seq = expected_start_seq
    for index, event in enumerate(events):
        declared_seq = event.get("seq")
        if (
            not isinstance(declared_seq, int)
            or isinstance(declared_seq, bool)
            or declared_seq != seq
        ):
            errors.append(f"event[{index}]: expected seq {seq}, got {declared_seq!r}")
        try:
            declared_prev = parse_hash(event["prev_hash"])
        except (KeyError, ValueError) as exc:
            errors.append(f"event seq {seq}: invalid prev_hash ({exc})")
            declared_prev = None
        if declared_prev is not None and declared_prev != prev_hash:
            errors.append(f"event seq {seq}: prev_hash does not match previous event hash")
        try:
            computed = compute_event_hash(event, prev_hash)
        except Exception as exc:
            errors.append(f"event seq {seq}: cannot hash event ({exc})")
            computed = prev_hash
        try:
            declared_hash = parse_hash(event["event_hash"])
        except (KeyError, ValueError) as exc:
            errors.append(f"event seq {seq}: invalid event_hash ({exc})")
            declared_hash = None
        if declared_hash is not None and declared_hash != computed:
            errors.append(f"event seq {seq}: event_hash mismatch")
        prev_hash = computed
        seq += 1
    return errors


def chain_head_hash(events: Sequence[Mapping[str, Any]]) -> bytes:
    """Return the computed event hash of the last event (or genesis hash for an empty slice)."""
    prev_hash = GENESIS_HASH
    for event in events:
        prev_hash = compute_event_hash(event, prev_hash)
    return prev_hash


def genesis_hash_hex() -> str:
    return format_hash(GENESIS_HASH)
