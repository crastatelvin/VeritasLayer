"""Bundle manifest/key schema and manifest file-hash tests."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from veritas_verify.bundle import (
    BUNDLE_VERSION,
    BundleManifest,
    BundleStream,
    KeyEntry,
    load_keys,
    load_manifest,
    verify_manifest_files,
)
from veritas_verify.canonical import format_hash, sha256_bytes
from veritas_verify.checkpoints import Ed25519Signer, utc_now_iso


def _manifest_dict(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "bundle_version": BUNDLE_VERSION,
        "org_id": "org_1",
        "generated_at": utc_now_iso(),
        "tool_version": "2.0.0",
        "mode": "full",
        "streams": [
            {
                "stream_id": "agent:claims:production",
                "from_seq": 1,
                "to_seq": 2,
                "event_count": 2,
                "checkpoint_to_seq": 2,
            }
        ],
        "files": {"events.jsonl": format_hash(sha256_bytes(b"{}\n"))},
        "key_fingerprints_required": ["sha256:" + "a" * 64],
    }
    data.update(overrides)
    return data


def _write_bundle(root: Path) -> tuple[Ed25519Signer, BundleManifest]:
    root.mkdir(parents=True, exist_ok=True)
    signer = Ed25519Signer.generate("key_1")
    files = {
        "events.jsonl": b'{"seq":1}\n',
        "checkpoints.jsonl": b"",
        "keys.json": json.dumps([signer.public_key().to_dict()]).encode(),
        "README.txt": b"veritas-verify --trust sha256:... bundle/",
    }
    for name, content in files.items():
        (root / name).write_bytes(content)
    manifest = BundleManifest.model_validate(
        _manifest_dict(
            files={name: format_hash(sha256_bytes(content)) for name, content in files.items()},
            key_fingerprints_required=[signer.public_key().fingerprint],
        )
    )
    (root / "manifest.json").write_text(manifest.model_dump_json(), encoding="utf-8")
    return signer, manifest


def test_valid_manifest_roundtrip() -> None:
    manifest = BundleManifest.model_validate(_manifest_dict())
    assert manifest.bundle_version == "1"
    assert manifest.streams[0].event_count == 2
    assert manifest.key_fingerprints_required == ["sha256:" + "a" * 64]
    assert manifest.decrypted_payloads is False


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"bundle_version": "2"}, "Input should be '1'"),
        ({"mode": "partial"}, "Input should be 'full' or 'proof'"),
        ({"generated_at": "2026-12-21T10:00:00+00:00"}, "ending in 'Z'"),
        ({"files": {"/etc/passwd": "sha256:" + "a" * 64}}, "unsafe bundle file path"),
        ({"files": {"../escape": "sha256:" + "a" * 64}}, "unsafe bundle file path"),
        ({"files": {"a\\b": "sha256:" + "a" * 64}}, "forward slashes"),
        ({"files": {"events.jsonl": "not-a-hash"}}, "64 lowercase hex"),
        ({"key_fingerprints_required": ["nope"]}, "64 lowercase hex"),
        ({"unknown": 1}, "Extra inputs are not permitted"),
    ],
)
def test_manifest_rejects_invalid_values(overrides: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError) as exc_info:
        BundleManifest.model_validate(_manifest_dict(**overrides))
    assert message in str(exc_info.value)


def test_manifest_normalizes_bare_fingerprints() -> None:
    manifest = BundleManifest.model_validate(_manifest_dict(key_fingerprints_required=["a" * 64]))
    assert manifest.key_fingerprints_required == ["sha256:" + "a" * 64]


def test_stream_range_validation() -> None:
    with pytest.raises(ValidationError):
        BundleStream(stream_id="s", from_seq=3, to_seq=2, event_count=1, checkpoint_to_seq=3)
    with pytest.raises(ValidationError):
        BundleStream(stream_id="s", from_seq=1, to_seq=3, event_count=2, checkpoint_to_seq=3)
    with pytest.raises(ValidationError):
        BundleStream(stream_id="s", from_seq=1, to_seq=2, event_count=2, checkpoint_to_seq=1)
    with pytest.raises(ValidationError):
        BundleStream(stream_id="s", from_seq=0, to_seq=1, event_count=2, checkpoint_to_seq=1)
    stream = BundleStream(stream_id="s", from_seq=1, to_seq=3, event_count=3, checkpoint_to_seq=5)
    assert stream.event_count == 3


def test_load_bundle_files_and_verify_digests(tmp_path: Path) -> None:
    signer, manifest = _write_bundle(tmp_path / "bundle")
    bundle_dir = tmp_path / "bundle"
    loaded = load_manifest(bundle_dir)
    assert loaded == manifest
    keys = load_keys(bundle_dir)
    assert keys["key_1"] == signer.public_key()
    assert verify_manifest_files(bundle_dir, manifest) == []


def test_verify_manifest_files_detects_tampering_and_missing(tmp_path: Path) -> None:
    _, manifest = _write_bundle(tmp_path / "bundle")
    bundle_dir = tmp_path / "bundle"

    (bundle_dir / "events.jsonl").write_bytes(b'{"seq":2}\n')
    errors = verify_manifest_files(bundle_dir, manifest)
    assert errors == ["digest mismatch for events.jsonl"]

    (bundle_dir / "README.txt").unlink()
    errors = verify_manifest_files(bundle_dir, manifest)
    assert "missing file listed in manifest: README.txt" in errors


def test_verify_manifest_files_rejects_unsafe_paths(tmp_path: Path) -> None:
    bundle_dir = tmp_path / "bundle"
    bundle_dir.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_bytes(b"secret")
    (bundle_dir / "link.txt").symlink_to(outside)

    digest = format_hash(sha256_bytes(b"secret"))
    base = BundleManifest.model_validate(_manifest_dict())
    unsafe = base.model_copy(update={"files": {"../outside.txt": digest}})
    assert verify_manifest_files(bundle_dir, unsafe) == ["unsafe path in manifest: ../outside.txt"]

    symlinked = base.model_copy(update={"files": {"link.txt": digest}})
    assert verify_manifest_files(bundle_dir, symlinked) == [
        "path escapes bundle directory: link.txt"
    ]


def test_key_entry_and_load_keys_validation(tmp_path: Path) -> None:
    signer = Ed25519Signer.generate("key_1")
    record = signer.public_key().to_dict()
    entry = KeyEntry.model_validate(record)
    assert entry.to_public_key() == signer.public_key()

    with pytest.raises(ValidationError):
        KeyEntry.model_validate({**record, "algorithm": "rsa"})
    with pytest.raises(ValidationError):
        KeyEntry.model_validate({**record, "public_key": "zz"})
    with pytest.raises(ValidationError):
        KeyEntry.model_validate({**record, "valid_until": "not-a-time"})
    with pytest.raises(ValidationError):
        KeyEntry.model_validate({**record, "extra": True})

    keys_path = tmp_path / "keys.json"
    keys_path.write_text(
        json.dumps([{**record, "fingerprint": "sha256:" + "0" * 64}]), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="fingerprint does not match"):
        load_keys(tmp_path)

    keys_path.write_text(json.dumps([record, record]), encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate key id"):
        load_keys(tmp_path)

    keys_path.write_text(json.dumps({"id": "key_1"}), encoding="utf-8")
    with pytest.raises(ValueError, match="JSON array"):
        load_keys(tmp_path)
