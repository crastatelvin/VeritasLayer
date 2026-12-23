"""Verifiable export bundles (DESIGN §5.7, §9.2).

Builds an evidence bundle (full stream prefixes to a signed checkpoint) or a proof
bundle (selected events with RFC 9162 inclusion proofs), verifies the bundle with
the offline verifier before marking it ready, and stores it write-once in object
storage. Every download appends an ``access.logged`` event to the access stream.
"""

from __future__ import annotations

import asyncio
import html
import io
import tempfile
import uuid
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from psycopg.types.json import Jsonb

from veritas_verify import __version__ as verifier_version
from veritas_verify.bundle import BundleManifest, BundleStream, KeyEntry
from veritas_verify.canonical import canonicalize, format_hash, parse_hash, sha256_bytes
from veritas_verify.checkpoints import PublicKey
from veritas_verify.merkle import MerkleTree
from veritas_verify.verify import TOMBSTONE_EVENTS, VerifyOptions, verify_bundle

from ..crypto import (
    LocalKeyProvider,
    decompress,
    decrypt_payload,
    payload_aad,
    unwrap_event_key,
)
from ..db import DbConnection, DbRow, execute, fetchall, fetchone, tenant_connection
from ..errors import Conflict, Gone, NotFound, ValidationFailed
from ..identity.dependencies import Principal, scoped_project_id
from ..jobs.queue import enqueue
from ..ledger.access import append_access_event, append_inline_event, default_project_id
from ..ledger.checkpoints import checkpoint_stream
from ..ledger.keys import get_or_create_tenant_dek
from ..log import current_request_id, get_logger
from ..metrics import VERIFICATION_FAILURES_TOTAL
from ..settings import Settings
from ..storage import ObjectStore
from ..timeutil import isoformat_z, utcnow
from .schemas import ExportCreateRequest

log = get_logger("exports")

EXPORT_BUILD = "export.build"
_MAX_EVENT_ROWS = 100_000
_CHECKPOINT_FIELDS = (
    "org_id",
    "stream_id",
    "from_seq",
    "to_seq",
    "event_count",
    "merkle_root",
    "head_event_hash",
    "prev_checkpoint_hash",
    "checkpoint_hash",
    "signing_key_id",
    "algorithm",
    "signature",
    "created_at",
)

_EVENT_COLUMNS = """
    event_id, stream_id, seq, event_type, occurred_at, received_at, prev_hash,
    event_hash, envelope, payload_ref, plaintext_hash, ciphertext_hash, key_id
"""


class ExportBuildError(RuntimeError):
    """The bundle could not be built or failed its own verification."""


# --- Scope -------------------------------------------------------------------


def _scope_filters(
    params: dict[str, Any], project_id: uuid.UUID | None
) -> tuple[str, tuple[Any, ...]]:
    stream_ids = params.get("stream_ids") or None
    decision_ids = params.get("decision_ids") or None
    from_time = params.get("from_time")
    to_time = params.get("to_time")
    return (
        """
          AND (%s::uuid IS NULL OR e.project_id = %s)
          AND (%s::text[] IS NULL OR e.stream_id = ANY(%s))
          AND (%s::timestamptz IS NULL OR e.occurred_at >= %s)
          AND (%s::timestamptz IS NULL OR e.occurred_at <= %s)
          AND (
              %s::text[] IS NULL
              OR EXISTS (
                  SELECT 1 FROM decisions d
                  WHERE d.org_id = e.org_id AND d.ledger_event_id = e.event_id
                    AND d.decision_id = ANY(%s)
              )
          )
        """,
        (
            project_id,
            project_id,
            stream_ids,
            stream_ids,
            from_time,
            from_time,
            to_time,
            to_time,
            decision_ids,
            decision_ids,
        ),
    )


async def count_scope_events(
    conn: DbConnection, org_id: uuid.UUID, params: dict[str, Any], project_id: uuid.UUID | None
) -> int:
    filters, args = _scope_filters(params, project_id)
    row = await fetchone(
        conn,
        f"SELECT count(*) AS count FROM ledger_events e WHERE e.org_id = %s {filters}",  # noqa: S608 - filters are static SQL
        (org_id, *args),
    )
    assert row is not None
    return int(row["count"])


