"""Ingest write path: redact, encrypt, store, chain and project in one transaction.

Follows DESIGN §5.4. Acknowledgement is returned only after the encrypted payload
exists in object storage and the chained event rows are committed. Any failure
before commit returns an error and acknowledges nothing; orphan objects from a
failed transaction are harmless because an existing object is only reused after
its bytes are verified.
"""

from __future__ import annotations

import asyncio
import contextlib
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal, cast

from psycopg.types.json import Jsonb

from veritas_verify.canonical import canonicalize, format_hash, sha256_bytes
from veritas_verify.events import GENESIS_HASH, compute_event_hash
from veritaslayer.redaction import RedactionConfig, RedactionError, redact_json

from ..billing.service import record_ingest_usage, record_storage_usage
from ..crypto import (
    LocalKeyProvider,
    compress,
    encrypt_payload,
    generate_data_key,
    payload_aad,
    wrap_event_key,
)
from ..data_lifecycle.retention import (
    load_retention_context,
    resolve_retention_days,
    retention_until_for,
)
from ..db import DbConnection, advisory_lock, execute, fetchone
from ..errors import (
    IdempotencyKeyReused,
    LedgerIntegrityError,
    NotFound,
    PayloadTooLarge,
    ProviderUnavailable,
    ValidationFailed,
)
from ..ids import new_id
from ..ledger.keys import get_or_create_tenant_dek
from ..log import get_logger
from ..metrics import INGEST_BATCHES_TOTAL, INGEST_EVENTS_TOTAL
from ..settings import Settings
from ..storage import ObjectHashMismatch, ObjectStore, ObjectStoreError
from ..subjects import subject_ref_hash
from ..webhooks.service import enqueue_event_deliveries
from .schemas import (
    AgentIn,
    DecisionIn,
    IngestRequest,
    IngestResponse,
    Receipt,
    SpanIn,
    TraceIn,
)

log = get_logger("ingest")

_EVENT_SPEC_VERSION = "1.0"
_REDACTION_VERSION = "2"
_MAX_STRING_BYTES = 256 * 1024
_MAX_DEPTH = 32


@dataclass(frozen=True)
class _EventSpec:
    kind: Literal["trace", "span", "decision"]
    event_type: str
    payload: dict[str, Any]
    occurred_at: datetime
    trace_id: str | None
    span_id: str | None
    decision_meta: dict[str, Any] | None
    source: TraceIn | SpanIn | DecisionIn
    decision_id: str | None = None


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _check_limits(value: Any, path: str, depth: int = 0) -> None:
    """Reject payloads deeper than 32 levels or containing strings over 256 KiB."""
    if depth > _MAX_DEPTH:
        raise ValidationFailed(f"payload exceeds maximum depth {_MAX_DEPTH} at {path}")
    if isinstance(value, dict):
        for key, item in value.items():
            _check_limits(item, f"{path}.{key}" if path else str(key), depth + 1)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _check_limits(item, f"{path}[{index}]", depth + 1)
    elif isinstance(value, str) and len(value.encode()) > _MAX_STRING_BYTES:
        raise ValidationFailed(f"string exceeds {_MAX_STRING_BYTES} bytes at {path}")


def _event_specs(request: IngestRequest, received_at: datetime) -> list[_EventSpec]:
    trace_id = request.trace.trace_id if request.trace is not None else None
    agent = request.agent.model_dump(mode="json", exclude_none=True)
    specs: list[_EventSpec] = []
    if request.trace is not None:
        specs.append(
            _EventSpec(
                kind="trace",
                event_type="trace.recorded",
                payload={
                    "trace": request.trace.model_dump(mode="json"),
                    "agent": agent,
                    "environment": request.environment,
                },
                occurred_at=request.trace.started_at,
                trace_id=request.trace.trace_id,
                span_id=None,
                decision_meta=None,
                source=request.trace,
            )
        )
    for span in request.spans:
        specs.append(
            _EventSpec(
                kind="span",
                event_type="span.recorded",
                payload={"span": span.model_dump(mode="json"), "trace_id": trace_id},
                occurred_at=span.started_at,
                trace_id=trace_id,
                span_id=span.span_id,
                decision_meta=None,
                source=span,
            )
        )
    for decision in request.decisions:
        decision_id = decision.decision_id or new_id("dec")
        payload = decision.model_dump(mode="json", exclude={"occurred_at"})
        payload["decision_id"] = decision_id
        specs.append(
            _EventSpec(
                kind="decision",
                event_type="decision.recorded",
                payload={"decision": payload, "trace_id": trace_id},
                occurred_at=decision.occurred_at or received_at,
                trace_id=trace_id,
                span_id=None,
                decision_meta={
                    "id": decision_id,
                    "type": decision.decision_type,
                    "outcome": decision.outcome,
                    "risk": decision.risk,
                },
                source=decision,
                decision_id=decision_id,
            )
        )
    return specs


