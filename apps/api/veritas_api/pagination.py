"""Opaque keyset pagination cursors.

A cursor is the base64url-encoded JSON of the last row's sort-key values. Clients
treat it as opaque; malformed cursors are a 422, never a 500.
"""

from __future__ import annotations

import base64
import json
from typing import Any

from .errors import ValidationFailed


def encode_cursor(values: list[Any]) -> str:
    raw = json.dumps(values, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str | None, expected_length: int) -> list[Any] | None:
    if cursor is None:
        return None
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        values = json.loads(base64.urlsafe_b64decode(padded))
    except (ValueError, json.JSONDecodeError) as exc:
        raise ValidationFailed("invalid cursor") from exc
    if not isinstance(values, list) or len(values) != expected_length:
        raise ValidationFailed("invalid cursor")
    return values
