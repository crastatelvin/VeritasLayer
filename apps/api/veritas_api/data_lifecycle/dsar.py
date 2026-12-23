"""DSAR workflow: intake, two-person approval, access bundle and crypto-shredding erasure.

An access request locates every ledger event projected with the subject's keyed
reference hash, reveals active payloads under the ``payload:reveal`` permission
(ledgered), verifies the affected streams and produces a downloadable zip bundle.

An erasure request requires two-person approval, re-checks active legal holds in
the same transaction as key destruction (``FOR SHARE``), destroys each matching
event key, appends one ``data.erased`` tombstone per affected stream carrying the
subject hash, event ids, key ids, legal basis, approver ids and timestamp, records
the destruction in the append-only ``key_destroyed_audit`` table, and runs an
automatic chain/coverage verification ("verify after erasure").
"""

from __future__ import annotations

import asyncio
import io
import uuid
import zipfile
from datetime import datetime
from typing import Any

from psycopg.types.json import Jsonb

from veritas_verify.canonical import canonicalize, format_hash, sha256_bytes
from veritas_verify.events import verify_event_chain

from ..crypto import (
    KeyUnwrapError,
    LocalKeyProvider,
    PayloadSealError,
    decompress,
    decrypt_payload,
    encrypt_payload,
    payload_aad,
    unwrap_event_key,
)
from ..db import DbConnection, DbRow, advisory_lock, execute, fetchall, fetchone
from ..errors import Conflict, Forbidden, NotFound, ValidationFailed
from ..identity.dependencies import Principal, principal_creator_id
from ..ledger.access import append_access_event, append_inline_event, default_project_id
from ..ledger.keys import get_or_create_tenant_dek
from ..log import current_request_id
from ..metrics import VERIFICATION_FAILURES_TOTAL
from ..settings import Settings
from ..storage import ObjectStore, ObjectStoreError
from ..subjects import subject_ref_hash
from ..timeutil import isoformat_z, utcnow
from .holds import event_hold_contexts, load_active_holds, matching_hold
from .schemas import (
    DsarApproveRequest,
    DsarCreateRequest,
    DsarRejectRequest,
    DsarView,
)

TOMBSTONE_TYPES = ("data.erased", "retention.expired")


def _actor(principal: Principal) -> dict[str, str]:
    if principal.kind == "api_key":
        return {"type": "api_key", "id": str(principal.api_key_id)}
    return {"type": "user", "id": str(principal.user_id)}


def _display_aad(org_id: uuid.UUID, subject_hash: bytes) -> bytes:
    return f"vl:subject-display:v1:{org_id}:{subject_hash.hex()}".encode()


async def _encrypt_display_ref(
    conn: DbConnection,
    key_provider: LocalKeyProvider,
    org_id: uuid.UUID,
    subject_hash: bytes,
    display_ref: str,
) -> bytes:
    tenant_dek = await get_or_create_tenant_dek(conn, org_id, key_provider)
    return encrypt_payload(
        display_ref.encode("utf-8"), tenant_dek, _display_aad(org_id, subject_hash)
    )


async def _decrypt_display_ref(
    conn: DbConnection,
    key_provider: LocalKeyProvider,
    org_id: uuid.UUID,
    subject_hash: bytes,
    encrypted: Any,
) -> str | None:
    if encrypted is None:
        return None
    try:
        tenant_dek = await get_or_create_tenant_dek(conn, org_id, key_provider)
        raw = decrypt_payload(bytes(encrypted), tenant_dek, _display_aad(org_id, subject_hash))
        return raw.decode("utf-8")
    except KeyUnwrapError, PayloadSealError, UnicodeDecodeError, ValueError:
        return None


