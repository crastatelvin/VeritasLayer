"""Checkpoint signing keys for the local/CE profile.

Reuses the verifier's Ed25519 implementation (``veritas_verify``) so the server
and the offline verifier agree on key encoding, signatures and fingerprints
(``sha256:<hex>`` over the raw public key bytes).

The private seed lives at a caller-supplied path (``.data/keys/...``), created
atomically with ``0600``. Production refuses local key files unless explicitly
allowed for single-tenant self-hosting.
"""

from __future__ import annotations

from pathlib import Path

from veritas_verify.checkpoints import Ed25519Signer

from .keys import InsecureKeyConfigurationError, load_or_create_secret_file

SIGNING_KEY_BYTES = 32
DEFAULT_SIGNING_KEY_ID = "local:checkpoint:ed25519"


def load_or_create_signer(
    key_path: Path,
    *,
    key_id: str = DEFAULT_SIGNING_KEY_ID,
    env: str = "development",
    allow_local_keys: bool = False,
) -> Ed25519Signer:
    """Load the Ed25519 seed at ``key_path`` (creating it on first use) as a signer."""
    if env == "production" and not allow_local_keys:
        raise InsecureKeyConfigurationError(
            "local signing keys are not allowed in production "
            "(set allow_local_keys only for single-tenant self-hosting)"
        )
    seed = load_or_create_secret_file(Path(key_path), size=SIGNING_KEY_BYTES)
    return Ed25519Signer.from_private_bytes(key_id, seed)