async def _selected_stream_ranges(
    conn: DbConnection, org_id: uuid.UUID, params: dict[str, Any], project_id: uuid.UUID | None
) -> dict[str, tuple[int, int]]:
    filters, args = _scope_filters(params, project_id)
    rows = await fetchall(
        conn,
        f"""
        SELECT e.stream_id, min(e.seq) AS min_seq, max(e.seq) AS max_seq
        FROM ledger_events e
        WHERE e.org_id = %s {filters}
        GROUP BY e.stream_id
        ORDER BY e.stream_id
        """,  # noqa: S608 - filters are static SQL
        (org_id, *args),
    )
    return {row["stream_id"]: (int(row["min_seq"]), int(row["max_seq"])) for row in rows}


# --- Checkpoints and keys ----------------------------------------------------


async def _latest_checkpoint(conn: DbConnection, org_id: uuid.UUID, stream_id: str) -> DbRow | None:
    return await fetchone(
        conn,
        """
        SELECT * FROM ledger_checkpoints
        WHERE org_id = %s AND stream_id = %s
        ORDER BY to_seq DESC LIMIT 1
        """,
        (org_id, stream_id),
    )


async def _ensure_checkpoint(
    conn: DbConnection,
    settings: Settings,
    org_id: uuid.UUID,
    stream_id: str,
    required_seq: int,
    object_store: ObjectStore,
) -> DbRow:
    latest = await _latest_checkpoint(conn, org_id, stream_id)
    if latest is None or latest["to_seq"] < required_seq:
        await checkpoint_stream(settings, org_id, stream_id, object_store=object_store)
        latest = await _latest_checkpoint(conn, org_id, stream_id)
    if latest is None or latest["to_seq"] < required_seq:
        raise ExportBuildError(f"no checkpoint covers seq {required_seq} of {stream_id}")
    return latest


async def _checkpoint_chain(
    conn: DbConnection, org_id: uuid.UUID, stream_id: str, to_seq: int
) -> list[DbRow]:
    rows = await fetchall(
        conn,
        """
        SELECT * FROM ledger_checkpoints
        WHERE org_id = %s AND stream_id = %s AND to_seq <= %s
        ORDER BY to_seq
        """,
        (org_id, stream_id, to_seq),
    )
    expected_from = 0
    for row in rows:
        if row["from_seq"] != expected_from:
            raise ExportBuildError(f"checkpoint chain for {stream_id} is not contiguous")
        expected_from = row["to_seq"]
    return rows


def _checkpoint_entry(row: DbRow) -> dict[str, Any]:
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


async def _load_keys(conn: DbConnection) -> dict[str, PublicKey]:
    rows = await fetchall(
        conn,
        """
        SELECT id, algorithm, public_key, fingerprint, status, valid_from, valid_until
        FROM signing_keys ORDER BY created_at, id
        """,
    )
    return {
        str(row["id"]): PublicKey.from_bytes(
            str(row["id"]),
            row["algorithm"],
            row["public_key"],
            status=row["status"],
            valid_from=isoformat_z(row["valid_from"]) if row["valid_from"] else None,
            valid_until=isoformat_z(row["valid_until"]) if row["valid_until"] else None,
        )
        for row in rows
    }


def _key_entry(key: PublicKey) -> dict[str, Any]:
    return KeyEntry(
        id=key.id,
        algorithm=key.algorithm,  # type: ignore[arg-type]
        public_key=key.public_key.hex(),
        fingerprint=key.fingerprint,
        status="active" if key.status == "active" else "retired",
        valid_from=key.valid_from,
        valid_until=key.valid_until,
    ).model_dump()


# --- Bundle assembly ----------------------------------------------------------


async def _fetch_range(
    conn: DbConnection, org_id: uuid.UUID, stream_id: str, from_seq: int, to_seq: int
) -> list[DbRow]:
    return await fetchall(
        conn,
        f"""
        SELECT {_EVENT_COLUMNS} FROM ledger_events
        WHERE org_id = %s AND stream_id = %s AND seq BETWEEN %s AND %s
        ORDER BY seq
        """,  # noqa: S608 - static column list
        (org_id, stream_id, from_seq, to_seq),
    )


async def _all_stream_hashes(
    conn: DbConnection, org_id: uuid.UUID, stream_id: str, to_seq: int
) -> list[bytes]:
    rows = await fetchall(
        conn,
        """
        SELECT event_hash FROM ledger_events
        WHERE org_id = %s AND stream_id = %s AND seq <= %s
        ORDER BY seq
        """,
        (org_id, stream_id, to_seq),
    )
    hashes = [row["event_hash"] for row in rows]
    if len(hashes) != to_seq:
        raise ExportBuildError(f"stream {stream_id} is missing events below seq {to_seq}")
    return hashes