async def _row_view(
    conn: DbConnection,
    key_provider: LocalKeyProvider,
    org_id: uuid.UUID,
    row: DbRow,
) -> DsarView:
    subject_hash = bytes(row["subject_ref_hash"])
    display_ref = await _decrypt_display_ref(
        conn, key_provider, org_id, subject_hash, row.get("display_ref_enc")
    )
    return DsarView(
        id=row["id"],
        kind=row["kind"],
        subject_id=row["subject_id"],
        subject_ref_hash=subject_hash.hex(),
        display_ref=display_ref,
        status=row["status"],
        requested_by=row["requested_by"],
        approved_by=row["approved_by"],
        legal_basis=row["legal_basis"],
        result=dict(row["result"] or {}),
        created_at=row["created_at"],
        approved_at=row["approved_at"],
        rejected_at=row["rejected_at"],
        rejection_reason=row["rejection_reason"],
        completed_at=row["completed_at"],
    )


async def _load_request(
    conn: DbConnection,
    org_id: uuid.UUID,
    dsar_id: uuid.UUID,
    *,
    for_update: bool = False,
) -> DbRow | None:
    if for_update:
        query = """
            SELECT r.*, s.subject_ref_hash, s.display_ref_enc
            FROM dsar_requests r
            JOIN data_subjects s ON s.id = r.subject_id AND s.org_id = r.org_id
            WHERE r.org_id = %s AND r.id = %s
            FOR UPDATE OF r
        """
    else:
        query = """
            SELECT r.*, s.subject_ref_hash, s.display_ref_enc
            FROM dsar_requests r
            JOIN data_subjects s ON s.id = r.subject_id AND s.org_id = r.org_id
            WHERE r.org_id = %s AND r.id = %s
        """
    return await fetchone(conn, query, (org_id, dsar_id))


async def _log_created(
    conn: DbConnection,
    principal: Principal,
    *,
    dsar_id: uuid.UUID,
    kind: str,
    subject_hash: bytes,
    legal_basis: str | None,
) -> None:
    org_id = principal.org_id
    project_id = await default_project_id(conn, org_id)
    actor = _actor(principal)
    await append_inline_event(
        conn,
        org_id=org_id,
        project_id=project_id,
        stream_id="governance",
        event_type="dsar.created",
        actor=actor,
        payload_inline={
            "dsar_id": str(dsar_id),
            "kind": kind,
            "subject_ref_hash": subject_hash.hex(),
            "legal_basis": legal_basis,
        },
    )
    await append_access_event(
        conn,
        org_id=org_id,
        project_id=project_id,
        actor=actor,
        action="dsar.created",
        resource=f"dsar:{dsar_id}",
        request_id=current_request_id(),
    )


async def create_dsar(
    conn: DbConnection,
    settings: Settings,
    key_provider: LocalKeyProvider,
    principal: Principal,
    payload: DsarCreateRequest,
) -> DsarView:
    org_id = principal.org_id
    digest = subject_ref_hash(settings, payload.subject_ref)
    subject = await fetchone(
        conn,
        "SELECT * FROM data_subjects WHERE org_id = %s AND subject_ref_hash = %s",
        (org_id, digest),
    )
    if subject is None:
        encrypted = (
            await _encrypt_display_ref(conn, key_provider, org_id, digest, payload.display_ref)
            if payload.display_ref is not None
            else None
        )
        subject = await fetchone(
            conn,
            """
            INSERT INTO data_subjects (org_id, subject_ref_hash, display_ref_enc)
            VALUES (%s, %s, %s)
            ON CONFLICT (org_id, subject_ref_hash) DO NOTHING
            RETURNING *
            """,
            (org_id, digest, encrypted),
        )
        if subject is None:
            subject = await fetchone(
                conn,
                "SELECT * FROM data_subjects WHERE org_id = %s AND subject_ref_hash = %s",
                (org_id, digest),
            )
    elif payload.display_ref is not None and subject["display_ref_enc"] is None:
        encrypted = await _encrypt_display_ref(
            conn, key_provider, org_id, digest, payload.display_ref
        )
        subject = await fetchone(
            conn,
            """
            UPDATE data_subjects SET display_ref_enc = %s
            WHERE org_id = %s AND id = %s
            RETURNING *
            """,
            (encrypted, org_id, subject["id"]),
        )
    assert subject is not None
    requested_by = principal_creator_id(principal)
    row = await fetchone(
        conn,
        """
        INSERT INTO dsar_requests (
            org_id, kind, subject_id, status, requested_by, legal_basis
        ) VALUES (%s, %s, %s, 'received', %s, %s)
        RETURNING *
        """,
        (org_id, payload.kind, subject["id"], requested_by, payload.legal_basis),
    )
    assert row is not None
    await _log_created(
        conn,
        principal,
        dsar_id=row["id"],
        kind=payload.kind,
        subject_hash=digest,
        legal_basis=payload.legal_basis,
    )
    merged = {
        **row,
        "subject_ref_hash": subject["subject_ref_hash"],
        "display_ref_enc": subject["display_ref_enc"],
    }
    return await _row_view(conn, key_provider, org_id, merged)