def _redaction_config(project_settings: dict[str, Any]) -> RedactionConfig:
    preset = project_settings.get("redaction_preset", "strict")
    if preset == "off" and not project_settings.get("allow_unredacted", False):
        preset = "strict"
    allow = project_settings.get("redaction_allow_paths", [])
    allow_paths = frozenset(item for item in allow if isinstance(item, str))
    try:
        return RedactionConfig(preset=preset, allow_paths=allow_paths)
    except RedactionError:
        log.warning(
            "invalid redaction settings; falling back to strict",
            extra={"event": "bad_redaction_config"},
        )
        return RedactionConfig()


async def _resolve_project(
    conn: DbConnection, org_id: uuid.UUID, project_id: uuid.UUID | None
) -> dict[str, Any]:
    if project_id is not None:
        row = await fetchone(
            conn,
            "SELECT id, settings, retention_days FROM projects WHERE id = %s AND org_id = %s",
            (project_id, org_id),
        )
    else:
        row = await fetchone(
            conn,
            "SELECT id, settings, retention_days FROM projects "
            "WHERE org_id = %s ORDER BY created_at, id LIMIT 1",
            (org_id,),
        )
    if row is None:
        raise NotFound("Project not found")
    return row


async def _ensure_environment(
    conn: DbConnection, org_id: uuid.UUID, project_id: uuid.UUID, name: str
) -> uuid.UUID:
    row = await fetchone(
        conn,
        """
        INSERT INTO environments (project_id, org_id, name, is_production)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (project_id, name) DO UPDATE SET name = environments.name
        RETURNING id
        """,
        (project_id, org_id, name, name == "production"),
    )
    assert row is not None
    return cast(uuid.UUID, row["id"])


async def _upsert_agent(
    conn: DbConnection, org_id: uuid.UUID, project_id: uuid.UUID, agent: AgentIn
) -> uuid.UUID:
    risk_class = agent.risk_class or "standard"
    row = await fetchone(
        conn,
        """
        INSERT INTO agents (org_id, project_id, name, version, framework, risk_class, metadata)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (org_id, project_id, name, version) DO UPDATE SET
            framework = COALESCE(EXCLUDED.framework, agents.framework),
            risk_class = CASE WHEN EXCLUDED.risk_class <> 'standard'
                              THEN EXCLUDED.risk_class ELSE agents.risk_class END
        RETURNING id
        """,
        (
            org_id,
            project_id,
            agent.name,
            agent.version,
            agent.framework,
            risk_class,
            Jsonb({"registered_by": "ingest"}),
        ),
    )
    assert row is not None
    return cast(uuid.UUID, row["id"])


def _actor(principal: Any) -> dict[str, str]:
    if principal.kind == "api_key":
        return {"type": "api_key", "id": str(principal.api_key_id)}
    return {"type": "user", "id": str(principal.user_id)}


def _db_iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat()


async def _store_payload_objects(
    object_store: ObjectStore, writes: list[tuple[str, bytes]]
) -> None:
    """Write all payload objects concurrently, then surface the first failure.

    Local writes are dominated by per-file fsync latency, and every object gets
    the same write-once verification and durability guarantees as before. We
    wait for every task so no background write outlives the request's failure
    path, then map the first error to the public error contract.
    """
    batch_put = getattr(object_store, "put_many_or_verify", None)
    if callable(batch_put):
        try:
            await asyncio.to_thread(batch_put, writes)
            return
        except ObjectHashMismatch as exc:
            log.error(
                "object hash mismatch for existing payload object",
                extra={"event": "object_hash_mismatch"},
            )
            raise LedgerIntegrityError(
                "Ledger integrity check failed. Quote request_id when contacting support."
            ) from exc
        except (ObjectStoreError, OSError) as exc:
            raise ProviderUnavailable("object storage is unavailable") from exc
    results = await asyncio.gather(
        *(asyncio.to_thread(object_store.put_or_verify, key, data) for key, data in writes),
        return_exceptions=True,
    )
    for result in results:
        if isinstance(result, BaseException):
            if isinstance(result, ObjectHashMismatch):
                log.error(
                    "object hash mismatch for existing payload object",
                    extra={"event": "object_hash_mismatch"},
                )
                raise LedgerIntegrityError(
                    "Ledger integrity check failed. Quote request_id when contacting support."
                ) from result
            if isinstance(result, (ObjectStoreError, OSError)):
                raise ProviderUnavailable("object storage is unavailable") from result
            raise result