async def _export_plaintext_payloads(
    conn: DbConnection,
    org_id: uuid.UUID,
    events: list[DbRow],
    key_provider: LocalKeyProvider,
    object_store: ObjectStore,
) -> dict[str, bytes]:
    payload_events = [event for event in events if event["payload_ref"] and event["key_id"]]
    if not payload_events:
        return {}
    tenant_dek = await get_or_create_tenant_dek(conn, org_id, key_provider)
    payload_files: dict[str, bytes] = {}
    for event in payload_events:
        key_row = await fetchone(
            conn,
            "SELECT wrapped_key, status FROM encryption_keys WHERE id = %s",
            (event["key_id"],),
        )
        if key_row is None or key_row["wrapped_key"] is None:
            continue  # crypto-shredded: the tombstone covers it
        event_key = unwrap_event_key(tenant_dek, key_row["wrapped_key"])
        sealed = await asyncio.to_thread(object_store.get, event["payload_ref"])
        plaintext = decompress(
            decrypt_payload(
                sealed,
                event_key,
                payload_aad(event["event_id"], str(org_id), event["stream_id"], event["seq"]),
            )
        )
        payload_files[f"payloads/{event['event_id']}.plaintext.json"] = plaintext
    return payload_files


async def _build_bundle(
    conn: DbConnection,
    settings: Settings,
    export: DbRow,
    bundle_dir: Path,
    object_store: ObjectStore,
    key_provider: LocalKeyProvider,
) -> bytes:
    org_id: uuid.UUID = export["org_id"]
    params: dict[str, Any] = export["params"]
    project_id = export["project_id"]
    kind = export["kind"]
    mode = "proof" if kind == "proof_bundle" else "full"
    include_payloads = params.get("include_payloads", "none")

    ranges = await _selected_stream_ranges(conn, org_id, params, project_id)
    if not ranges:
        raise ExportBuildError("no events match the export scope")

    events_by_stream: dict[str, list[DbRow]] = {}
    checkpoints: list[dict[str, Any]] = []
    proofs: list[dict[str, Any]] = []
    streams: list[BundleStream] = []

    for stream_id, (min_seq, max_seq) in ranges.items():
        covering = await _ensure_checkpoint(
            conn, settings, org_id, stream_id, max_seq, object_store
        )
        chain = await _checkpoint_chain(conn, org_id, stream_id, covering["to_seq"])
        checkpoints.extend(_checkpoint_entry(row) for row in chain)

        if mode == "full":
            from_seq, to_seq = 1, covering["to_seq"]
        else:
            from_seq, to_seq = min_seq, max_seq
        events = await _fetch_range(conn, org_id, stream_id, from_seq, to_seq)
        if len(events) != to_seq - from_seq + 1:
            raise ExportBuildError(f"stream {stream_id}: selected range is not contiguous")
        events_by_stream[stream_id] = events
        streams.append(
            BundleStream(
                stream_id=stream_id,
                from_seq=from_seq,
                to_seq=to_seq,
                event_count=len(events),
                checkpoint_to_seq=covering["to_seq"],
            )
        )

        if mode == "proof":
            hashes = await _all_stream_hashes(conn, org_id, stream_id, covering["to_seq"])
            tree = MerkleTree(hashes)
            for event in events:
                proofs.append(
                    {
                        "event_id": event["event_id"],
                        "event_hash": format_hash(event["event_hash"]),
                        "index": event["seq"] - 1,
                        "tree_size": covering["to_seq"],
                        "audit_path": [
                            format_hash(node) for node in tree.inclusion_proof(event["seq"] - 1)
                        ],
                        "checkpoint_hash": format_hash(covering["checkpoint_hash"]),
                    }
                )

    all_events = [event for stream_events in events_by_stream.values() for event in stream_events]
    keys = await _load_keys(conn)
    used_key_ids = {checkpoint["signing_key_id"] for checkpoint in checkpoints}
    required_fingerprints = sorted(
        keys[key_id].fingerprint for key_id in used_key_ids if key_id in keys
    )

    files: dict[str, bytes] = {}
    files["events.jsonl"] = (
        b"\n".join(canonicalize(event["envelope"]) for event in all_events) + b"\n"
    )
    files["checkpoints.jsonl"] = b"\n".join(canonicalize(cp) for cp in checkpoints) + b"\n"
    files["keys.json"] = canonicalize([_key_entry(key) for key in keys.values()])
    if mode == "proof":
        files["proofs.jsonl"] = b"\n".join(canonicalize(proof) for proof in proofs) + b"\n"
    if include_payloads == "redacted":
        files.update(
            await _export_plaintext_payloads(conn, org_id, all_events, key_provider, object_store)
        )

    manifest = BundleManifest(
        bundle_version="1",
        org_id=str(org_id),
        generated_at=isoformat_z(utcnow()),
        tool_version=verifier_version,
        mode=mode,  # type: ignore[arg-type]
        streams=streams,
        files={name: format_hash(sha256_bytes(data)) for name, data in files.items()},
        key_fingerprints_required=required_fingerprints,
        decrypted_payloads=include_payloads == "redacted",
    )
    manifest_bytes = canonicalize(manifest.model_dump(mode="json"))
    readme = (
        "VeritasLayer export bundle\n"
        f"org: {org_id}\n"
        f"mode: {mode}\n"
        "Verify offline with:\n"
        f"  veritas-verify {bundle_dir.name} --trust <fingerprint>\n"
        "Trusted key fingerprints:\n"
        + "".join(f"  {fingerprint}\n" for fingerprint in required_fingerprints)
        + "A proof bundle proves each included event against a signed checkpoint; "
        "an evidence bundle proves complete stream prefixes.\n"
    )
    await asyncio.to_thread(_write_bundle_files, bundle_dir, files, manifest_bytes, readme)

    report = await asyncio.to_thread(
        verify_bundle,
        bundle_dir,
        VerifyOptions(trust_fingerprints=frozenset(required_fingerprints)),
    )
    if not report.ok:
        VERIFICATION_FAILURES_TOTAL.labels(scope="export").inc()
        raise ExportBuildError("bundle failed self-verification: " + "; ".join(report.errors[:5]))
    if kind == "audit_packet":
        summary = _packet_summary(
            export=export,
            params=params,
            streams=streams,
            events=all_events,
            checkpoints=checkpoints,
            proofs=proofs,
            manifest_hash=format_hash(sha256_bytes(manifest_bytes)),
            fingerprints=required_fingerprints,
            verification=report,
        )
        bundle_dir.joinpath("summary.json").write_bytes(canonicalize(summary))
        bundle_dir.joinpath("report.html").write_text(_render_report(summary), encoding="utf-8")
    return manifest_bytes