async def list_dsars(
    conn: DbConnection, key_provider: LocalKeyProvider, org_id: uuid.UUID
) -> list[DsarView]:
    rows = await fetchall(
        conn,
        """
        SELECT r.*, s.subject_ref_hash, s.display_ref_enc
        FROM dsar_requests r
        JOIN data_subjects s ON s.id = r.subject_id AND s.org_id = r.org_id
        WHERE r.org_id = %s
        ORDER BY r.created_at DESC, r.id DESC
        """,
        (org_id,),
    )
    return [await _row_view(conn, key_provider, org_id, row) for row in rows]


async def get_dsar(
    conn: DbConnection,
    key_provider: LocalKeyProvider,
    org_id: uuid.UUID,
    dsar_id: uuid.UUID,
) -> DsarView:
    row = await _load_request(conn, org_id, dsar_id)
    if row is None:
        raise NotFound("DSAR request not found")
    return await _row_view(conn, key_provider, org_id, row)


async def approve_dsar(
    conn: DbConnection,
    settings: Settings,
    key_provider: LocalKeyProvider,
    principal: Principal,
    dsar_id: uuid.UUID,
    payload: DsarApproveRequest | None,
) -> DsarView:
    org_id = principal.org_id
    await advisory_lock(conn, f"lifecycle:{org_id}")
    row = await _load_request(conn, org_id, dsar_id, for_update=True)
    if row is None:
        raise NotFound("DSAR request not found")
    if row["status"] not in ("received", "verifying"):
        raise Conflict(f"DSAR request is {row['status']}, not awaiting approval")
    if row["requested_by"] is not None and principal.user_id == row["requested_by"]:
        raise Forbidden("the requester cannot approve their own DSAR request")
    requested_basis = payload.legal_basis if payload is not None else None
    legal_basis = requested_basis if requested_basis is not None else row["legal_basis"]
    updated = await fetchone(
        conn,
        """
        UPDATE dsar_requests
        SET status = 'approved', approved_by = %s, approved_at = now(), legal_basis = %s
        WHERE org_id = %s AND id = %s
        RETURNING *
        """,
        (principal.user_id, legal_basis, org_id, dsar_id),
    )
    assert updated is not None
    project_id = await default_project_id(conn, org_id)
    actor = _actor(principal)
    await append_inline_event(
        conn,
        org_id=org_id,
        project_id=project_id,
        stream_id="governance",
        event_type="dsar.approved",
        actor=actor,
        payload_inline={
            "dsar_id": str(dsar_id),
            "kind": row["kind"],
            "subject_ref_hash": bytes(row["subject_ref_hash"]).hex(),
            "requested_by": str(row["requested_by"]) if row["requested_by"] else None,
            "approved_by": str(principal.user_id),
            "legal_basis": legal_basis,
        },
    )
    await append_access_event(
        conn,
        org_id=org_id,
        project_id=project_id,
        actor=actor,
        action="dsar.approved",
        resource=f"dsar:{dsar_id}",
        request_id=current_request_id(),
    )
    return await _row_view(conn, key_provider, org_id, {**row, **updated})


