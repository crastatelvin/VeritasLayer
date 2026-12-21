"""Ledger read API: events, streams, checkpoints, trust anchors and proofs."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Query, Request

from veritas_verify.canonical import format_hash
from veritas_verify.merkle import (
    consistency_proof,
    inclusion_proof,
    merkle_root,
    verify_consistency_proof,
    verify_inclusion_proof,
)

from ..db import DbRow, tenant_connection
from ..errors import LedgerIntegrityError, NotFound, ValidationFailed
from ..identity.dependencies import ReadDep, scoped_project_id
from ..pagination import decode_cursor, encode_cursor
from ..settings import Settings
from ..timeutil import isoformat_z
from . import queries
from .schemas import (
    CheckpointList,
    CheckpointSummary,
    ConsistencyProof,
    InclusionProof,
    LedgerEventDetail,
    LedgerEventList,
    LedgerEventSummary,
    LedgerStream,
    LedgerStreamList,
    SigningKeyList,
    SigningKeySummary,
)

router = APIRouter(prefix="/v1/ledger", tags=["ledger"])


def _settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def _checkpoint_dict(row: DbRow) -> dict[str, Any]:
    return {
        "org_id": str(row["org_id"]),
        "stream_id": row["stream_id"],
        "from_seq": row["from_seq"],
        "to_seq": row["to_seq"],
        "event_count": row["event_count"],
        "merkle_root": format_hash(row["merkle_root"]),
        "head_event_hash": format_hash(row["head_event_hash"]),
        "prev_checkpoint_hash": format_hash(row["prev_checkpoint_hash"]),
        "checkpoint_hash": format_hash(row["checkpoint_hash"]),
        "signing_key_id": str(row["signing_key_id"]),
        "algorithm": row["algorithm"],
        "signature": row["signature"].hex(),
        "created_at": isoformat_z(row["created_at"]),
    }


def _event_detail_dict(row: DbRow) -> dict[str, Any]:
    data = dict(row)
    for field in ("prev_hash", "event_hash", "plaintext_hash", "ciphertext_hash"):
        if data.get(field) is not None:
            data[field] = format_hash(data[field])
    return data


@router.get("/events", response_model=LedgerEventList)
async def list_events(
    request: Request,
    principal: ReadDep,
    limit: int = Query(default=50, ge=1, le=200),
    cursor: str | None = None,
    stream_id: str | None = None,
    event_type: str | None = None,
    project_id: uuid.UUID | None = None,
) -> LedgerEventList:
    decoded = decode_cursor(cursor, 1)
    after = int(decoded[0]) if decoded is not None else None
    async with tenant_connection(_settings(request), org_id=principal.org_id) as conn:
        rows = await queries.list_events(
            conn,
            principal.org_id,
            limit=limit + 1,
            after_global_seq=after,
            stream_id=stream_id,
            event_type=event_type,
            project_id=scoped_project_id(principal, project_id),
        )
    items = rows[:limit]
    next_cursor = encode_cursor([items[-1]["global_seq"]]) if len(rows) > limit else None
    return LedgerEventList(
        items=[LedgerEventSummary.model_validate(row) for row in items], next_cursor=next_cursor
    )


@router.get("/events/{event_id}", response_model=LedgerEventDetail)
async def get_event(event_id: str, request: Request, principal: ReadDep) -> LedgerEventDetail:
    async with tenant_connection(_settings(request), org_id=principal.org_id) as conn:
        row = await queries.get_event(conn, principal.org_id, event_id)
    if row is None:
        raise NotFound("Event not found")
    if principal.project_id is not None and row["project_id"] != principal.project_id:
        raise NotFound("Event not found")
    return LedgerEventDetail.model_validate(_event_detail_dict(row))


@router.get("/streams", response_model=LedgerStreamList)
async def list_streams(
    request: Request,
    principal: ReadDep,
    limit: int = Query(default=50, ge=1, le=200),
    cursor: str | None = None,
) -> LedgerStreamList:
    decoded = decode_cursor(cursor, 1)
    after = str(decoded[0]) if decoded is not None else None
    async with tenant_connection(_settings(request), org_id=principal.org_id) as conn:
        rows = await queries.list_streams(
            conn, principal.org_id, limit=limit + 1, after_stream_id=after
        )
    items = rows[:limit]
    next_cursor = encode_cursor([items[-1]["stream_id"]]) if len(rows) > limit else None
    return LedgerStreamList(
        items=[LedgerStream.model_validate(row) for row in items], next_cursor=next_cursor
    )


@router.get("/checkpoints", response_model=CheckpointList)
async def list_checkpoints(
    request: Request,
    principal: ReadDep,
    limit: int = Query(default=50, ge=1, le=200),
    cursor: str | None = None,
    stream_id: str | None = None,
) -> CheckpointList:
    decoded = decode_cursor(cursor, 2)
    after = (str(decoded[0]), int(decoded[1])) if decoded is not None else None
    async with tenant_connection(_settings(request), org_id=principal.org_id) as conn:
        rows = await queries.list_checkpoints(
            conn, principal.org_id, limit=limit + 1, after=after, stream_id=stream_id
        )
    items = rows[:limit]
    next_cursor = (
        encode_cursor([items[-1]["stream_id"], items[-1]["to_seq"]]) if len(rows) > limit else None
    )
    return CheckpointList(
        items=[CheckpointSummary.model_validate(_checkpoint_dict(row)) for row in items],
        next_cursor=next_cursor,
    )


@router.get("/keys", response_model=SigningKeyList)
async def list_keys(
    request: Request,
    principal: ReadDep,
    limit: int = Query(default=50, ge=1, le=200),
    cursor: str | None = None,
) -> SigningKeyList:
    decoded = decode_cursor(cursor, 2)
    after = (str(decoded[0]), uuid.UUID(str(decoded[1]))) if decoded is not None else None
    async with tenant_connection(_settings(request), org_id=principal.org_id) as conn:
        rows = await queries.list_signing_keys(conn, principal.org_id, limit=limit + 1, after=after)
    items = rows[:limit]
    next_cursor = (
        encode_cursor([isoformat_z(items[-1]["created_at"]), str(items[-1]["id"])])
        if len(rows) > limit
        else None
    )
    return SigningKeyList(
        items=[
            SigningKeySummary.model_validate({**row, "public_key": row["public_key"].hex()})
            for row in items
        ],
        next_cursor=next_cursor,
    )


@router.get("/proof", response_model=InclusionProof | ConsistencyProof)
async def get_proof(
    request: Request,
    principal: ReadDep,
    event_id: str | None = None,
    stream_id: str | None = None,
    first_to_seq: int | None = Query(default=None, ge=0),
    second_to_seq: int | None = Query(default=None, ge=1),
) -> InclusionProof | ConsistencyProof:
    """Inclusion proof for one event, or a consistency proof between two checkpoints."""
    settings = _settings(request)
    if event_id is not None:
        async with tenant_connection(settings, org_id=principal.org_id) as conn:
            event = await queries.get_event(conn, principal.org_id, event_id)
            if event is None or (
                principal.project_id is not None and event["project_id"] != principal.project_id
            ):
                raise NotFound("Event not found")
            checkpoint = await queries.checkpoint_covering(
                conn, principal.org_id, event["stream_id"], event["seq"]
            )
            if checkpoint is None:
                raise NotFound("No checkpoint covers this event yet")
            rows = await queries.event_range_hashes(
                conn, principal.org_id, event["stream_id"], 0, checkpoint["to_seq"]
            )
        hashes = [row["event_hash"] for row in rows]
        index = event["seq"] - 1
        path = inclusion_proof(hashes, index)
        if not verify_inclusion_proof(
            event["event_hash"], index, len(hashes), path, checkpoint["merkle_root"]
        ):
            raise LedgerIntegrityError("inclusion proof failed its own verification")
        return InclusionProof(
            event_id=event["event_id"],
            event_hash=format_hash(event["event_hash"]),
            index=index,
            tree_size=len(hashes),
            merkle_root=format_hash(checkpoint["merkle_root"]),
            audit_path=[format_hash(node) for node in path],
            checkpoint=_checkpoint_dict(checkpoint),
        )

    if stream_id is not None and first_to_seq is not None and second_to_seq is not None:
        if first_to_seq > second_to_seq:
            raise ValidationFailed("first_to_seq must not exceed second_to_seq")
        async with tenant_connection(settings, org_id=principal.org_id) as conn:
            first = await queries.checkpoint_at(conn, principal.org_id, stream_id, first_to_seq)
            second = await queries.checkpoint_at(conn, principal.org_id, stream_id, second_to_seq)
            if first is None or second is None:
                raise NotFound("Checkpoint not found")
            rows = await queries.event_range_hashes(
                conn, principal.org_id, stream_id, 0, second_to_seq
            )
        hashes = [row["event_hash"] for row in rows]
        if len(hashes) != second_to_seq:
            raise LedgerIntegrityError("checkpoint range does not match ledger events")
        if merkle_root(hashes[:first_to_seq]) != first["merkle_root"] or (
            merkle_root(hashes) != second["merkle_root"]
        ):
            raise LedgerIntegrityError("checkpoint root does not match ledger events")
        path = consistency_proof(hashes, first_to_seq)
        if not verify_consistency_proof(
            first_to_seq,
            second_to_seq,
            first["merkle_root"],
            second["merkle_root"],
            path,
        ):
            raise LedgerIntegrityError("consistency proof failed its own verification")
        return ConsistencyProof(
            stream_id=stream_id,
            first_to_seq=first_to_seq,
            second_to_seq=second_to_seq,
            first_root=format_hash(first["merkle_root"]),
            second_root=format_hash(second["merkle_root"]),
            consistency_path=[format_hash(node) for node in path],
            first_checkpoint=_checkpoint_dict(first),
            second_checkpoint=_checkpoint_dict(second),
        )

    raise ValidationFailed("provide event_id, or stream_id with first_to_seq and second_to_seq")