async def _insert_encryption_keys(
    conn: DbConnection,
    org_id: uuid.UUID,
    kek_id: str,
    rows: list[tuple[uuid.UUID, bytes]],
) -> None:
    if not rows:
        return
    await execute(
        conn,
        """
        INSERT INTO encryption_keys (id, org_id, kind, wrapped_key, kek_id)
        SELECT id, %s, 'event', wrapped_key, %s
        FROM unnest(%s::uuid[], %s::bytea[]) AS x(id, wrapped_key)
        """,
        (
            org_id,
            kek_id,
            [key_id for key_id, _wrapped in rows],
            [wrapped for _key_id, wrapped in rows],
        ),
    )


async def _insert_ledger_events(conn: DbConnection, rows: list[dict[str, Any]]) -> int:
    if not rows:
        return 0
    inserted = await fetchone(
        conn,
        """
        WITH inserted AS (
            INSERT INTO ledger_events (
                org_id, project_id, stream_id, seq, event_id, event_type, occurred_at,
                received_at, trace_id, span_id, idempotency_key, prev_hash, event_hash,
                payload_ref, plaintext_hash, ciphertext_hash, key_id, envelope, actor,
                retention_until
            )
            SELECT
                x.org_id, x.project_id, x.stream_id, x.seq, x.event_id, x.event_type,
                x.occurred_at::timestamptz, x.received_at::timestamptz,
                x.trace_id, x.span_id, x.idempotency_key,
                decode(x.prev_hash, 'hex'), decode(x.event_hash, 'hex'),
                x.payload_ref, decode(x.plaintext_hash, 'hex'),
                decode(x.ciphertext_hash, 'hex'), x.key_id, x.envelope, x.actor,
                x.retention_until::timestamptz
            FROM jsonb_to_recordset(%s::jsonb) AS x(
                org_id uuid, project_id uuid, stream_id text, seq bigint, event_id text,
                event_type text, occurred_at text, received_at text, trace_id text,
                span_id text, idempotency_key text, prev_hash text, event_hash text,
                payload_ref text, plaintext_hash text, ciphertext_hash text, key_id uuid,
                envelope jsonb, actor jsonb, retention_until text
            )
            RETURNING global_seq
        )
        SELECT COALESCE(max(global_seq), 0) AS max_global_seq FROM inserted
        """,
        (Jsonb(rows),),
    )
    assert inserted is not None
    return int(inserted["max_global_seq"])


