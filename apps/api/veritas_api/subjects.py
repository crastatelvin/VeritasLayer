"""Pseudonymous subject references used by ingest projections and DSAR lookup.

The subject reference supplied by an SDK is never stored in clear. The same
HMAC (keyed with the deployment pepper) is used by ingest when projecting
``decisions.subject_ref_hash`` and by the data-lifecycle service when recording a
DSAR or legal hold, so both paths always agree.
"""

from __future__ import annotations

import hmac
from hashlib import sha256

from .settings import Settings


def subject_ref_hash(settings: Settings, subject_ref: str) -> bytes:
    """Return the 32-byte keyed hash of a subject reference."""
    return hmac.new(settings.api_key_pepper.encode(), subject_ref.encode(), sha256).digest()
