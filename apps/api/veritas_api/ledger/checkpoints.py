"""Checkpoint construction: Merkle root, signature, chain link and object storage.

A checkpoint commits to the event hashes of a stream range ``(from_seq, to_seq]``.
It chains to the previous checkpoint, is signed with the org's Ed25519 key, is
stored write-once both in Postgres and in object storage, and is idempotent per
``to_seq`` (a rerun sees the existing row and skips).

DESIGN §5.5. The checkpoint JSON matches the offline verifier's field names and
hash formats (``sha256:<hex>``), so ``veritas-verify`` can validate it unchanged.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from pathlib import Path
from typing import Any

from veritas_verify.canonical import format_hash, parse_hash, sha256_bytes
from veritas_verify.checkpoints import (
    Ed25519Signer,
    compute_checkpoint_hash,
    sign_checkpoint,
    verify_checkpoint_signature,
)
from veritas_verify.merkle import merkle_root

from ..crypto import load_or_create_signer
from ..db import DbConnection, advisory_lock, execute, fetchall, fetchone, tenant_connection
from ..errors import LedgerIntegrityError
from ..log import get_logger
from ..settings import Settings
from ..storage import ObjectHashMismatch, ObjectStore, ObjectStoreError
from ..timeutil import isoformat_z, utcnow

log = get_logger("checkpoints")


async def org_signer(conn: DbConnection, settings: Settings, org_id: uuid.UUID) -> Ed25519Signer:
    """Load (or create) and register this org's Ed25519 signing key."""
    signer = load_or_create_signer(
        Path(settings.data_dir) / "keys" / "orgs" / str(org_id) / "checkpoint-ed25519.key",
        env=settings.env,
        allow_local_keys=settings.allow_local_keys,
    )
    return await _get_or_create_signing_key(conn, org_id, signer)


async def _get_or_create_signing_key(
    conn: DbConnection, org_id: uuid.UUID, signer: Ed25519Signer
) -> Ed25519Signer:
    """Register the local public key for this org and return a signer with the DB key id."""
    public = signer.public_key()
    row = await fetchone(
        conn, "SELECT id FROM signing_keys WHERE fingerprint = %s", (public.fingerprint,)
    )
    if row is None:
        await execute(
            conn,
            """
            INSERT INTO signing_keys (id, org_id, algorithm, public_key, fingerprint)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (fingerprint) DO NOTHING
            """,
            (uuid.uuid4(), org_id, public.algorithm, public.public_key, public.fingerprint),
        )
        row = await fetchone(
            conn, "SELECT id FROM signing_keys WHERE fingerprint = %s", (public.fingerprint,)
        )
    if row is None:  # pragma: no cover - insert or conflict guarantees a row
        raise LedgerIntegrityError("checkpoint signing key could not be registered")
    key_id = str(row["id"])
    if signer.key_id == key_id:
        return signer
    return Ed25519Signer.from_private_bytes(key_id, signer.private_bytes())


def _checkpoint_document(signed: dict[str, Any]) -> bytes:
    return json.dumps(signed, sort_keys=True, separators=(",", ":")).encode()


async def checkpoint_stream(
    settings: Settings,
    org_id: uuid.UUID,
    stream_id: str,
    *,
    object_store: ObjectStore,
) -> dict[str, Any] | None:
    """Checkpoint all pending events of one stream. Returns the checkpoint or None."""
    async with tenant_connection(settings, org_id=org_id) as conn:
        # The same per-stream lock ingest uses: no writes can interleave while the
        # range, Merkle root and signature are computed.
        await advisory_lock(conn, f"{org_id}:{stream_id}")
        last = await fetchone(
            conn,
            """
            SELECT to_seq, checkpoint_hash FROM ledger_checkpoints
            WHERE org_id = %s AND stream_id = %s
            ORDER BY to_seq DESC LIMIT 1
            """,
            (org_id, stream_id),
        )
        from_seq: int = last["to_seq"] if last is not None else 0
        prev_checkpoint_hash: bytes = last["checkpoint_hash"] if last is not None else bytes(32)
        head = await fetchone(
            conn,
            """
            SELECT seq FROM ledger_events
            WHERE org_id = %s AND stream_id = %s
            ORDER BY seq DESC LIMIT 1
            """,
            (org_id, stream_id),
        )
        if head is None or head["seq"] <= from_seq:
            return None
        to_seq: int = head["seq"]

        # The Merkle root is a cumulative tree head over every event up to to_seq
        # (RFC 6962 style), so inclusion and consistency proofs are standard; from_seq
        # only marks which events are new since the previous checkpoint. See ADR 0017.
        rows = await fetchall(
            conn,
            """
            SELECT seq, event_hash FROM ledger_events
            WHERE org_id = %s AND stream_id = %s AND seq <= %s
            ORDER BY seq
            """,
            (org_id, stream_id, to_seq),
        )
        if [row["seq"] for row in rows] != list(range(1, to_seq + 1)):
            raise LedgerIntegrityError("ledger stream has a sequence gap; refusing to checkpoint")
        event_hashes = [row["event_hash"] for row in rows]
        root = merkle_root(event_hashes)

        signer = await org_signer(conn, settings, org_id)

        now = utcnow()
        signed = sign_checkpoint(
            {
                "org_id": str(org_id),
                "stream_id": stream_id,
                "from_seq": from_seq,
                "to_seq": to_seq,
                "event_count": to_seq - from_seq,
                "merkle_root": format_hash(root),
                "head_event_hash": format_hash(event_hashes[-1]),
                "prev_checkpoint_hash": format_hash(prev_checkpoint_hash),
                "created_at": isoformat_z(now),
            },
            signer,
        )
        # Self-check before persisting: the signature must verify against the public key.
        if not verify_checkpoint_signature(signed, signer.public_key()):
            raise LedgerIntegrityError("checkpoint signature self-check failed")
        checkpoint_hash = parse_hash(signed["checkpoint_hash"])
        if compute_checkpoint_hash(signed) != checkpoint_hash:  # pragma: no cover
            raise LedgerIntegrityError("checkpoint hash mismatch after signing")

        object_key = (
            f"orgs/{org_id}/checkpoints/{sha256_bytes(stream_id.encode()).hex()}/{to_seq}.json"
        )
        try:
            await asyncio.to_thread(
                object_store.put_or_verify, object_key, _checkpoint_document(signed)
            )
        except ObjectHashMismatch as exc:
            raise LedgerIntegrityError(
                "checkpoint object already exists with different content"
            ) from exc
        except (ObjectStoreError, OSError) as exc:
            raise LedgerIntegrityError("checkpoint could not be written to object storage") from exc

        await execute(
            conn,
            """
            INSERT INTO ledger_checkpoints (
                org_id, stream_id, to_seq, from_seq, event_count, merkle_root,
                head_event_hash, prev_checkpoint_hash, checkpoint_hash,
                signing_key_id, algorithm, signature, created_at
            ) VALUES (
                %s, %s, %s, %s, %s, %s,
                %s, %s, %s,
                %s, %s, %s, %s
            )
            ON CONFLICT (org_id, stream_id, to_seq) DO NOTHING
            """,
            (
                org_id,
                stream_id,
                to_seq,
                from_seq,
                to_seq - from_seq,
                root,
                event_hashes[-1],
                prev_checkpoint_hash,
                checkpoint_hash,
                uuid.UUID(str(signed["signing_key_id"])),
                signed["algorithm"],
                bytes.fromhex(signed["signature"]),
                now,
            ),
        )
        return signed