async def ingest_batch(
    conn: DbConnection,
    settings: Settings,
    principal: Any,
    request: IngestRequest,
    *,
    idempotency_key: str,
    request_hash: bytes,
    object_store: ObjectStore,
    key_provider: LocalKeyProvider,
) -> tuple[IngestResponse, bool, str | None]:
    """Persist one ingest batch atomically.

    Returns ``(response, replayed, usage_warning)``.
    """
    org_id: uuid.UUID = principal.org_id

    await advisory_lock(conn, f"idem:{org_id}:{idempotency_key}")
    existing = await fetchone(
        conn,
        """
        SELECT request_hash, response FROM ledger_idempotency
        WHERE org_id = %s AND idempotency_key = %s
        """,
        (org_id, idempotency_key),
    )
    if existing is not None:
        if bytes(existing["request_hash"]) != request_hash:
            raise IdempotencyKeyReused(
                "this Idempotency-Key was already used with a different request body"
            )
        INGEST_BATCHES_TOTAL.labels(result="replayed").inc()
        return IngestResponse.model_validate(existing["response"]), True, None

    item_count = len(request.spans) + len(request.decisions) + (1 if request.trace else 0)
    if item_count > settings.max_batch_items:
        raise ValidationFailed(
            f"batch has {item_count} items; the limit is {settings.max_batch_items}"
        )

    project = await _resolve_project(conn, org_id, principal.project_id)
    project_id: uuid.UUID = project["id"]
    environment_id = await _ensure_environment(conn, org_id, project_id, request.environment)
    agent_id = await _upsert_agent(conn, org_id, project_id, request.agent)
    tenant_dek = await get_or_create_tenant_dek(conn, org_id, key_provider)
    redaction = _redaction_config(project["settings"] or {})
    retention_context = await load_retention_context(
        conn,
        org_id,
        project_id,
        int(project["retention_days"]),
        settings.default_retention_days,
    )
    retention_days, _floor_applies = resolve_retention_days(
        retention_context,
        agent_id=agent_id,
        agent_risk_class=request.agent.risk_class or "standard",
        data_class="default",
    )

    stream_id = f"agent:{request.agent.name}:{request.environment}"
    await advisory_lock(conn, f"{org_id}:{stream_id}")
    head = await fetchone(
        conn,
        """
        SELECT seq, event_hash FROM ledger_events
        WHERE org_id = %s AND stream_id = %s
        ORDER BY seq DESC LIMIT 1
        """,
        (org_id, stream_id),
    )
    head_seq: int = head["seq"] if head is not None else 0
    head_hash: bytes | None = head["event_hash"] if head is not None else None

    received_at = datetime.now(UTC)
    received_iso = _iso(received_at)
    retention_until = retention_until_for(received_at, retention_days)
    specs = _event_specs(request, received_at)
    usage_warning = await record_ingest_usage(conn, org_id, len(specs))
    receipts: list[Receipt] = []
    ciphertext_bytes = 0
    object_writes: list[tuple[str, bytes]] = []
    encryption_rows: list[tuple[uuid.UUID, bytes]] = []
    ledger_rows: list[dict[str, Any]] = []
    decision_rows: list[dict[str, Any]] = []
    evidence_rows: list[dict[str, Any]] = []

    for spec in specs:
        _check_limits(spec.payload, spec.event_type)
        try:
            redacted = redact_json(spec.payload, redaction)
        except RedactionError as exc:
            raise ValidationFailed(f"payload could not be safely redacted: {exc}") from exc
        plaintext = canonicalize(redacted.value)
        if len(plaintext) > settings.max_event_bytes:
            raise PayloadTooLarge(
                f"{spec.event_type} payload is {len(plaintext)} bytes; "
                f"the limit is {settings.max_event_bytes}"
            )
        plaintext_hash = sha256_bytes(plaintext)

        seq = head_seq + 1
        prev_hash = head_hash if head_hash is not None else GENESIS_HASH
        event_id = new_id("evt")
        event_key = generate_data_key()
        wrapped_event_key = wrap_event_key(tenant_dek, event_key)
        key_id = uuid.uuid4()
        aad = payload_aad(event_id, str(org_id), stream_id, seq)
        ciphertext = encrypt_payload(compress(plaintext), event_key, aad)
        ciphertext_hash = sha256_bytes(ciphertext)
        ciphertext_bytes += len(ciphertext)
        object_key = f"orgs/{org_id}/payloads/{event_id}.json.zst.enc"
        object_writes.append((object_key, ciphertext))
        encryption_rows.append((key_id, wrapped_event_key))

        envelope: dict[str, Any] = {
            "spec_version": _EVENT_SPEC_VERSION,
            "event_id": event_id,
            "org_id": str(org_id),
            "project_id": str(project_id),
            "environment": request.environment,
            "stream_id": stream_id,
            "seq": seq,
            "event_type": spec.event_type,
            "occurred_at": _iso(spec.occurred_at),
            "received_at": received_iso,
            "actor": _actor(principal),
            "agent": request.agent.model_dump(mode="json", exclude_none=True),
            "payload_meta": {
                "content_type": "application/json",
                "encoding": "zstd",
                "encryption": "AES-256-GCM",
                "key_id": str(key_id),
                "plaintext_hash": format_hash(plaintext_hash),
                "ciphertext_hash": format_hash(ciphertext_hash),
                "plaintext_bytes": len(plaintext),
                "redaction_version": _REDACTION_VERSION,
            },
            "prev_hash": format_hash(prev_hash),
        }
        if spec.trace_id is not None:
            envelope["trace_id"] = spec.trace_id
        if spec.span_id is not None:
            envelope["span_id"] = spec.span_id
        if spec.decision_meta is not None:
            envelope["decision"] = spec.decision_meta

        event_hash = compute_event_hash(envelope, prev_hash)
        envelope["event_hash"] = format_hash(event_hash)

        ledger_rows.append(
            {
                "org_id": str(org_id),
                "project_id": str(project_id),
                "stream_id": stream_id,
                "seq": seq,
                "event_id": event_id,
                "event_type": spec.event_type,
                "occurred_at": _db_iso(spec.occurred_at),
                "received_at": _db_iso(received_at),
                "trace_id": spec.trace_id,
                "span_id": spec.span_id,
                "idempotency_key": idempotency_key,
                "prev_hash": prev_hash.hex(),
                "event_hash": event_hash.hex(),
                "payload_ref": object_key,
                "plaintext_hash": plaintext_hash.hex(),
                "ciphertext_hash": ciphertext_hash.hex(),
                "key_id": str(key_id),
                "envelope": envelope,
                "actor": _actor(principal),
                "retention_until": _db_iso(retention_until),
            }
        )
        head_seq, head_hash = seq, event_hash
        receipts.append(
            Receipt(
                event_id=event_id,
                event_type=spec.event_type,
                stream_id=stream_id,
                seq=seq,
                event_hash=format_hash(event_hash),
                occurred_at=_iso(spec.occurred_at),
            )
        )
        if spec.kind == "decision" and isinstance(spec.source, DecisionIn):
            decision = spec.source
            decision_id = spec.decision_id or event_id
            subject_hash = (
                subject_ref_hash(settings, decision.subject_ref) if decision.subject_ref else None
            )
            redacted_decision = redacted.value["decision"]
            if redaction.allow_paths:
                proj_summary = (
                    redact_json(decision.summary, redaction).value
                    if decision.summary is not None
                    else None
                )
                proj_attributes = redact_json(decision.attributes, redaction).value
            else:
                proj_summary = (
                    redacted_decision.get("summary") if decision.summary is not None else None
                )
                proj_attributes = redacted_decision["attributes"]
            decision_rows.append(
                {
                    "decision_id": decision_id,
                    "trace_id": spec.trace_id,
                    "decision_type": decision.decision_type,
                    "subject_ref_hash": subject_hash.hex() if subject_hash is not None else None,
                    "outcome": decision.outcome,
                    "risk": decision.risk,
                    "summary": proj_summary,
                    "attributes": proj_attributes,
                    "ledger_event_id": event_id,
                    "occurred_at": _db_iso(spec.occurred_at),
                }
            )
            for evidence in decision.evidence:
                content_hash = None
                if evidence.content is not None:
                    try:
                        content_hash = sha256_bytes(canonicalize(evidence.content))
                    except Exception:
                        content_hash = None
                evidence_rows.append(
                    {
                        "decision_id": decision_id,
                        "kind": evidence.kind,
                        "label": redact_json(evidence.label, redaction).value,
                        "content_ref": evidence.source_uri,
                        "content_hash": content_hash.hex() if content_hash is not None else None,
                        "source_event_id": event_id,
                    }
                )

    # Payload writes are filesystem/network bound in a worker thread while the
    # ledger/projection inserts are database bound on this connection; overlap
    # them and still require both to succeed before the transaction commits.
    write_task = asyncio.create_task(_store_payload_objects(object_store, object_writes))
    try:
        await _insert_encryption_keys(conn, org_id, key_provider.kek_id, encryption_rows)
        max_global_seq = await _insert_ledger_events(conn, ledger_rows)

        await _project(
            conn,
            org_id,
            project_id,
            environment_id,
            agent_id,
            request,
            redaction,
            decision_rows,
            evidence_rows,
        )
        await record_storage_usage(conn, org_id, ciphertext_bytes)
        await enqueue_event_deliveries(
            conn,
            org_id,
            project_id,
            [
                {
                    "event_id": receipt.event_id,
                    "event_type": receipt.event_type,
                    "stream_id": receipt.stream_id,
                    "seq": receipt.seq,
                    "occurred_at": receipt.occurred_at,
                    "payload": {
                        "event_id": receipt.event_id,
                        "event_type": receipt.event_type,
                        "stream_id": receipt.stream_id,
                        "seq": receipt.seq,
                        "occurred_at": receipt.occurred_at,
                        "decision": spec.decision_meta,
                    },
                }
                for spec, receipt in zip(specs, receipts, strict=True)
            ],
        )
        response = IngestResponse(receipts=receipts)
        await execute(
            conn,
            """
            INSERT INTO ledger_idempotency (org_id, idempotency_key, request_hash, response)
            VALUES (%s, %s, %s, %s)
            """,
            (org_id, idempotency_key, request_hash, Jsonb(response.model_dump(mode="json"))),
        )
        # NOTIFY is transactional: listeners are woken only when this batch commits.
        await fetchone(
            conn, "SELECT pg_notify('vl_events', %s)", (f"{project_id}:{max_global_seq}",)
        )
        await write_task
    except BaseException:
        # Never leave a background object write running past the request, and
        # let the transaction roll back cleanly on either failure path.
        with contextlib.suppress(BaseException):
            await write_task
        raise
    for receipt in receipts:
        INGEST_EVENTS_TOTAL.labels(event_type=receipt.event_type).inc()
    INGEST_BATCHES_TOTAL.labels(result="committed").inc()
    return response, False, usage_warning