def _packet_summary(
    *,
    export: DbRow,
    params: dict[str, Any],
    streams: list[BundleStream],
    events: list[DbRow],
    checkpoints: list[dict[str, Any]],
    proofs: list[dict[str, Any]],
    manifest_hash: str,
    fingerprints: list[str],
    verification: Any,
) -> dict[str, Any]:
    tombstones = [
        str(event["event_id"]) for event in events if event["event_type"] in TOMBSTONE_EVENTS
    ]
    export_id = str(export["id"])
    filename = f"veritas-export-{export_id}.zip"
    return {
        "export_id": export_id,
        "kind": export["kind"],
        "org_id": str(export["org_id"]),
        "project_id": str(export["project_id"]) if export["project_id"] else None,
        "generated_at": isoformat_z(utcnow()),
        "scope": params,
        "streams": [stream.model_dump(mode="json") for stream in streams],
        "event_count": len(events),
        "checkpoint_count": len(checkpoints),
        "proof_count": len(proofs),
        "tombstone_event_ids": tombstones,
        "key_fingerprints_required": fingerprints,
        "manifest_hash": manifest_hash,
        "verification": {
            "ok": bool(verification.ok),
            "mode": verification.mode,
            "events": verification.events,
            "checkpoints": verification.checkpoints,
            "proofs": verification.proofs,
            "payloads": verification.payloads,
            "tombstones": len(verification.tombstones),
            "errors": list(verification.errors[:20]),
        },
        "verify_command": (f"veritas-verify {filename} --trust <fingerprint>"),
        "integrity_statement": (
            "The events in this packet are signed-ledger records: each stream forms a "
            "SHA-256 hash chain and every included prefix is committed to by an Ed25519 "
            "checkpoint signed with the organization's signing key. Included payloads "
            "match their committed plaintext hashes. Tombstone events record expected "
            "erasures or retention expiry; they are not integrity failures. This packet "
            "does not prove that the recorded agent behavior itself was honest, nor that "
            "any human attestation was wise."
        ),
    }


