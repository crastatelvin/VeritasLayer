"""Prefixed ULID identifiers (``evt_``, ``dec_``, ``ckp_``, ...).

ULIDs are 26 Crockford base32 characters: 48-bit millisecond timestamp followed by
80 random bits, so IDs sort by creation time and stay unique without coordination.
"""

from __future__ import annotations

import re
import secrets
import time

_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_PREFIX_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_CHARS = 26


def new_ulid() -> str:
    """A fresh ULID using the current millisecond and 80 random bits."""
    value = (int(time.time() * 1000) << 80) | secrets.randbits(80)
    chars: list[str] = []
    for _ in range(_CHARS):
        chars.append(_ALPHABET[value & 0x1F])
        value >>= 5
    return "".join(reversed(chars))


def new_id(prefix: str) -> str:
    """A prefixed ULID, e.g. ``new_id("evt") -> "evt_01J..."``."""
    if not _PREFIX_RE.match(prefix):
        raise ValueError("prefix must match [a-z][a-z0-9_]*")
    return f"{prefix}_{new_ulid()}"