async def reject_dsar(
    conn: DbConnection,
    settings: Settings,
    key_provider: LocalKeyProvider,
    principal: Principal,
    dsar_id: uuid.UUID,
    payload: DsarRejectRequest,
) -> DsarView:
    del settings
    org_id = principal.org_id
    await advisory_lock(conn, f"lifecycle:{org_id}")
    row = await _load_request(conn, org_id, dsar_id, for_update=True)
    if row is None:
        raise NotFound("DSAR request not found")
    if row["status"] not in ("received", "verifying", "approved"):
        raise Conflict(f"DSAR request is {row['status']}, cannot reject")
    if row["requested_by"] is not None and principal.user_id == row["requested_by"]:
        raise Forbidden("the requester cannot reject their own DSAR request")
    updated = await fetchone(
        conn,
        """
        UPDATE dsar_requests
        SET status = 'rejected', rejected_at = now(), rejection_reason = %s
        WHERE org_id = %s AND id = %s
        RETURNING *
        """,
        (payload.reason, org_id, dsar_id),
    )
    assert updated is not None
    project_id = await default_project_id(conn, org_id)
    actor = _actor(principal)
    await append_inline_event(
        conn,
        org_id=org_id,
        project_id=project_id,
        stream_id="governance",
        event_type="dsar.rejected",
        actor=actor,
        payload_inline={
            "dsar_id": str(dsar_id),
            "kind": row["kind"],
            "subject_ref_hash": bytes(row["subject_ref_hash"]).hex(),
            "reason": payload.reason,
        },
    )
    await append_access_event(
        conn,
        org_id=org_id,
        project_id=project_id,
        actor=actor,
        action="dsar.rejected",
        resource=f"dsar:{dsar_id}",
        request_id=current_request_id(),
    )
    return await _row_view(conn, key_provider, org_id, {**row, **updated})


# --- Subject events -----------------------------------------------------------


async def _subject_events(
    conn: DbConnection, org_id: uuid.UUID, subject_hash: bytes
) -> list[DbRow]:
    return await fetchall(
        conn,
        """
        SELECT e.*
        FROM ledger_events e
        WHERE e.org_id = %s
          AND EXISTS (
              SELECT 1 FROM decisions d
              WHERE d.org_id = e.org_id
                AND d.ledger_event_id = e.event_id
                AND d.subject_ref_hash = %s
          )
        ORDER BY e.stream_id, e.seq
        """,
        (org_id, subject_hash),
    )


async def _decrypt_payloads(
    conn: DbConnection,
    org_id: uuid.UUID,
    key_provider: LocalKeyProvider,
    object_store: ObjectStore,
    events: list[DbRow],
) -> tuple[dict[str, bytes], list[str]]:
    eligible = [event for event in events if event["payload_ref"] and event["key_id"]]
    if not eligible:
        return {}, []
    tenant_dek = await get_or_create_tenant_dek(conn, org_id, key_provider)
    files: dict[str, bytes] = {}
    unavailable: list[str] = []
    for event in eligible:
        event_id = str(event["event_id"])
        key_row = await fetchone(
            conn,
            "SELECT wrapped_key, status FROM encryption_keys WHERE org_id = %s AND id = %s",
            (org_id, event["key_id"]),
        )
        if key_row is None or key_row["status"] != "active" or key_row["wrapped_key"] is None:
            unavailable.append(event_id)
            continue
        try:
            event_key = unwrap_event_key(tenant_dek, key_row["wrapped_key"])
            sealed = await asyncio.to_thread(object_store.get, event["payload_ref"])
            plaintext = decompress(
                decrypt_payload(
                    sealed,
                    event_key,
                    payload_aad(
                        event_id,
                        str(org_id),
                        str(event["stream_id"]),
                        int(event["seq"]),
                    ),
                )
            )
        except KeyUnwrapError, PayloadSealError, ObjectStoreError, ValueError:
            unavailable.append(event_id)
            continue
        files[f"payloads/{event_id}.plaintext.json"] = plaintext
    return files, unavailable


async def _verify_streams(
    conn: DbConnection, org_id: uuid.UUID, stream_ids: set[str]
) -> dict[str, Any]:
    streams: list[dict[str, Any]] = []
    errors: list[str] = []
    for stream_id in sorted(stream_ids):
        rows = await fetchall(
            conn,
            """
            SELECT envelope FROM ledger_events
            WHERE org_id = %s AND stream_id = %s
            ORDER BY seq
            """,
            (org_id, stream_id),
        )
        stream_errors = verify_event_chain([row["envelope"] for row in rows])
        errors.extend(f"{stream_id}: {error}" for error in stream_errors)
        streams.append(
            {
                "stream_id": stream_id,
                "events": len(rows),
                "ok": not stream_errors,
                "errors": stream_errors[:10],
            }
        )
    if errors:
        VERIFICATION_FAILURES_TOTAL.labels(scope="dsar_erasure").inc()
    return {
        "ok": not errors,
        "checked_at": isoformat_z(utcnow()),
        "streams": streams,
        "errors": errors[:20],
    }