def _render_report(summary: dict[str, Any]) -> str:
    """Render the print-ready audit packet report (no external assets)."""
    escape = html.escape

    def cell(value: Any) -> str:
        return f"<td>{escape(str(value))}</td>"

    stream_rows = "".join(
        "<tr>"
        + cell(stream["stream_id"])
        + cell(stream["from_seq"])
        + cell(stream["to_seq"])
        + cell(stream["event_count"])
        + cell(stream["checkpoint_to_seq"])
        + "</tr>"
        for stream in summary["streams"]
    )
    scope_rows = "".join(
        f'<tr><th scope="row">{escape(str(name))}</th><td>{escape(str(value))}</td></tr>'
        for name, value in summary["scope"].items()
        if value not in (None, "", [])
    )
    fingerprint_items = "".join(
        f"<li><code>{escape(fingerprint)}</code></li>"
        for fingerprint in summary["key_fingerprints_required"]
    )
    tombstone_block = (
        f"<p><strong>{len(summary['tombstone_event_ids'])}</strong> tombstone event(s) "
        "cover expected erasure or retention expiry; the verifier reports them as "
        "expected erasures, not errors.</p>"
        if summary["tombstone_event_ids"]
        else "<p>No tombstone events are included in this scope.</p>"
    )
    verification = summary["verification"]
    verified_label = "passed" if verification["ok"] else "FAILED"
    css = (
        ":root { color-scheme: light; }",
        "body { font-family: ui-sans-serif, system-ui, sans-serif; margin: 2rem auto; "
        "max-width: 60rem; padding: 0 1rem; color: #1a1a1a; line-height: 1.5; }",
        "h1 { font-size: 1.6rem; margin-bottom: 0.25rem; }",
        "h2 { font-size: 1.1rem; margin-top: 2rem; border-bottom: 1px solid #ccc; "
        "padding-bottom: 0.25rem; }",
        "table { border-collapse: collapse; width: 100%; margin-top: 0.75rem; font-size: 0.9rem; }",
        "th, td { border: 1px solid #ccc; padding: 0.35rem 0.5rem; text-align: left; "
        "vertical-align: top; }",
        'th[scope="row"] { width: 12rem; background: #f4f4f4; }',
        "code, pre { font-family: ui-monospace, monospace; font-size: 0.85rem; "
        "background: #f4f4f4; }",
        "pre { padding: 0.75rem; overflow-x: auto; }",
        ".statement { border-left: 4px solid #444; padding-left: 1rem; }",
        "footer { margin-top: 2.5rem; border-top: 1px solid #ccc; padding-top: 0.75rem; "
        "font-size: 0.8rem; color: #555; }",
        "@media print { body { margin: 0; max-width: none; } h2 { page-break-after: avoid; } }",
    )
    lines = [
        "<!doctype html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>VeritasLayer audit packet {escape(summary['export_id'])}</title>",
        "<style>",
        *(f"  {rule}" for rule in css),
        "</style>",
        "</head>",
        "<body>",
        "<h1>VeritasLayer audit packet</h1>",
        f"<p>Export <code>{escape(summary['export_id'])}</code> · "
        f"generated {escape(summary['generated_at'])}</p>",
        "",
        "<h2>Scope</h2>",
        "<table>",
        "<tbody>",
        '<tr><th scope="row">Organization</th>'
        f"<td><code>{escape(summary['org_id'])}</code></td></tr>",
        '<tr><th scope="row">Project</th>'
        f"<td><code>{escape(str(summary['project_id'] or 'all projects'))}</code></td></tr>",
        '<tr><th scope="row">Manifest hash</th>'
        f"<td><code>{escape(summary['manifest_hash'])}</code></td></tr>",
        scope_rows,
        "</tbody>",
        "</table>",
        "",
        "<h2>Coverage</h2>",
        "<table>",
        "<thead><tr><th>Stream</th><th>From seq</th><th>To seq</th><th>Events</th>"
        "<th>Checkpoint through</th></tr></thead>",
        f"<tbody>{stream_rows}</tbody>",
        "</table>",
        f"<p>{summary['event_count']} event(s), {summary['checkpoint_count']} "
        f"checkpoint(s), {summary['proof_count']} proof(s).</p>",
        tombstone_block,
        "",
        "<h2>Integrity statement</h2>",
        f'<p class="statement">{escape(summary["integrity_statement"])}</p>',
        f"<p>Self-verification: <strong>{verified_label}</strong> in "
        f"{escape(str(verification['mode']))} mode.</p>",
        "",
        "<h2>Verify offline</h2>",
        "<p>Run the standalone verifier with no network access:</p>",
        f"<pre>{escape(summary['verify_command'])}</pre>",
        "<p>Trusted signing-key fingerprints for this packet:</p>",
        f"<ul>{fingerprint_items}</ul>",
        "<p>Exit code 0 means the packet is valid; 1 means invalid; "
        "2 means a usage or IO error.</p>",
        "",
        "<footer>Generated by VeritasLayer. The ledger proves what was recorded and "
        "that it was not altered; it does not prove that the recorded agent behavior "
        "was honest.</footer>",
        "</body>",
        "</html>",
    ]
    return "\n".join(lines) + "\n"


