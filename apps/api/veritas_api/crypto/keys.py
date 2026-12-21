"""Key material handling for the local/CE profile.

The key hierarchy (DESIGN §5.3)::

    KMS master key (KEK)                  <- here: 32-byte file, 0600
      └── tenant data-encryption key      <- wrapped with AES-256 key wrap
            └── per-event key            <- wrapped with AES-256 key wrap
                  └── payload ciphertext <- AES-256-GCM, see payload.py

This module only handles the KEK and key wrapping. Persistence of wrapped keys
(``encryption_keys``), the shredder and rotation jobs are service concerns.

Production guard: local key files are refused when ``env == "production"`` unless
``allow_local_keys`` is explicitly true (single-tenant self-hosting). Settings
already enforces the same rule at boot; this is defence in depth.

Key material is never logged, never included in exceptions, and files are created
atomically with ``0600`` permissions.
"""

from __future__ import annotations

import hashlib
import os
import secrets
import time
from pathlib import Path

from cryptography.hazmat.primitives.keywrap import InvalidUnwrap, aes_key_unwrap, aes_key_wrap

MASTER_KEY_BYTES = 32
DATA_KEY_BYTES = 32
LOCAL_KEK_ID = "local:master"
_TENANT_CONTEXT = b"vl:tenant-dek:v1\x00"


class InsecureKeyConfigurationError(RuntimeError):
    """Key files or key-provider configuration violate the security policy."""


class KeyUnwrapError(ValueError):
    """A wrapped key could not be unwrapped (wrong key, tampered or destroyed)."""


def load_or_create_secret_file(path: Path, *, size: int) -> bytes:
    """Return ``size`` random bytes stored at ``path``, creating it atomically.

    The file (and its parent directory) are created with owner-only permissions;
    an existing file with group/other access is rejected rather than silently fixed,
    because the secret may already have been exposed.
    """
    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        pass
    else:
        try:
            os.write(fd, secrets.token_bytes(size))
            os.fsync(fd)
        finally:
            os.close(fd)

    # Another process may have created the file but not finished writing it yet.
    for _ in range(50):
        data = path.read_bytes()
        if len(data) == size:
            break
        time.sleep(0.01)
    else:
        raise InsecureKeyConfigurationError(f"secret file {path} must contain exactly {size} bytes")

    if path.stat().st_mode & 0o077:
        raise InsecureKeyConfigurationError(
            f"secret file {path} has group/other permissions; run: chmod 600 {path}"
        )
    return data


def generate_data_key() -> bytes:
    """Generate a random 32-byte data key (tenant DEK or per-event key)."""
    return secrets.token_bytes(DATA_KEY_BYTES)


def _require_key(key: bytes, name: str) -> None:
    if not isinstance(key, (bytes, bytearray)) or len(key) != DATA_KEY_BYTES:
        raise ValueError(f"{name} must be exactly {DATA_KEY_BYTES} bytes")


def wrap_event_key(tenant_dek: bytes, event_key: bytes) -> bytes:
    """Wrap a per-event key under its tenant DEK (AES-256 key wrap, RFC 3394)."""
    _require_key(tenant_dek, "tenant DEK")
    _require_key(event_key, "event key")
    return aes_key_wrap(tenant_dek, event_key)


def unwrap_event_key(tenant_dek: bytes, wrapped_key: bytes) -> bytes:
    """Unwrap a per-event key; raises :class:`KeyUnwrapError` if it cannot be recovered."""
    _require_key(tenant_dek, "tenant DEK")
    try:
        return aes_key_unwrap(tenant_dek, wrapped_key)
    except InvalidUnwrap as exc:
        raise KeyUnwrapError("event key unwrap failed") from exc


class LocalKeyProvider:
    """File-backed KEK provider for local development and Community Edition.

    The master key lives at ``<key_dir>/master.key`` (32 bytes, ``0600``) and wraps
    tenant DEKs with AES-256 key wrap. The tenant id is bound into the wrapped value
    so a DEK cannot be unwrapped under another tenant.
    """

    kek_id = LOCAL_KEK_ID

    def __init__(
        self,
        key_dir: Path,
        *,
        env: str = "development",
        allow_local_keys: bool = False,
    ) -> None:
        if env == "production" and not allow_local_keys:
            raise InsecureKeyConfigurationError(
                "local key provider is not allowed in production "
                "(set allow_local_keys only for single-tenant self-hosting)"
            )
        self._master_key = load_or_create_secret_file(
            Path(key_dir) / "master.key", size=MASTER_KEY_BYTES
        )

    @staticmethod
    def _tenant_context(org_id: str) -> bytes:
        return hashlib.sha256(_TENANT_CONTEXT + org_id.encode("utf-8")).digest()

    def wrap_tenant_dek(self, org_id: str, dek: bytes) -> bytes:
        """Wrap a tenant DEK under the master key, bound to ``org_id``."""
        _require_key(dek, "tenant DEK")
        if not org_id:
            raise ValueError("org_id is required")
        return aes_key_wrap(self._master_key, self._tenant_context(org_id) + dek)

    def unwrap_tenant_dek(self, org_id: str, wrapped: bytes) -> bytes:
        """Unwrap a tenant DEK, verifying the tenant binding."""
        if not org_id:
            raise ValueError("org_id is required")
        try:
            raw = aes_key_unwrap(self._master_key, wrapped)
        except InvalidUnwrap as exc:
            raise KeyUnwrapError("tenant DEK unwrap failed") from exc
        context = self._tenant_context(org_id)
        if len(raw) != len(context) + DATA_KEY_BYTES or not raw.startswith(context):
            raise KeyUnwrapError("tenant DEK does not belong to this org")
        return raw[len(context) :]
