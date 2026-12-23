"""Integration tests for verifiable export bundles and download auditing."""

from __future__ import annotations

import io
import json
import uuid
import zipfile
from hashlib import sha256
from pathlib import Path

import httpx

from veritas_api.export.service import EXPORT_BUILD
from veritas_api.jobs.handlers import default_handlers
from veritas_api.jobs.worker import Worker
from veritas_verify.events import verify_event_chain
from veritas_verify.verify import VerifyOptions, verify_bundle

from .helpers import csrf_headers
from .helpers import ingest as _ingest
from .helpers import ingest_auth as _ingest_auth
from .helpers import ingest_body as _ingest_body


async def _stream_with_events(client: httpx.AsyncClient) -> tuple[dict, dict, str]:
    user, key = await _ingest_auth(client)
    agent = f"export-{uuid.uuid4().hex[:8]}"
    stream = f"agent:{agent}:production"
    response = await _ingest(client, key["key"], _ingest_body(agent))
    assert response.status_code == 201, response.text
    return user, key, stream


async def _post_export(client: httpx.AsyncClient, payload: dict) -> httpx.Response:
    return await client.post("/v1/exports", json=payload, headers=csrf_headers(client))


def _extract_zip(content: bytes, target: Path) -> Path:
    bundle = target / "bundle"
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        archive.extractall(bundle)
    return bundle


def _trust_from_bundle(bundle: Path) -> VerifyOptions:
    manifest = json.loads((bundle / "manifest.json").read_text())
    return VerifyOptions(trust_fingerprints=frozenset(manifest["key_fingerprints_required"]))


async def test_proof_export_downloads_and_verifies(
    api_client: httpx.AsyncClient, tmp_path: Path
) -> None:
    _user, _key, stream = await _stream_with_events(api_client)
    created = await _post_export(api_client, {"kind": "proof_bundle", "stream_ids": [stream]})
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["status"] == "ready"
    assert body["manifest_hash"].startswith("sha256:")
    assert body["completed_at"] and body["expires_at"]

    download = await api_client.get(f"/v1/exports/{body['id']}/download")
    assert download.status_code == 200, download.text
    assert download.headers["content-type"] == "application/zip"
    bundle = _extract_zip(download.content, tmp_path)
    assert (bundle / "proofs.jsonl").is_file()
    report = verify_bundle(bundle, _trust_from_bundle(bundle))
    assert report.ok, report.errors
    assert report.mode == "proof"


async def test_evidence_export_with_redacted_payloads(
    api_client: httpx.AsyncClient, tmp_path: Path
) -> None:
    _user, _key, stream = await _stream_with_events(api_client)
    created = await _post_export(
        api_client,
        {"kind": "evidence_bundle", "stream_ids": [stream], "include_payloads": "redacted"},
    )
    assert created.status_code == 201, created.text
    assert created.json()["status"] == "ready"

    download = await api_client.get(f"/v1/exports/{created.json()['id']}/download")
    bundle = _extract_zip(download.content, tmp_path)
    manifest = json.loads((bundle / "manifest.json").read_text())
    assert manifest["mode"] == "full"
    assert manifest["decrypted_payloads"] is True
    assert any(name.startswith("payloads/") for name in manifest["files"])
    # Stored payloads are already redacted before encryption.
    payload_text = b"".join(
        (bundle / name).read_bytes() for name in manifest["files"] if name.startswith("payloads/")
    ).decode()
    assert "alice@example.com" not in payload_text
    assert "[REDACTED:email]" in payload_text

    report = verify_bundle(bundle, _trust_from_bundle(bundle))
    assert report.ok, report.errors