def _zip_files(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(files):
            archive.writestr(name, files[name])
    return buffer.getvalue()


# --- Access request -----------------------------------------------------------


async def _execute_access(
    conn: DbConnection,
    org_id: uuid.UUID,
    subject_hash: bytes,
    key_provider: LocalKeyProvider,
    object_store: ObjectStore,
    dsar_id: uuid.UUID,
    legal_basis: str | None,
    requested_by: uuid.UUID | None,
    approved_by: uuid.UUID | None,
    executed_by: uuid.UUID | None,
    now: datetime,
) -> tuple[dict[str, Any], str]:
    events = await _subject_events(conn, org_id, subject_hash)
    event_ids = [str(event["event_id"]) for event in events]
    stream_ids = {str(event["stream_id"]) for event in events}
    payload_files, unavailable = await _decrypt_payloads(
        conn, org_id, key_provider, object_store, events
    )
    verification = await _verify_streams(conn, org_id, stream_ids)
    generated_at = isoformat_z(now)
    metadata = {
        "kind": "access",
        "dsar_id": str(dsar_id),
        "org_id": str(org_id),
        "subject_ref_hash": subject_hash.hex(),
        "legal_basis": legal_basis,
        "requested_by": str(requested_by) if requested_by else None,
        "approved_by": str(approved_by) if approved_by else None,
        "executed_by": str(executed_by) if executed_by else None,
        "generated_at": generated_at,
        "event_ids": event_ids,
        "payload_event_ids": sorted(
            name.removeprefix("payloads/").removesuffix(".plaintext.json") for name in payload_files
        ),
        "unavailable_event_ids": unavailable,
        "verification": verification,
    }
    files: dict[str, bytes] = {
        "dsar.json": canonicalize(metadata),
        "verification.json": canonicalize(verification),
        "events.jsonl": (
            b"\n".join(canonicalize(event["envelope"]) for event in events) + b"\n"
            if events
            else b""
        ),
        "README.txt": (
            "VeritasLayer DSAR access bundle\n"
            f"request: {dsar_id}\n"
            f"events: {len(events)}\n"
            f"payloads: {len(payload_files)}\n"
            "events.jsonl contains the canonical ledger envelopes for every matching "
            "subject event; payloads/ contains decrypted payloads that were still "
            "available under active keys; verification.json records chain checks.\n"
        ).encode(),
    }
    files.update(payload_files)
    archive = _zip_files(files)
    object_key = f"orgs/{org_id}/dsar/{dsar_id}/access-bundle.zip"
    await asyncio.to_thread(object_store.put, object_key, archive)
    result: dict[str, Any] = {
        **metadata,
        "event_count": len(events),
        "payload_count": len(payload_files),
        "bundle_ref": object_key,
        "bundle_sha256": format_hash(sha256_bytes(archive)),
        "verified": verification["ok"],
        "verify_after_erasure": None,
    }
    return result, "completed"


# --- Erasure request ----------------------------------------------------------


async def _verify_after_erasure(
    conn: DbConnection,
    org_id: uuid.UUID,
    events: list[DbRow],
    destroyed: list[DbRow],
) -> dict[str, Any]:
    destroyed_by_stream: dict[str, set[str]] = {}
    for event in destroyed:
        destroyed_by_stream.setdefault(str(event["stream_id"]), set()).add(str(event["event_id"]))
    stream_ids = sorted({str(event["stream_id"]) for event in events})
    errors: list[str] = []
    streams: list[dict[str, Any]] = []
    for stream_id in stream_ids:
        rows = await fetchall(
            conn,
            """
            SELECT envelope FROM ledger_events
            WHERE org_id = %s AND stream_id = %s
            ORDER BY seq
            """,
            (org_id, stream_id),
        )
        envelopes = [row["envelope"] for row in rows]
        chain_errors = verify_event_chain(envelopes)
        covered: set[str] = set()
        tombstone_count = 0
        for envelope in envelopes:
            if envelope.get("event_type") not in TOMBSTONE_TYPES:
                continue
            tombstone_count += 1
            inline = envelope.get("payload_inline") or {}
            if isinstance(inline, dict):
                for item in inline.get("events") or []:
                    if isinstance(item, dict) and isinstance(item.get("event_id"), str):
                        covered.add(item["event_id"])
                for event_id in inline.get("event_ids") or []:
                    if isinstance(event_id, str):
                        covered.add(event_id)
        missing = sorted(destroyed_by_stream.get(stream_id, set()) - covered)
        stream_errors = list(chain_errors)
        if missing:
            stream_errors.extend(
                f"destroyed event not covered by tombstone: {eid}" for eid in missing
            )
        errors.extend(f"{stream_id}: {error}" for error in stream_errors)
        streams.append(
            {
                "stream_id": stream_id,
                "events": len(rows),
                "tombstones": tombstone_count,
                "destroyed_events": len(destroyed_by_stream.get(stream_id, set())),
                "ok": not stream_errors,
                "errors": stream_errors[:10],
            }
        )

    key_ids = sorted({str(event["key_id"]) for event in destroyed if event["key_id"]})
    total_keys = 0
    destroyed_keys = 0
    if key_ids:
        row = await fetchone(
            conn,
            """
            SELECT count(*) AS total,
                   count(*) FILTER (
                       WHERE status = 'destroyed' AND wrapped_key IS NULL
                   ) AS destroyed
            FROM encryption_keys
            WHERE org_id = %s AND id = ANY(%s::uuid[])
            """,
            (org_id, key_ids),
        )
        assert row is not None
        total_keys = int(row["total"])
        destroyed_keys = int(row["destroyed"])
        if total_keys != destroyed_keys:
            errors.append(f"{total_keys - destroyed_keys} destroyed key(s) remain wrapped")
    if errors:
        VERIFICATION_FAILURES_TOTAL.labels(scope="dsar_erasure").inc()
    return {
        "ok": not errors,
        "checked_at": isoformat_z(utcnow()),
        "streams": streams,
        "destroyed_keys_checked": total_keys,
        "destroyed_keys_unreadable": total_keys == destroyed_keys,
        "errors": errors[:20],
    }


async def _execute_erasure(
    conn: DbConnection,
    settings: Settings,
    org_id: uuid.UUID,
    subject_hash: bytes,
    object_store: ObjectStore,
    principal: Principal,
    dsar_id: uuid.UUID,
    legal_basis: str | None,
    requested_by: uuid.UUID | None,
    approved_by: uuid.UUID | None,
    now: datetime,
) -> tuple[dict[str, Any], str]:
    del settings
    events = await _subject_events(conn, org_id, subject_hash)
    holds = await load_active_holds(conn, org_id, for_share=True)
    contexts = await event_hold_contexts(conn, org_id, events)
    held_items: list[dict[str, Any]] = []
    destroyed: list[DbRow] = []
    already_destroyed: list[str] = []
    for event in events:
        hold = matching_hold(holds, contexts[str(event["event_id"])])
        if hold is not None:
            held_items.append(
                {
                    "event_id": str(event["event_id"]),
                    "stream_id": str(event["stream_id"]),
                    "seq": int(event["seq"]),
                    "hold_id": str(hold["id"]),
                    "hold_reason": str(hold["reason"]),
                }
            )
            continue
        if event["key_id"] is None:
            already_destroyed.append(str(event["event_id"]))
            continue
        updated = await fetchone(
            conn,
            """
            UPDATE encryption_keys
            SET wrapped_key = NULL, status = 'destroyed',
                destroyed_at = %s, destroy_reason = 'dsar_erasure'
            WHERE org_id = %s AND id = %s AND status = 'active'
            RETURNING id
            """,
            (now, org_id, event["key_id"]),
        )
        if updated is None:
            already_destroyed.append(str(event["event_id"]))
            continue
        destroyed.append(event)

    actor = _actor(principal)
    executed_by = principal.user_id
    tombstones: list[dict[str, Any]] = []
    destroyed_by_stream: dict[str, list[DbRow]] = {}
    for event in destroyed:
        destroyed_by_stream.setdefault(str(event["stream_id"]), []).append(event)
    for stream_id, stream_events in sorted(destroyed_by_stream.items()):
        payload_inline: dict[str, Any] = {
            "kind": "data_erased",
            "reason": "dsar_erasure",
            "dsar_id": str(dsar_id),
            "subject_ref_hash": subject_hash.hex(),
            "legal_basis": legal_basis,
            "requested_by": str(requested_by) if requested_by else None,
            "approved_by": str(approved_by) if approved_by else None,
            "executed_by": str(executed_by) if executed_by else None,
            "timestamp": isoformat_z(now),
            "events": [
                {
                    "seq": int(event["seq"]),
                    "event_id": str(event["event_id"]),
                    "key_id": str(event["key_id"]),
                }
                for event in stream_events
            ],
            "event_ids": [str(event["event_id"]) for event in stream_events],
            "key_ids": [str(event["key_id"]) for event in stream_events],
        }
        receipt = await append_inline_event(
            conn,
            org_id=org_id,
            project_id=stream_events[0]["project_id"],
            stream_id=stream_id,
            event_type="data.erased",
            actor=actor,
            payload_inline=payload_inline,
        )
        tombstones.append(
            {
                "stream_id": stream_id,
                "event_id": str(receipt["event_id"]),
                "seq": int(receipt["seq"]),
                "event_ids": payload_inline["event_ids"],
                "key_ids": payload_inline["key_ids"],
            }
        )
        for event in stream_events:
            await execute(
                conn,
                """
                INSERT INTO key_destroyed_audit (
                    org_id, key_id, event_id, stream_id, seq, reason,
                    destroyed_at, tombstone_event_id
                ) VALUES (%s, %s, %s, %s, %s, 'dsar_erasure', %s, %s)
                """,
                (
                    org_id,
                    event["key_id"],
                    event["event_id"],
                    event["stream_id"],
                    event["seq"],
                    now,
                    receipt["event_id"],
                ),
            )
        object_store.schedule_lifecycle_delete(
            [str(event["payload_ref"]) for event in stream_events if event["payload_ref"]],
            not_before=now,
            reason="dsar_erasure",
        )

    verification = await _verify_after_erasure(conn, org_id, events, destroyed)
    status = "partially_completed" if held_items else "completed"
    destroyed_keys = [
        {
            "key_id": str(event["key_id"]),
            "event_id": str(event["event_id"]),
            "stream_id": str(event["stream_id"]),
            "seq": int(event["seq"]),
        }
        for event in destroyed
    ]
    result: dict[str, Any] = {
        "kind": "erasure",
        "dsar_id": str(dsar_id),
        "org_id": str(org_id),
        "subject_ref_hash": subject_hash.hex(),
        "legal_basis": legal_basis,
        "requested_by": str(requested_by) if requested_by else None,
        "approved_by": str(approved_by) if approved_by else None,
        "executed_by": str(executed_by) if executed_by else None,
        "executed_at": isoformat_z(now),
        "matched_event_count": len(events),
        "matched_event_ids": [str(event["event_id"]) for event in events],
        "destroyed_count": len(destroyed),
        "destroyed_event_ids": [str(event["event_id"]) for event in destroyed],
        "destroyed_keys": destroyed_keys,
        "key_ids": [item["key_id"] for item in destroyed_keys],
        "already_destroyed_event_ids": already_destroyed,
        "tombstones": tombstones,
        "held_items": held_items,
        "held_event_ids": [item["event_id"] for item in held_items],
        "verify_after_erasure": verification,
        "verified": verification["ok"],
    }
    return result, status


# --- Execution ----------------------------------------------------------------


async def execute_dsar(
    conn: DbConnection,
    settings: Settings,
    key_provider: LocalKeyProvider,
    object_store: ObjectStore,
    principal: Principal,
    dsar_id: uuid.UUID,
) -> DsarView:
    org_id = principal.org_id
    await advisory_lock(conn, f"lifecycle:{org_id}")
    row = await _load_request(conn, org_id, dsar_id, for_update=True)
    if row is None:
        raise NotFound("DSAR request not found")
    if row["status"] != "approved":
        raise Conflict(
            f"DSAR request is {row['status']}; two-person approval is required before execution"
        )
    now = utcnow()
    subject_hash = bytes(row["subject_ref_hash"])
    if row["kind"] == "access":
        result, status = await _execute_access(
            conn,
            org_id,
            subject_hash,
            key_provider,
            object_store,
            dsar_id,
            row["legal_basis"],
            row["requested_by"],
            row["approved_by"],
            principal.user_id,
            now,
        )
    else:
        result, status = await _execute_erasure(
            conn,
            settings,
            org_id,
            subject_hash,
            object_store,
            principal,
            dsar_id,
            row["legal_basis"],
            row["requested_by"],
            row["approved_by"],
            now,
        )
    updated = await fetchone(
        conn,
        """
        UPDATE dsar_requests
        SET status = %s, result = %s, completed_at = %s
        WHERE org_id = %s AND id = %s
        RETURNING *
        """,
        (status, Jsonb(result), now, org_id, dsar_id),
    )
    assert updated is not None
    project_id = await default_project_id(conn, org_id)
    actor = _actor(principal)
    await append_inline_event(
        conn,
        org_id=org_id,
        project_id=project_id,
        stream_id="governance",
        event_type="dsar.executed",
        actor=actor,
        payload_inline={
            "dsar_id": str(dsar_id),
            "kind": row["kind"],
            "status": status,
            "subject_ref_hash": subject_hash.hex(),
            "result_hash": format_hash(sha256_bytes(canonicalize(result))),
            "verified": bool(result.get("verified")),
            "destroyed_count": result.get("destroyed_count"),
            "held_count": len(result.get("held_items") or []),
            "payload_count": result.get("payload_count"),
        },
    )
    await append_access_event(
        conn,
        org_id=org_id,
        project_id=project_id,
        actor=actor,
        action="dsar.executed",
        resource=f"dsar:{dsar_id}",
        request_id=current_request_id(),
    )
    if row["kind"] == "access":
        await append_access_event(
            conn,
            org_id=org_id,
            project_id=project_id,
            actor=actor,
            action="dsar.payloads_revealed",
            resource=f"dsar:{dsar_id}",
            request_id=current_request_id(),
        )
    return await _row_view(conn, key_provider, org_id, {**row, **updated})


async def download_bundle(
    conn: DbConnection,
    key_provider: LocalKeyProvider,
    object_store: ObjectStore,
    principal: Principal,
    dsar_id: uuid.UUID,
) -> tuple[DsarView, bytes]:
    row = await _load_request(conn, principal.org_id, dsar_id)
    if row is None:
        raise NotFound("DSAR request not found")
    if row["kind"] != "access":
        raise ValidationFailed("only access requests have a downloadable bundle")
    if row["status"] != "completed":
        raise Conflict("the access bundle is not ready")
    result = dict(row["result"] or {})
    bundle_ref = result.get("bundle_ref")
    if not isinstance(bundle_ref, str) or not bundle_ref:
        raise NotFound("access bundle not found")
    data = await asyncio.to_thread(object_store.get, bundle_ref)
    project_id = await default_project_id(conn, principal.org_id)
    await append_access_event(
        conn,
        org_id=principal.org_id,
        project_id=project_id,
        actor=_actor(principal),
        action="dsar.bundle_downloaded",
        resource=f"dsar:{dsar_id}",
        request_id=current_request_id(),
    )
    return await _row_view(conn, key_provider, principal.org_id, row), data


__all__ = [
    "TOMBSTONE_TYPES",
    "approve_dsar",
    "create_dsar",
    "download_bundle",
    "execute_dsar",
    "get_dsar",
    "list_dsars",
    "reject_dsar",
]