def _write_bundle_files(
    bundle_dir: Path, files: dict[str, bytes], manifest: bytes, readme: str
) -> None:
    bundle_dir.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        target = bundle_dir / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    (bundle_dir / "manifest.json").write_bytes(manifest)
    (bundle_dir / "README.txt").write_text(readme, encoding="utf-8")


def _zip_bundle(bundle_dir: Path) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(bundle_dir.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(bundle_dir).as_posix())
    return buffer.getvalue()


# --- Lifecycle ----------------------------------------------------------------


async def build_export(
    conn: DbConnection,
    settings: Settings,
    export_id: uuid.UUID,
    object_store: ObjectStore,
    key_provider: LocalKeyProvider,
) -> DbRow:
    """Build, self-verify and store one export. Idempotent: a ready export is returned."""
    export = await fetchone(
        conn,
        "SELECT * FROM evidence_exports WHERE id = %s FOR UPDATE",
        (export_id,),
    )
    if export is None:
        raise NotFound("Export not found")
    if export["status"] == "ready":
        return export

    await execute(
        conn,
        "UPDATE evidence_exports SET status = 'building', error = NULL WHERE id = %s",
        (export_id,),
    )
    await conn.commit()

    try:
        with tempfile.TemporaryDirectory(prefix="vl-export-") as tmp:
            bundle_dir = Path(tmp) / "bundle"
            await _build_bundle(conn, settings, export, bundle_dir, object_store, key_provider)
            archive = _zip_bundle(bundle_dir)
            manifest_hash = sha256_bytes((bundle_dir / "manifest.json").read_bytes())
        object_key = f"orgs/{export['org_id']}/exports/{export_id}/bundle.zip"
        await asyncio.to_thread(object_store.put, object_key, archive)
        updated = await fetchone(
            conn,
            """
            UPDATE evidence_exports SET
                status = 'ready', object_ref = %s, manifest_hash = %s,
                completed_at = now(), expires_at = now() + make_interval(days => %s)
            WHERE id = %s
            RETURNING *
            """,
            (object_key, manifest_hash, settings.export_ttl_days, export_id),
        )
        assert updated is not None
        requested_by = updated["requested_by"]
        await append_inline_event(
            conn,
            org_id=updated["org_id"],
            project_id=(updated["project_id"] or await default_project_id(conn, updated["org_id"])),
            stream_id="governance",
            event_type="export.completed",
            actor=(
                {"type": "user", "id": str(requested_by)}
                if requested_by is not None
                else {"type": "system", "id": "vl-worker"}
            ),
            payload_inline={
                "export_id": str(export_id),
                "kind": updated["kind"],
                "manifest_hash": format_hash(updated["manifest_hash"]),
                "object_ref": updated["object_ref"],
            },
        )
        return updated
    except Exception as exc:
        log.exception(
            "export build failed", extra={"event": "export_failed", "export_id": str(export_id)}
        )
        failed = await fetchone(
            conn,
            """
            UPDATE evidence_exports SET status = 'failed', error = %s, completed_at = now()
            WHERE id = %s RETURNING *
            """,
            (str(exc)[:2000], export_id),
        )
        assert failed is not None
        return failed


