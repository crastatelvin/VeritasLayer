"""Write-once object storage for payloads, checkpoints, anchors and exports.

Object keys follow DESIGN §6.4::

    orgs/<org_id>/payloads/<event_id>.json.zst.enc
    orgs/<org_id>/checkpoints/<stream_hash>/<to_seq>.json
    orgs/<org_id>/exports/<export_id>/bundle.zip
    orgs/<org_id>/anchors/<checkpoint_hash>.json

``LocalFSStore`` implements write-once semantics with ``O_CREAT|O_EXCL``, fsync of
the file and its directory, and a final ``0444`` mode. ``S3ObjectStore`` is a stub
until the production adapter lands (M4.9).

Orphan objects from failed database transactions are harmless by design: nothing
references them, and ingest treats an existing object as valid only after reading
it back and matching the expected hash (DESIGN §5.4 step 4).
"""

from __future__ import annotations

import hashlib
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Protocol, runtime_checkable


class ObjectStoreError(Exception):
    """Base class for object-store failures."""


class InvalidObjectKey(ObjectStoreError, ValueError):
    """The object key is empty, absolute or escapes the store root."""


class ObjectAlreadyExists(ObjectStoreError):
    """Write-once violation: the object already exists."""


class ObjectNotFound(ObjectStoreError, KeyError):
    """The requested object does not exist."""


class ObjectHashMismatch(ObjectStoreError):
    """Stored bytes do not match the expected SHA-256."""


@runtime_checkable
class ObjectStore(Protocol):
    """Write-once object-store contract used by the ingest and export paths."""

    def put(self, key: str, data: bytes) -> None: ...

    def put_or_verify(self, key: str, data: bytes) -> bool: ...

    def put_many_or_verify(self, items: list[tuple[str, bytes]]) -> list[bool]: ...

    def get(self, key: str) -> bytes: ...

    def read_verified(self, key: str, expected_sha256: bytes) -> bytes: ...

    def exists(self, key: str) -> bool: ...

    def schedule_lifecycle_delete(
        self, keys: list[str], *, not_before: datetime, reason: str
    ) -> None:
        """Hook for deleting ciphertext after WORM retention (S3 lifecycle/legal hold).

        Local WORM storage keeps ciphertext forever; crypto-shredding already makes
        it unreadable, so the local implementation is a no-op.
        """
        ...


