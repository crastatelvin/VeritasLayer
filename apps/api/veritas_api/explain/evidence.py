"""Deterministic evidence pack builder (DESIGN §9.3 step 1).

The pack is a stable, ordered collection of evidence items drawn from ledger
projections: the decision, agent/project metadata, the trace, its spans in order,
indexed evidence items and the ledger events of the trace. Every item gets
``ev_<first 12 hex of SHA-256(JCS(item))>`` and the pack hash is
``SHA-256(JCS(pack))`` - rebuilding the same decision always yields the same IDs
and hash.

Only redacted projection content is included. Items whose content contains a
redaction marker are flagged ``redacted: true`` so the gap is visible.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from dataclasses import dataclass
from typing import Any

from veritas_verify.canonical import canonicalize, sha256_bytes

from ..crypto import (
    KeyUnwrapError,
    LocalKeyProvider,
    PayloadSealError,
    decompress,
    decrypt_payload,
    payload_aad,
    unwrap_event_key,
)
from ..db import DbConnection, fetchall, fetchone
from ..ledger.keys import get_or_create_tenant_dek
from ..storage import ObjectNotFound, ObjectStore


@dataclass(frozen=True)
class EvidenceItem:
    id: str
    type: str
    label: str
    content: Any
    redacted: bool
    source_event_id: str | None = None
    source_seq: int | None = None
    source_event_hash: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "type": self.type,
            "label": self.label,
            "content": self.content,
            "redacted": self.redacted,
            "source_event_id": self.source_event_id,
            "source_seq": self.source_seq,
            "source_event_hash": self.source_event_hash,
        }


@dataclass(frozen=True)
class EvidencePack:
    decision_id: str
    items: tuple[EvidenceItem, ...]
    pack_hash: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "decision_id": self.decision_id,
            "items": [item.to_dict() for item in self.items],
        }

    def item_ids(self) -> set[str]:
        return {item.id for item in self.items}

    def get(self, item_id: str) -> EvidenceItem | None:
        return next((item for item in self.items if item.id == item_id), None)


_REDACTION_MARKERS = ("[REDACTED:", "[redacted:")


def _has_redaction(value: Any) -> bool:
    try:
        text = canonicalize(value).decode()
    except TypeError, ValueError:
        text = str(value)
    return any(marker in text for marker in _REDACTION_MARKERS)


def make_evidence_item(
    item_type: str,
    label: str,
    content: Any,
    *,
    source_event_id: str | None = None,
    source_seq: int | None = None,
    source_event_hash: str | None = None,
) -> EvidenceItem:
    body = {
        "type": item_type,
        "label": label,
        "content": content,
        "source_event_id": source_event_id,
        "source_seq": source_seq,
    }
    digest = sha256_bytes(canonicalize(body)).hex()
    return EvidenceItem(
        id=f"ev_{digest[:12]}",
        type=item_type,
        label=label,
        content=content,
        redacted=_has_redaction(content),
        source_event_id=source_event_id,
        source_seq=source_seq,
        source_event_hash=source_event_hash,
    )


async def _load_payload(
    conn: DbConnection,
    org_id: uuid.UUID,
    event: dict[str, Any],
    key_provider: LocalKeyProvider,
    object_store: ObjectStore,
) -> dict[str, Any] | None:
    """Decrypt the stored (already redacted) payload, or None with a recorded gap."""
    if event["payload_ref"] is None or event["key_id"] is None:
        return None
    key_row = await fetchone(
        conn, "SELECT wrapped_key FROM encryption_keys WHERE id = %s", (event["key_id"],)
    )
    if key_row is None or key_row["wrapped_key"] is None:
        return None
    try:
        tenant_dek = await get_or_create_tenant_dek(conn, org_id, key_provider)
        event_key = unwrap_event_key(tenant_dek, key_row["wrapped_key"])
        sealed = await asyncio.to_thread(object_store.get, event["payload_ref"])
        plaintext = decompress(
            decrypt_payload(
                sealed,
                event_key,
                payload_aad(event["event_id"], str(org_id), event["stream_id"], event["seq"]),
            )
        )
        value = json.loads(plaintext)
    except ObjectNotFound, KeyUnwrapError, PayloadSealError, OSError, ValueError:
        return None
    return value if isinstance(value, dict) else None


async def build_evidence_pack(
    conn: DbConnection,
    org_id: uuid.UUID,
    decision_id: str,
    *,
    key_provider: LocalKeyProvider,
    object_store: ObjectStore,
) -> EvidencePack:
    """Collect and hash the evidence for one decision. Raises NotFound if unknown."""
    from ..errors import NotFound

    decision = await fetchone(
        conn,
        """
        SELECT decision_id, decision_type, outcome, risk, status, summary, attributes,
               trace_id, agent_id, project_id, ledger_event_id, occurred_at
        FROM decisions WHERE org_id = %s AND decision_id = %s
        """,
        (org_id, decision_id),
    )
    if decision is None:
        raise NotFound("Decision not found")

    items: list[EvidenceItem] = []

    ledger_event = None
    if decision["ledger_event_id"] is not None:
        ledger_event = await fetchone(
            conn,
            """
            SELECT event_id, event_type, seq, event_hash, occurred_at, stream_id,
                   payload_ref, key_id
            FROM ledger_events WHERE org_id = %s AND event_id = %s
            """,
            (org_id, decision["ledger_event_id"]),
        )
    source_event_id = ledger_event["event_id"] if ledger_event else None
    source_seq = ledger_event["seq"] if ledger_event else None
    source_hash = f"sha256:{ledger_event['event_hash'].hex()}" if ledger_event is not None else None

    items.append(
        make_evidence_item(
            "decision",
            f"{decision['decision_type']} decision",
            {
                "decision_id": decision["decision_id"],
                "decision_type": decision["decision_type"],
                "outcome": decision["outcome"],
                "risk": decision["risk"],
                "status": decision["status"],
                "summary": decision["summary"],
                "attributes": decision["attributes"],
                "occurred_at": decision["occurred_at"].isoformat(),
            },
            source_event_id=source_event_id,
            source_seq=source_seq,
            source_event_hash=source_hash,
        )
    )

    if ledger_event is not None:
        content = await _load_payload(conn, org_id, ledger_event, key_provider, object_store)
        if content is not None:
            items.append(
                make_evidence_item(
                    "decision_content",
                    "redacted decision payload",
                    content,
                    source_event_id=source_event_id,
                    source_seq=source_seq,
                    source_event_hash=source_hash,
                )
            )
        else:
            items.append(
                make_evidence_item(
                    "payload_gap",
                    "payload unavailable",
                    {
                        "event_id": ledger_event["event_id"],
                        "reason": "payload object missing or key destroyed",
                    },
                    source_event_id=source_event_id,
                    source_seq=source_seq,
                )
            )

    if decision["agent_id"] is not None:
        agent = await fetchone(
            conn,
            "SELECT name, version, framework, risk_class FROM agents WHERE id = %s",
            (decision["agent_id"],),
        )
        if agent is not None:
            items.append(make_evidence_item("agent", f"agent {agent['name']}", dict(agent)))
    project = await fetchone(
        conn, "SELECT name, slug FROM projects WHERE id = %s", (decision["project_id"],)
    )
    if project is not None:
        items.append(make_evidence_item("project", f"project {project['name']}", dict(project)))

    if decision["trace_id"]:
        trace = await fetchone(
            conn,
            """
            SELECT trace_id, name, status, started_at, ended_at, attributes
            FROM traces WHERE org_id = %s AND trace_id = %s
            """,
            (org_id, decision["trace_id"]),
        )
        if trace is not None:
            items.append(
                make_evidence_item(
                    "trace",
                    f"trace {trace['name'] or trace['trace_id']}",
                    {
                        **dict(trace),
                        "started_at": trace["started_at"].isoformat(),
                        "ended_at": trace["ended_at"].isoformat() if trace["ended_at"] else None,
                    },
                )
            )
        spans = await fetchall(
            conn,
            """
            SELECT span_id, parent_span_id, kind, name, status, started_at, ended_at, attributes
            FROM spans WHERE org_id = %s AND trace_id = %s
            ORDER BY started_at, span_id
            """,
            (org_id, decision["trace_id"]),
        )
        for span in spans:
            items.append(
                make_evidence_item(
                    "span",
                    f"{span['kind']} span {span['name'] or span['span_id']}",
                    {
                        **dict(span),
                        "started_at": span["started_at"].isoformat(),
                        "ended_at": span["ended_at"].isoformat() if span["ended_at"] else None,
                    },
                )
            )

        trace_events = await fetchall(
            conn,
            """
            SELECT event_id, event_type, seq, event_hash, occurred_at
            FROM ledger_events WHERE org_id = %s AND trace_id = %s
            ORDER BY global_seq
            """,
            (org_id, decision["trace_id"]),
        )
        for event in trace_events:
            items.append(
                make_evidence_item(
                    "ledger_event",
                    event["event_type"],
                    {
                        "event_id": event["event_id"],
                        "event_type": event["event_type"],
                        "seq": event["seq"],
                        "event_hash": f"sha256:{event['event_hash'].hex()}",
                        "occurred_at": event["occurred_at"].isoformat(),
                    },
                    source_event_id=event["event_id"],
                    source_seq=event["seq"],
                    source_event_hash=f"sha256:{event['event_hash'].hex()}",
                )
            )

    evidence_rows = await fetchall(
        conn,
        """
        SELECT kind, label, content_ref, content_hash, source_event_id
        FROM decision_evidence WHERE org_id = %s AND decision_id = %s
        ORDER BY label, kind
        """,
        (org_id, decision_id),
    )
    for evidence in evidence_rows:
        items.append(
            make_evidence_item(
                "evidence",
                evidence["label"],
                {
                    "kind": evidence["kind"],
                    "content_ref": evidence["content_ref"],
                    "content_hash": (
                        evidence["content_hash"].hex() if evidence["content_hash"] else None
                    ),
                },
                source_event_id=evidence["source_event_id"],
            )
        )

    # Stable order and de-duplication by ID.
    ordered = sorted(items, key=lambda item: (item.type, item.label, item.id))
    unique: list[EvidenceItem] = []
    seen: set[str] = set()
    for item in ordered:
        if item.id not in seen:
            seen.add(item.id)
            unique.append(item)

    pack_body = {"decision_id": decision_id, "items": [item.to_dict() for item in unique]}
    pack_hash = sha256_bytes(canonicalize(pack_body)).hex()
    return EvidencePack(decision_id=decision_id, items=tuple(unique), pack_hash=pack_hash)