async def _project(
    conn: DbConnection,
    org_id: uuid.UUID,
    project_id: uuid.UUID,
    environment_id: uuid.UUID,
    agent_id: uuid.UUID,
    request: IngestRequest,
    redaction: RedactionConfig,
    decision_rows: list[dict[str, Any]],
    evidence_rows: list[dict[str, Any]],
) -> None:
    def redacted(value: Any) -> Any:
        return redact_json(value, redaction).value

    if request.trace is not None:
        trace = request.trace
        await execute(
            conn,
            """
            INSERT INTO traces (
                org_id, project_id, agent_id, trace_id, name, status,
                started_at, ended_at, attributes
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (org_id, trace_id) DO UPDATE SET
                name = COALESCE(EXCLUDED.name, traces.name),
                status = EXCLUDED.status,
                ended_at = COALESCE(EXCLUDED.ended_at, traces.ended_at),
                attributes = traces.attributes || EXCLUDED.attributes
            """,
            (
                org_id,
                project_id,
                agent_id,
                trace.trace_id,
                redacted(trace.name) if trace.name is not None else None,
                trace.status,
                trace.started_at,
                trace.ended_at,
                Jsonb(redacted(trace.attributes)),
            ),
        )
    for span in request.spans:
        await execute(
            conn,
            """
            INSERT INTO spans (
                org_id, project_id, trace_id, span_id, parent_span_id, kind, name,
                started_at, ended_at, status, attributes
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (org_id, trace_id, span_id) DO UPDATE SET
                name = COALESCE(EXCLUDED.name, spans.name),
                status = EXCLUDED.status,
                ended_at = COALESCE(EXCLUDED.ended_at, spans.ended_at),
                attributes = spans.attributes || EXCLUDED.attributes
            """,
            (
                org_id,
                project_id,
                request.trace.trace_id if request.trace is not None else "",
                span.span_id,
                span.parent_span_id,
                span.kind,
                redacted(span.name) if span.name is not None else None,
                span.started_at,
                span.ended_at,
                span.status,
                Jsonb(redacted(span.attributes)),
            ),
        )

    if decision_rows:
        await execute(
            conn,
            """
            INSERT INTO decisions (
                org_id, project_id, environment_id, agent_id, decision_id, trace_id,
                decision_type, subject_ref_hash, outcome, risk, status, summary,
                attributes, ledger_event_id, occurred_at
            )
            SELECT
                %s, %s, %s, %s, x.decision_id, x.trace_id, x.decision_type,
                CASE WHEN x.subject_ref_hash IS NULL THEN NULL
                     ELSE decode(x.subject_ref_hash, 'hex') END,
                x.outcome, x.risk, 'recorded', x.summary, x.attributes,
                x.ledger_event_id, x.occurred_at::timestamptz
            FROM jsonb_to_recordset(%s::jsonb) AS x(
                decision_id text, trace_id text, decision_type text,
                subject_ref_hash text, outcome text, risk text, summary text,
                attributes jsonb, ledger_event_id text, occurred_at text
            )
            ON CONFLICT (org_id, decision_id) DO NOTHING
            """,
            (
                org_id,
                project_id,
                environment_id,
                agent_id,
                Jsonb(decision_rows),
            ),
        )
    if evidence_rows:
        await execute(
            conn,
            """
            INSERT INTO decision_evidence (
                org_id, decision_id, kind, label, content_ref, content_hash, source_event_id
            )
            SELECT
                %s, x.decision_id, x.kind, x.label, x.content_ref,
                CASE WHEN x.content_hash IS NULL THEN NULL
                     ELSE decode(x.content_hash, 'hex') END,
                x.source_event_id
            FROM jsonb_to_recordset(%s::jsonb) AS x(
                decision_id text, kind text, label text, content_ref text,
                content_hash text, source_event_id text
            )
            """,
            (org_id, Jsonb(evidence_rows)),
        )
