"""Durable SQLite spool for pending ingest batches.

The spool is the SDK's source of truth for unsent batches: a batch is written
(with its idempotency key) before any network attempt and deleted only after the
API acknowledges it, so a crash or outage never duplicates or loses data
(redelivery reuses the same ``Idempotency-Key``).

Bounded by ``spool_max_mb`` with the configured fail mode: ``spool`` waits up to
the block timeout then raises, ``open`` drops with a warning, ``closed`` raises
immediately.
"""

from __future__ import annotations

import sqlite3
import threading
import time
import uuid
import warnings
from pathlib import Path

from .errors import VeritasSpoolFull, VeritasUnavailable


class Spool:
    def __init__(
        self,
        path: str,
        *,
        max_bytes: int,
        fail_mode: str = "spool",
        block_timeout_s: float = 5.0,
    ) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.max_bytes = max_bytes
        self.fail_mode = fail_mode
        self.block_timeout_s = block_timeout_s
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=FULL")
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS batches (
                id TEXT PRIMARY KEY,
                payload BLOB NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0,
                next_attempt_at REAL NOT NULL DEFAULT 0,
                created_at REAL NOT NULL
            )
            """
        )
        self._conn.commit()

    def _used_bytes(self) -> int:
        row = self._conn.execute("SELECT COALESCE(SUM(length(payload)), 0) FROM batches").fetchone()
        return int(row[0])

    def add(self, payload: bytes, *, idempotency_key: str | None = None) -> str | None:
        """Persist a batch; returns its key, or None when dropped (``open`` mode).

        Raises ``VeritasSpoolFull`` (``spool`` after blocking) or
        ``VeritasUnavailable`` (``closed``).
        """
        deadline = time.monotonic() + self.block_timeout_s
        while True:
            with self._lock:
                if self._used_bytes() + len(payload) <= self.max_bytes:
                    batch_id = idempotency_key or uuid.uuid4().hex
                    self._conn.execute(
                        "INSERT OR REPLACE INTO batches "
                        "(id, payload, attempts, next_attempt_at, created_at) "
                        "VALUES (?, ?, 0, 0, ?)",
                        (batch_id, payload, time.time()),
                    )
                    self._conn.commit()
                    return batch_id
            if self.fail_mode == "open":
                warnings.warn(
                    "VeritasLayer spool is full: dropping batch (fail_mode=open)",
                    RuntimeWarning,
                    stacklevel=2,
                )
                return None
            if self.fail_mode == "closed":
                raise VeritasUnavailable("spool is full and fail_mode is 'closed'")
            if time.monotonic() >= deadline:
                raise VeritasSpoolFull("spool is full; the batch was not persisted")
            time.sleep(0.02)

    def next_pending(self) -> tuple[str, bytes, int] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT id, payload, attempts FROM batches WHERE next_attempt_at <= ? "
                "ORDER BY created_at LIMIT 1",
                (time.time(),),
            ).fetchone()
        if row is None:
            return None
        return str(row[0]), bytes(row[1]), int(row[2])

    def remove(self, batch_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM batches WHERE id = ?", (batch_id,))
            self._conn.commit()

    def reschedule(self, batch_id: str, *, attempts: int, delay_s: float) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE batches SET attempts = ?, next_attempt_at = ? WHERE id = ?",
                (attempts, time.time() + max(0.0, delay_s), batch_id),
            )
            self._conn.commit()

    def count(self) -> int:
        with self._lock:
            row = self._conn.execute("SELECT count(*) FROM batches").fetchone()
        return int(row[0])

    def used_bytes(self) -> int:
        with self._lock:
            return self._used_bytes()

    def close(self) -> None:
        with self._lock:
            self._conn.close()