class LocalFSStore:
    """Filesystem-backed write-once store rooted at a directory (``.data/objects``)."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root).resolve()
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        if not key or "\x00" in key or key.startswith("/"):
            raise InvalidObjectKey(f"invalid object key: {key!r}")
        parts = key.split("/")
        if any(part in ("", ".", "..") for part in parts):
            raise InvalidObjectKey(f"invalid object key: {key!r}")
        candidate = (self.root / key).resolve()
        if candidate == self.root or not candidate.is_relative_to(self.root):
            raise InvalidObjectKey(f"object key escapes the store root: {key!r}")
        return candidate

    def put(self, key: str, data: bytes) -> None:
        """Write ``data`` once. Raises :class:`ObjectAlreadyExists` if the key exists."""
        path = self._path(key)
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError as exc:
            raise ObjectAlreadyExists(f"object already exists: {key}") from exc
        try:
            with os.fdopen(fd, "wb", closefd=False) as handle:
                handle.write(data)
                handle.flush()
                os.fsync(fd)
        except BaseException:
            # A partial object stays behind (write-once); it is an orphan because the
            # caller's transaction will not commit a reference to it.
            raise
        finally:
            os.close(fd)
        os.chmod(path, 0o444)
        self._fsync_dir(path.parent)

    def put_or_verify(self, key: str, data: bytes) -> bool:
        """Write once, or verify an existing object. Returns True if newly written.

        This is the ingest retry path: an object left by a failed transaction is
        accepted only if its bytes match. A mismatch is a hard failure.
        """
        try:
            self.put(key, data)
        except ObjectAlreadyExists:
            existing = self.get(key)
            if hashlib.sha256(existing).digest() != hashlib.sha256(data).digest():
                raise ObjectHashMismatch(f"existing object content differs: {key}") from None
            return False
        return True

    def put_many_or_verify(self, items: list[tuple[str, bytes]]) -> list[bool]:
        """Write a batch of objects once, verifying any existing orphans.

        The ingest hot path stores 100+ payloads per request. Fsyncing each file
        and its parent directory serially is dominated by filesystem round trips;
        this batch writes files concurrently, verifies existing objects with the
        same SHA-256 rule as put_or_verify, and fsyncs each parent directory once
        after every file is durable. A partial failure leaves unreferenced orphan
        files, exactly like the single-object path.
        """
        if not items:
            return []
        paths: list[Path] = []
        parents: dict[Path, None] = {}
        for key, _data in items:
            path = self._path(key)
            paths.append(path)
            parents[path.parent] = None
        for parent in parents:
            parent.mkdir(mode=0o700, parents=True, exist_ok=True)

        def write(path: Path, data: bytes) -> bool:
            try:
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError:
                existing = path.read_bytes()
                if hashlib.sha256(existing).digest() != hashlib.sha256(data).digest():
                    raise ObjectHashMismatch(f"existing object content differs: {path}") from None
                return False
            try:
                with os.fdopen(fd, "wb", closefd=False) as handle:
                    handle.write(data)
                    handle.flush()
                    os.fsync(fd)
            finally:
                os.close(fd)
            os.chmod(path, 0o444)
            return True

        workers = min(16, len(items))
        with ThreadPoolExecutor(max_workers=workers) as executor:
            futures = [
                executor.submit(write, path, data)
                for path, (_key, data) in zip(paths, items, strict=True)
            ]
            results: list[bool] = []
            first_error: BaseException | None = None
            for future in futures:
                try:
                    results.append(future.result())
                except BaseException as exc:
                    if first_error is None:
                        first_error = exc
                    results.append(False)
        if first_error is not None:
            raise first_error
        for parent in parents:
            self._fsync_dir(parent)
        return results

    def get(self, key: str) -> bytes:
        path = self._path(key)
        try:
            return path.read_bytes()
        except FileNotFoundError as exc:
            raise ObjectNotFound(key) from exc

    def read_verified(self, key: str, expected_sha256: bytes) -> bytes:
        """Read an object and check ``SHA-256(data) == expected_sha256``."""
        if len(expected_sha256) != 32:
            raise ValueError("expected_sha256 must be 32 bytes")
        data = self.get(key)
        if hashlib.sha256(data).digest() != expected_sha256:
            raise ObjectHashMismatch(f"object hash mismatch: {key}")
        return data

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()

    def schedule_lifecycle_delete(
        self, keys: list[str], *, not_before: datetime, reason: str
    ) -> None:
        """Local WORM store never deletes ciphertext; crypto-shredding is authoritative."""
        del keys, not_before, reason

    @staticmethod
    def _fsync_dir(path: Path) -> None:
        fd = os.open(path, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


class S3ObjectStore:
    """S3 adapter placeholder (Object Lock Compliance, versioning, If-None-Match: *).

    The production adapter lands with deployment work (M4.9); local and CE use
    :class:`LocalFSStore`. Constructing this class fails loudly instead of
    pretending to store data.
    """

    def __init__(self, *args: object, **kwargs: object) -> None:
        raise NotImplementedError(
            "S3 object storage is not implemented yet (M4.9); use VERITAS_OBJECT_STORE=local"
        )

    def put_many_or_verify(self, items: list[tuple[str, bytes]]) -> list[bool]:
        raise NotImplementedError(
            "S3 object storage is not implemented yet (M4.9); use VERITAS_OBJECT_STORE=local"
        )

    def schedule_lifecycle_delete(
        self, keys: list[str], *, not_before: datetime, reason: str
    ) -> None:
        """S3 Object Lock lifecycle/legal-hold hook placeholder (M4.9)."""
        del keys, not_before, reason
        raise NotImplementedError(
            "S3 lifecycle deletion is not implemented yet (M4.9); use VERITAS_OBJECT_STORE=local"
        )
