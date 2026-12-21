"""Bundle format v1 schema (manifest, keys) and manifest file-hash verification.

Layout (directory or zip)::

    bundle/
      manifest.json
      events.jsonl
      checkpoints.jsonl
      keys.json
      proofs.jsonl
      anchors.json
      payloads/
      README.txt

This module defines the v1 manifest and key-record schema and verifies that files
listed in the manifest exist and match their recorded SHA-256 digests. Full bundle
verification (event chains, proofs, payloads, tombstones) composes the primitives
in ``events``, ``merkle`` and ``checkpoints``.
"""

from __future__ import annotations

import json
from pathlib import Path, PurePosixPath
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .canonical import format_hash, parse_hash, sha256_bytes
from .checkpoints import PublicKey, parse_utc_timestamp

BUNDLE_VERSION = "1"


class BundleStream(BaseModel):
    """Stream range covered by a bundle. ``from_seq``/``to_seq`` are inclusive event seqs."""

    model_config = ConfigDict(extra="forbid")

    stream_id: str = Field(min_length=1)
    from_seq: int = Field(ge=1)
    to_seq: int = Field(ge=1)
    event_count: int = Field(ge=1)
    checkpoint_to_seq: int = Field(ge=1)

    @model_validator(mode="after")
    def _check_ranges(self) -> BundleStream:
        if self.to_seq < self.from_seq:
            raise ValueError("to_seq must be >= from_seq")
        if self.event_count != self.to_seq - self.from_seq + 1:
            raise ValueError("event_count must equal to_seq - from_seq + 1")
        if self.checkpoint_to_seq < self.to_seq:
            raise ValueError("checkpoint_to_seq must be >= to_seq")
        return self


class BundleManifest(BaseModel):
    """``manifest.json`` for bundle format v1."""

    model_config = ConfigDict(extra="forbid")

    bundle_version: Literal["1"]
    org_id: str = Field(min_length=1)
    generated_at: str
    tool_version: str = Field(min_length=1)
    mode: Literal["full", "proof"]
    streams: list[BundleStream]
    files: dict[str, str]
    key_fingerprints_required: list[str] = Field(default_factory=list)
    decrypted_payloads: bool = False

    @field_validator("generated_at")
    @classmethod
    def _validate_generated_at(cls, value: str) -> str:
        parse_utc_timestamp(value)
        return value

    @field_validator("files")
    @classmethod
    def _validate_files(cls, value: dict[str, str]) -> dict[str, str]:
        for path, digest in value.items():
            if not path or path.startswith("/") or ".." in PurePosixPath(path).parts:
                raise ValueError(f"unsafe bundle file path: {path!r}")
            if "\\" in path:
                raise ValueError(f"bundle file path must use forward slashes: {path!r}")
            parse_hash(digest)
        return value

    @field_validator("key_fingerprints_required")
    @classmethod
    def _validate_fingerprints(cls, value: list[str]) -> list[str]:
        return [format_hash(parse_hash(fp)) for fp in value]


class KeyEntry(BaseModel):
    """A published signing key in ``keys.json``."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    algorithm: Literal["ed25519", "ecdsa-p256-sha256"]
    public_key: str
    fingerprint: str
    status: Literal["active", "retired"] = "active"
    valid_from: str | None = None
    valid_until: str | None = None

    @field_validator("public_key")
    @classmethod
    def _validate_public_key_hex(cls, value: str) -> str:
        bytes.fromhex(value)
        return value

    @field_validator("fingerprint")
    @classmethod
    def _validate_fingerprint(cls, value: str) -> str:
        return format_hash(parse_hash(value))

    @field_validator("valid_from", "valid_until")
    @classmethod
    def _validate_window(cls, value: str | None) -> str | None:
        if value is not None:
            parse_utc_timestamp(value)
        return value

    def to_public_key(self) -> PublicKey:
        return PublicKey.from_bytes(
            self.id,
            self.algorithm,
            bytes.fromhex(self.public_key),
            status=self.status,
            valid_from=self.valid_from,
            valid_until=self.valid_until,
        )


def load_manifest(bundle_dir: Path) -> BundleManifest:
    """Load and validate ``manifest.json`` from a bundle directory."""
    raw: Any = json.loads((bundle_dir / "manifest.json").read_text(encoding="utf-8"))
    return BundleManifest.model_validate(raw)


def load_keys(bundle_dir: Path) -> dict[str, PublicKey]:
    """Load ``keys.json`` (a list of key entries) into a key-id mapping."""
    raw: Any = json.loads((bundle_dir / "keys.json").read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError("keys.json must contain a JSON array")
    keys: dict[str, PublicKey] = {}
    for entry in raw:
        record = KeyEntry.model_validate(entry)
        if record.fingerprint != format_hash(sha256_bytes(bytes.fromhex(record.public_key))):
            raise ValueError(f"key {record.id}: fingerprint does not match public_key")
        public_key = record.to_public_key()
        if public_key.id in keys:
            raise ValueError(f"duplicate key id in keys.json: {public_key.id}")
        keys[public_key.id] = public_key
    return keys


def verify_manifest_files(bundle_dir: Path, manifest: BundleManifest) -> list[str]:
    """Check every file listed in the manifest exists inside the bundle and matches its SHA-256."""
    errors: list[str] = []
    root = bundle_dir.resolve()
    for relative_path, expected in manifest.files.items():
        pure = PurePosixPath(relative_path)
        if pure.is_absolute() or ".." in pure.parts:
            errors.append(f"unsafe path in manifest: {relative_path}")
            continue
        candidate = (bundle_dir / Path(*pure.parts)).resolve()
        if not candidate.is_relative_to(root):
            errors.append(f"path escapes bundle directory: {relative_path}")
            continue
        if not candidate.is_file():
            errors.append(f"missing file listed in manifest: {relative_path}")
            continue
        actual = format_hash(sha256_bytes(candidate.read_bytes()))
        if actual != format_hash(parse_hash(expected)):
            errors.append(f"digest mismatch for {relative_path}")
    return errors