async def test_download_appends_access_event(api_client: httpx.AsyncClient, db_conn) -> None:
    user, _key, stream = await _stream_with_events(api_client)
    created = await _post_export(api_client, {"kind": "proof_bundle", "stream_ids": [stream]})
    await api_client.get(f"/v1/exports/{created.json()['id']}/download")

    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT envelope FROM ledger_events
            WHERE org_id = %s AND stream_id = 'access' ORDER BY seq
            """,
            (user["org"]["id"],),
        )
        envelopes = [row[0] for row in cur.fetchall()]
    downloads = [
        envelope
        for envelope in envelopes
        if envelope["payload_inline"]["action"] == "export.download"
    ]
    assert len(downloads) == 1
    assert downloads[0]["event_type"] == "access.logged"
    assert downloads[0]["payload_inline"]["resource"] == f"export:{created.json()['id']}"
    assert verify_event_chain(envelopes) == []


async def test_large_export_runs_as_worker_job(api_client: httpx.AsyncClient, api_settings) -> None:
    _user, _key, stream = await _stream_with_events(api_client)
    original = api_settings.export_sync_max_events
    api_settings.export_sync_max_events = 0
    try:
        created = await _post_export(api_client, {"kind": "proof_bundle", "stream_ids": [stream]})
    finally:
        api_settings.export_sync_max_events = original
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["status"] == "queued"
    assert body["manifest_hash"] is None

    worker = Worker(
        api_settings,
        default_handlers(api_settings),
        worker_id="export-test-worker",
        kinds=(EXPORT_BUILD,),
    )
    assert await worker.run_once() is True

    detail = await api_client.get(f"/v1/exports/{body['id']}")
    assert detail.json()["status"] == "ready"
    assert detail.json()["manifest_hash"].startswith("sha256:")


async def test_failed_build_is_never_marked_ready(
    api_client: httpx.AsyncClient, api_settings, db_conn
) -> None:
    user, _key, stream = await _stream_with_events(api_client)
    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT payload_ref FROM ledger_events
            WHERE org_id = %s AND payload_ref IS NOT NULL LIMIT 1
            """,
            (user["org"]["id"],),
        )
        payload_ref = cur.fetchone()[0]
    (Path(api_settings.data_dir) / "objects" / payload_ref).unlink()

    created = await _post_export(
        api_client,
        {"kind": "evidence_bundle", "stream_ids": [stream], "include_payloads": "redacted"},
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["status"] == "failed"
    assert body["manifest_hash"] is None
    assert body["error"]

    download = await api_client.get(f"/v1/exports/{body['id']}/download")
    assert download.status_code == 409


async def test_export_scope_is_validated(api_client: httpx.AsyncClient) -> None:
    await _ingest_auth(api_client)
    empty = await _post_export(api_client, {"kind": "proof_bundle"})
    assert empty.status_code == 422

    unrelated = await _post_export(
        api_client, {"kind": "proof_bundle", "stream_ids": ["agent:none:production"]}
    )
    assert unrelated.status_code == 422
    assert unrelated.json()["code"] == "validation_failed"


async def test_export_is_tenant_isolated(api_client: httpx.AsyncClient, client_factory) -> None:
    _user, _key, stream = await _stream_with_events(api_client)
    created = await _post_export(api_client, {"kind": "proof_bundle", "stream_ids": [stream]})
    export_id = created.json()["id"]

    other = client_factory()
    await _ingest_auth(other)
    assert (await other.get(f"/v1/exports/{export_id}")).status_code == 404
    assert (await other.get(f"/v1/exports/{export_id}/download")).status_code == 404
    listed = await other.get("/v1/exports")
    assert listed.json()["items"] == []


async def test_export_requires_read_scope(api_client: httpx.AsyncClient, client_factory) -> None:
    await _ingest_auth(api_client)
    ingest_key = await api_client.post(
        "/v1/api-keys",
        json={"name": "ingest only", "scopes": ["ingest"]},
        headers={
            "X-VL-CSRF": api_client.cookies["vl_csrf"],
            "Origin": "http://127.0.0.1:5173",
        },
    )
    limited = client_factory()
    limited.headers["Authorization"] = f"Bearer {ingest_key.json()['key']}"
    assert (
        await limited.post("/v1/exports", json={"kind": "proof_bundle", "stream_ids": ["a:b:c"]})
    ).status_code == 403
    assert (await limited.get("/v1/exports")).status_code == 403


async def test_expired_export_cannot_be_downloaded(api_client: httpx.AsyncClient, db_conn) -> None:
    _user, _key, stream = await _stream_with_events(api_client)
    created = await _post_export(api_client, {"kind": "proof_bundle", "stream_ids": [stream]})
    export_id = created.json()["id"]
    with db_conn.cursor() as cur:
        cur.execute(
            "UPDATE evidence_exports SET expires_at = now() - interval '1 day' WHERE id = %s",
            (export_id,),
        )
    db_conn.commit()

    response = await api_client.get(f"/v1/exports/{export_id}/download")
    assert response.status_code == 410
    assert "expired" in response.json()["detail"]


async def test_audit_packet_has_report_summary_and_verifies_offline(
    api_client: httpx.AsyncClient, tmp_path: Path
) -> None:
    from veritas_verify.cli import main as verify_cli

    _user, _key, stream = await _stream_with_events(api_client)
    created = await _post_export(api_client, {"kind": "audit_packet", "stream_ids": [stream]})
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["status"] == "ready"
    assert body["kind"] == "audit_packet"
    assert body["manifest_hash"].startswith("sha256:")

    download = await api_client.get(f"/v1/exports/{body['id']}/download")
    assert download.status_code == 200, download.text
    packet_path = tmp_path / f"veritas-export-{body['id']}.zip"
    packet_path.write_bytes(download.content)
    bundle = _extract_zip(download.content, tmp_path)

    # The packet is the flat verifiable bundle plus the human/machine reports.
    for name in (
        "manifest.json",
        "events.jsonl",
        "checkpoints.jsonl",
        "keys.json",
        "README.txt",
        "summary.json",
        "report.html",
    ):
        assert (bundle / name).is_file(), name
    assert not (bundle / "proofs.jsonl").exists()

    manifest_bytes = (bundle / "manifest.json").read_bytes()
    assert body["manifest_hash"] == f"sha256:{sha256(manifest_bytes).hexdigest()}"

    summary = json.loads((bundle / "summary.json").read_text())
    assert summary["kind"] == "audit_packet"
    assert summary["streams"][0]["stream_id"] == stream
    assert summary["verification"]["ok"] is True
    assert summary["verification"]["mode"] == "full"
    assert summary["manifest_hash"] == body["manifest_hash"]
    assert summary["key_fingerprints_required"]

    report_html = (bundle / "report.html").read_text()
    assert "VeritasLayer audit packet" in report_html
    assert stream in report_html
    assert summary["key_fingerprints_required"][0] in report_html
    assert "Integrity statement" in report_html
    assert "Verify offline" in report_html

    # The flat packet verifies offline with the standalone CLI and no network.
    fingerprint = summary["key_fingerprints_required"][0]
    assert verify_cli([str(packet_path), "--trust", fingerprint]) == 0


async def test_audit_packet_appends_export_completed_governance_event(
    api_client: httpx.AsyncClient, db_conn
) -> None:
    user, _key, stream = await _stream_with_events(api_client)
    created = await _post_export(api_client, {"kind": "audit_packet", "stream_ids": [stream]})
    assert created.status_code == 201, created.text
    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT envelope FROM ledger_events
            WHERE org_id = %s AND stream_id = 'governance' ORDER BY seq
            """,
            (user["org"]["id"],),
        )
        envelopes = [row[0] for row in cur.fetchall()]
    completed = [
        envelope
        for envelope in envelopes
        if envelope["event_type"] == "export.completed"
        and envelope["payload_inline"]["export_id"] == created.json()["id"]
    ]
    assert len(completed) == 1
    assert completed[0]["payload_inline"]["manifest_hash"] == created.json()["manifest_hash"]
    assert completed[0]["payload_inline"]["kind"] == "audit_packet"
    assert verify_event_chain(envelopes) == []


async def test_exports_list_paginates(api_client: httpx.AsyncClient) -> None:
    _user, _key, stream = await _stream_with_events(api_client)
    for _ in range(2):
        created = await _post_export(api_client, {"kind": "proof_bundle", "stream_ids": [stream]})
        assert created.json()["status"] == "ready"

    first = (await api_client.get("/v1/exports", params={"limit": 1})).json()
    assert len(first["items"]) == 1 and first["next_cursor"]
    second = (
        await api_client.get("/v1/exports", params={"limit": 1, "cursor": first["next_cursor"]})
    ).json()
    assert len(second["items"]) == 1
    assert first["items"][0]["id"] != second["items"][0]["id"]