async def create_export(
    conn: DbConnection,
    settings: Settings,
    principal: Principal,
    payload: ExportCreateRequest,
    object_store: ObjectStore,
    key_provider: LocalKeyProvider,
) -> DbRow:
    project_id = scoped_project_id(principal, payload.project_id)
    params = payload.model_dump(mode="json", exclude={"kind", "project_id"})
    count = await count_scope_events(
        conn,
        principal.org_id,
        {k: v for k, v in params.items() if k not in ("include_payloads", "checkpoint_to_seq")},
        project_id,
    )
    if count == 0:
        raise ValidationFailed("no events match the export scope")
    if count > _MAX_EVENT_ROWS:
        raise ValidationFailed(f"export scope has {count} events; the limit is {_MAX_EVENT_ROWS}")
    row = await fetchone(
        conn,
        """
        INSERT INTO evidence_exports (org_id, project_id, kind, params, requested_by)
        VALUES (%s, %s, %s, %s, %s)
        RETURNING *
        """,
        (
            principal.org_id,
            project_id,
            payload.kind,
            Jsonb(params),
            principal.user_id,
        ),
    )
    assert row is not None
    actor = (
        {"type": "api_key", "id": str(principal.api_key_id)}
        if principal.kind == "api_key"
        else {"type": "user", "id": str(principal.user_id)}
    )
    await append_access_event(
        conn,
        org_id=principal.org_id,
        project_id=project_id or await default_project_id(conn, principal.org_id),
        actor=actor,
        action="export.created",
        resource=f"export:{row['id']}",
        request_id=current_request_id(),
    )
    if count <= settings.export_sync_max_events:
        return await build_export(conn, settings, row["id"], object_store, key_provider)
    await enqueue(
        conn,
        EXPORT_BUILD,
        {"export_id": str(row["id"]), "org_id": str(principal.org_id)},
    )
    return row


async def list_exports(
    conn: DbConnection, org_id: uuid.UUID, *, limit: int, after: tuple[datetime, uuid.UUID] | None
) -> list[DbRow]:
    cursor_ts, cursor_id = after if after is not None else (None, None)
    return await fetchall(
        conn,
        """
        SELECT * FROM evidence_exports
        WHERE org_id = %s
          AND (%s::timestamptz IS NULL OR (created_at, id) < (%s, %s))
        ORDER BY created_at DESC, id DESC
        LIMIT %s
        """,
        (org_id, cursor_ts, cursor_ts, cursor_id, limit),
    )


async def get_export(conn: DbConnection, org_id: uuid.UUID, export_id: uuid.UUID) -> DbRow:
    row = await fetchone(
        conn, "SELECT * FROM evidence_exports WHERE id = %s AND org_id = %s", (export_id, org_id)
    )
    if row is None:
        raise NotFound("Export not found")
    return row


async def download_export(
    conn: DbConnection,
    principal: Principal,
    export_id: uuid.UUID,
    object_store: ObjectStore,
) -> tuple[DbRow, bytes]:
    row = await get_export(conn, principal.org_id, export_id)
    if row["status"] != "ready":
        raise Conflict(f"export is {row['status']}, not ready")
    if row["expires_at"] is not None and row["expires_at"] <= datetime.now(UTC):
        raise Gone("export has expired")
    if principal.project_id is not None and row["project_id"] != principal.project_id:
        raise NotFound("Export not found")

    data = await asyncio.to_thread(object_store.get, row["object_ref"])
    actor = (
        {"type": "api_key", "id": str(principal.api_key_id)}
        if principal.kind == "api_key"
        else {"type": "user", "id": str(principal.user_id)}
    )
    project_id = (
        row["project_id"]
        or principal.project_id
        or await default_project_id(conn, principal.org_id)
    )
    await append_access_event(
        conn,
        org_id=principal.org_id,
        project_id=project_id,
        actor=actor,
        action="export.download",
        resource=f"export:{export_id}",
        request_id=current_request_id(),
    )
    return row, data


async def export_handler(
    payload: dict[str, Any],
    *,
    settings: Settings,
    object_store: ObjectStore,
    key_provider: LocalKeyProvider,
) -> None:
    """Worker entry point for ``export.build`` jobs."""
    async with tenant_connection(settings, org_id=uuid.UUID(payload["org_id"])) as conn:
        await build_export(
            conn, settings, uuid.UUID(payload["export_id"]), object_store, key_provider
        )


__all__ = [
    "EXPORT_BUILD",
    "ExportBuildError",
    "build_export",
    "create_export",
    "download_export",
    "export_handler",
    "get_export",
    "list_exports",
    "parse_hash",
]
