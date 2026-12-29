"""Unit tests for the write-once LocalFS object store."""

from __future__ import annotations

import hashlib
import os
import stat
from pathlib import Path

import pytest

from veritas_api.storage import (
    InvalidObjectKey,
    LocalFSStore,
    ObjectAlreadyExists,
    ObjectHashMismatch,
    ObjectNotFound,
    ObjectStore,
    S3ObjectStore,
)

KEY = "orgs/org_01JFG8/payloads/evt_01JFG8.json.zst.enc"


@pytest.fixture
def store(tmp_path: Path) -> LocalFSStore:
    return LocalFSStore(tmp_path / "objects")


def test_store_root_is_owner_only(tmp_path: Path) -> None:
    store = LocalFSStore(tmp_path / "objects")
    assert store.root.is_dir()
    assert stat.S_IMODE(store.root.stat().st_mode) == 0o700


def test_put_get_exists_roundtrip(store: LocalFSStore) -> None:
    assert isinstance(store, ObjectStore)
    data = b"ciphertext bytes"
    assert not store.exists(KEY)
    store.put(KEY, data)
    assert store.exists(KEY)
    assert store.get(KEY) == data
    path = store.root / KEY
    assert path.is_file()
    assert stat.S_IMODE(path.stat().st_mode) == 0o444


def test_overwrite_is_refused_and_content_unchanged(store: LocalFSStore) -> None:
    store.put(KEY, b"original")
    with pytest.raises(ObjectAlreadyExists):
        store.put(KEY, b"replacement")
    assert store.get(KEY) == b"original"


def test_put_or_verify_accepts_identical_orphan(store: LocalFSStore) -> None:
    data = b"orphan from a failed transaction"
    assert store.put_or_verify(KEY, data) is True
    # Retry after the DB transaction failed: identical object is safe to reuse.
    assert store.put_or_verify(KEY, data) is False
    with pytest.raises(ObjectHashMismatch):
        store.put_or_verify(KEY, b"different bytes")


def test_put_many_or_verify_batches_writes_and_fsyncs_each_parent_once(
    store: LocalFSStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    items = [
        (f"orgs/org_1/payloads/evt_{index}.json", f"payload-{index}".encode()) for index in range(4)
    ] + [("orgs/org_1/checkpoints/stream_1/1.json", b"checkpoint")]
    fsynced: list[Path] = []
    real_fsync_dir = LocalFSStore._fsync_dir

    def record_fsync(path: Path) -> None:
        fsynced.append(path)
        real_fsync_dir(path)

    monkeypatch.setattr(LocalFSStore, "_fsync_dir", staticmethod(record_fsync))
    assert store.put_many_or_verify([]) == []
    assert store.put_many_or_verify(items) == [True] * len(items)

    parent_dirs = {store.root / key for key, _data in items}
    expected_dirs = {path.parent for path in parent_dirs}
    assert sorted(fsynced) == sorted(expected_dirs)  # one dir fsync per parent, not per file
    for key, data in items:
        path = store.root / key
        assert path.read_bytes() == data
        assert stat.S_IMODE(path.stat().st_mode) == 0o444

    # Re-running the batch reuses identical orphans without rewriting them.
    assert store.put_many_or_verify(items) == [False] * len(items)


def test_put_many_or_verify_rejects_mismatched_existing_object(store: LocalFSStore) -> None:
    store.put("orgs/org_1/payloads/a.json", b"original")
    with pytest.raises(ObjectHashMismatch):
        store.put_many_or_verify(
            [
                ("orgs/org_1/payloads/b.json", b"new"),
                ("orgs/org_1/payloads/a.json", b"changed"),
            ]
        )
    # The new write is a harmless unreferenced orphan; the existing object is intact.
    assert store.get("orgs/org_1/payloads/b.json") == b"new"
    assert store.get("orgs/org_1/payloads/a.json") == b"original"


def test_read_verified_checks_hash(store: LocalFSStore) -> None:
    data = b"payload"
    store.put(KEY, data)
    digest = hashlib.sha256(data).digest()
    assert store.read_verified(KEY, digest) == data
    with pytest.raises(ObjectHashMismatch, match="hash mismatch"):
        store.read_verified(KEY, hashlib.sha256(b"other").digest())
    with pytest.raises(ValueError, match="32 bytes"):
        store.read_verified(KEY, b"short")


def test_missing_object(store: LocalFSStore) -> None:
    assert not store.exists(KEY)
    with pytest.raises(ObjectNotFound):
        store.get(KEY)


@pytest.mark.parametrize(
    "key",
    ["", "/etc/passwd", "../escape", "orgs/../../escape", "orgs//payload", "a/./b", "with\x00nul"],
)
def test_invalid_keys_are_rejected(store: LocalFSStore, key: str) -> None:
    with pytest.raises(InvalidObjectKey):
        store.put(key, b"data")
    with pytest.raises(InvalidObjectKey):
        store.get(key)
    with pytest.raises(InvalidObjectKey):
        store.exists(key)


def test_symlink_escape_is_rejected(store: LocalFSStore, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    link = store.root / "orgs"
    link.symlink_to(outside)
    with pytest.raises(InvalidObjectKey, match="escapes"):
        store.put("orgs/org_1/payloads/evt_1", b"data")


def test_s3_store_is_an_honest_stub() -> None:
    with pytest.raises(NotImplementedError, match=r"M4\.9"):
        S3ObjectStore(bucket="example")


def test_put_leaves_no_writable_file(store: LocalFSStore) -> None:
    store.put(KEY, b"data")
    path = store.root / KEY
    assert not os.access(path, os.W_OK)
