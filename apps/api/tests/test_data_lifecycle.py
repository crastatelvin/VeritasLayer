"""Data lifecycle: retention resolution/expiry, legal holds, DSAR workflows and restore replay."""

from __future__ import annotations

import io
import json
import uuid
import zipfile
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx

from veritas_api.data_lifecycle.restore import replay_key_destructions
from veritas_api.data_lifecycle.retention import run_retention_expiry
from veritas_api.db import tenant_connection
from veritas_api.services import build_object_store
from veritas_verify.events import verify_event_chain
from veritas_verify.verify import VerifyOptions, verify_bundle

from .helpers import (
    PASSWORD,
    create_api_key,
    csrf_headers,
    ingest,
    ingest_body,
    iso_z,
    register_user,
)


async def _second_member(
    other_client: httpx.AsyncClient,
    db_conn: Any,
    org_id: str,
    *,
    role: str = "admin",
) -> dict[str, Any]:
    second = await register_user(other_client)
    with db_conn.cursor() as cur:
        cur.execute(
            "INSERT INTO org_memberships (org_id, user_id, role) VALUES (%s, %s, %s)",
            (org_id, second["user"]["id"], role),
        )
    db_conn.commit()
    login = await other_client.post(
        "/v1/auth/login",
        json={"email": second["user"]["email"], "password": PASSWORD, "org_id": org_id},
    )
    assert login.status_code == 200, login.text
    return second


def _project_id(db_conn: Any, org_id: str) -> str:
    with db_conn.cursor() as cur:
        cur.execute(
            "SELECT id FROM projects WHERE org_id = %s ORDER BY created_at, id LIMIT 1",
            (org_id,),
        )
        return str(cur.fetchone()[0])


def _stream_envelopes(db_conn: Any, org_id: str, stream_id: str) -> list[dict[str, Any]]:
    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT envelope FROM ledger_events
            WHERE org_id = %s AND stream_id = %s ORDER BY seq
            """,
            (org_id, stream_id),
        )
        return [row[0] for row in cur.fetchall()]


def _trust_from_bundle(bundle: Path) -> VerifyOptions:
    manifest = json.loads((bundle / "manifest.json").read_text())
    return VerifyOptions(trust_fingerprints=frozenset(manifest["key_fingerprints_required"]))


def _extract_export(content: bytes, target: Path) -> Path:
    bundle = target / "bundle"
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        archive.extractall(bundle)
    return bundle


async def _ingest_subject(
    api_client: httpx.AsyncClient,
    key: str,
    agent: str,
    *,
    subject_ref: str,
    decision_id: str | None = None,
    summary: str = "Denied claim CLM-8841",
) -> tuple[dict[str, Any], str, str]:
    body = ingest_body(agent, decision_summary=summary)
    body["decisions"][0]["subject_ref"] = subject_ref
    if decision_id is not None:
        body["decisions"][0]["decision_id"] = decision_id
    response = await ingest(api_client, key, body)
    assert response.status_code == 201, response.text
    receipt = next(
        item for item in response.json()["receipts"] if item["event_type"] == "decision.recorded"
    )
    user = (await api_client.get("/v1/auth/me")).json()
    return user, str(receipt["event_id"]), f"agent:{agent}:production"


async def test_retention_resolution_policy_specificity_and_eu_floor(
    api_client: httpx.AsyncClient, db_conn: Any
) -> None:
    user = await register_user(api_client)
    org_id = user["org"]["id"]
    project_id = _project_id(db_conn, org_id)
    key = await create_api_key(api_client, ["ingest"], name="retention ingest")
    agent = f"retention-{uuid.uuid4().hex[:8]}"

    first = await ingest(api_client, key["key"], ingest_body(agent))
    assert first.status_code == 201, first.text

    # Free plan default is 30 days, but the high-risk project hits the EU floor.
    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT extract(day FROM retention_until - received_at) AS days,
                   retention_until > received_at AS future
            FROM ledger_events
            WHERE org_id = %s AND stream_id = %s AND event_type = 'decision.recorded'
            """,
            (org_id, f"agent:{agent}:production"),
        )
        days, future = cur.fetchone()
    assert int(days) == 180
    assert future is True

    preview = await api_client.post(
        "/v1/retention-policies/preview",
        json={
            "project_id": project_id,
            "data_class": "default",
            "retention_days": 30,
        },
        headers=csrf_headers(api_client),
    )
    assert preview.status_code == 200, preview.text
    preview_body = preview.json()
    assert preview_body["floor_applies"] is True
    assert preview_body["below_floor"] is True
    assert preview_body["floor_days"] == 180
    assert preview_body["resolved_days"] == 180
    assert preview_body["requested_days"] == 30
    assert preview_body["warning"]
    assert preview_body["effective_from"].endswith("Z")
    assert preview_body["retention_until"] > preview_body["requested_retention_until"]
    assert "retention.previewed" in [
        env["payload_inline"]["action"] for env in _stream_envelopes(db_conn, org_id, "access")
    ]

    rejected = await api_client.post(
        "/v1/retention-policies",
        json={
            "project_id": project_id,
            "data_class": "default",
            "retention_days": 30,
            "legal_basis": "Too short for high risk",
        },
        headers=csrf_headers(api_client),
    )
    assert rejected.status_code == 422
    assert "180" in rejected.json()["detail"]

    with db_conn.cursor() as cur:
        cur.execute("SELECT id FROM agents WHERE org_id = %s AND name = %s", (org_id, agent))
        agent_id = str(cur.fetchone()[0])

    project_policy = await api_client.post(
        "/v1/retention-policies",
        json={
            "project_id": project_id,
            "data_class": "default",
            "retention_days": 300,
            "legal_basis": "Project default",
        },
        headers=csrf_headers(api_client),
    )
    assert project_policy.status_code == 201, project_policy.text
    agent_policy = await api_client.post(
        "/v1/retention-policies",
        json={
            "project_id": project_id,
            "agent_id": agent_id,
            "data_class": "default",
            "retention_days": 200,
            "legal_basis": "Agent specific",
        },
        headers=csrf_headers(api_client),
    )
    assert agent_policy.status_code == 201, agent_policy.text

    second = await ingest(api_client, key["key"], ingest_body(agent))
    assert second.status_code == 201, second.text
    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT extract(day FROM retention_until - received_at)
            FROM ledger_events
            WHERE org_id = %s AND stream_id = %s
            ORDER BY seq DESC LIMIT 1
            """,
            (org_id, f"agent:{agent}:production"),
        )
        assert int(cur.fetchone()[0]) == 200

    listed = await api_client.get("/v1/retention-policies")
    assert listed.status_code == 200, listed.text
    body = listed.json()
    assert len(body["items"]) == 2
    assert {item["retention_days"] for item in body["items"]} == {300, 200}
    project_view = next(item for item in body["projects"] if item["id"] == project_id)
    assert project_view["high_risk"] is True
    assert project_view["eu_floor_days"] == 180
    assert project_view["default_days"] == 300
    assert any(item["id"] == agent_id and item["risk_class"] == "high" for item in body["agents"])

    bad_agent = await api_client.post(
        "/v1/retention-policies",
        json={
            "project_id": project_id,
            "agent_id": str(uuid.uuid4()),
            "retention_days": 365,
        },
        headers=csrf_headers(api_client),
    )
    assert bad_agent.status_code == 422


async def test_retention_expiry_destroys_keys_appends_tombstones_and_verifies(
    api_client: httpx.AsyncClient, api_settings, db_conn: Any, tmp_path: Path
) -> None:
    user = await register_user(api_client)
    org_id = user["org"]["id"]
    key = await create_api_key(api_client, ["ingest"], name="expiry ingest")
    agent = f"expiry-{uuid.uuid4().hex[:8]}"
    stream = f"agent:{agent}:production"
    body = ingest_body(agent)
    response = await ingest(api_client, key["key"], body)
    assert response.status_code == 201, response.text
    event_ids = [item["event_id"] for item in response.json()["receipts"]]

    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT e.event_id, e.key_id, e.payload_ref, e.seq, e.retention_until
            FROM ledger_events e
            WHERE e.org_id = %s AND e.stream_id = %s
            ORDER BY e.seq
            """,
            (org_id, stream),
        )
        rows = cur.fetchall()
    assert len(rows) == 4
    decision_row = rows[-1]
    key_ids = [row[1] for row in rows]
    payload_refs = [row[2] for row in rows]
    object_root = Path(api_settings.data_dir) / "objects"
    assert all((object_root / ref).is_file() for ref in payload_refs)

    future = max(row[4] for row in rows) + timedelta(days=1)
    store = build_object_store(api_settings)
    summary = await run_retention_expiry(api_settings, store, now=future, org_id=uuid.UUID(org_id))
    assert summary[0]["destroyed_keys"] == 4
    assert summary[0]["tombstones"] == 1
    assert summary[0]["held"] == 0

    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT status, wrapped_key IS NULL, destroy_reason, destroyed_at
            FROM encryption_keys WHERE org_id = %s AND id = ANY(%s::uuid[])
            """,
            (org_id, key_ids),
        )
        key_rows = cur.fetchall()
        assert len(key_rows) == 4
        assert all(
            row[0] == "destroyed" and row[1] and row[2] == "retention_expired" for row in key_rows
        )
        assert all(row[3] is not None for row in key_rows)

        cur.execute(
            """
            SELECT key_id, event_id, reason, destroyed_at, tombstone_event_id
            FROM key_destroyed_audit WHERE org_id = %s ORDER BY created_at, id
            """,
            (org_id,),
        )
        audit_rows = cur.fetchall()
        assert len(audit_rows) == 4
        assert {str(row[0]) for row in audit_rows} == {str(k) for k in key_ids}
        assert all(row[2] == "retention_expired" and row[4] for row in audit_rows)

    # WORM local storage keeps ciphertext; destroying the key makes it unreadable.
    assert all((object_root / ref).is_file() for ref in payload_refs)

    envelopes = _stream_envelopes(db_conn, org_id, stream)
    assert verify_event_chain(envelopes) == []
    tombstone = envelopes[-1]
    assert tombstone["event_type"] == "retention.expired"
    inline = tombstone["payload_inline"]
    assert inline["kind"] == "retention_expired"
    assert {item["event_id"] for item in inline["events"]} == set(event_ids)
    assert {item["key_id"] for item in inline["events"]} == {str(k) for k in key_ids}
    assert inline["event_ids"] == [item["event_id"] for item in inline["events"]]
    assert any(item["event_id"] == decision_row[0] for item in inline["events"])

    again = await run_retention_expiry(api_settings, store, now=future, org_id=uuid.UUID(org_id))
    assert again[0]["destroyed_keys"] == 0
    assert again[0]["tombstones"] == 0

    # A later batch keeps the stream active; export verification sees the missing
    # expired payloads covered by the later tombstone.
    later = await ingest(api_client, key["key"], ingest_body(agent))
    assert later.status_code == 201, later.text
    created = await api_client.post(
        "/v1/exports",
        json={
            "kind": "evidence_bundle",
            "stream_ids": [stream],
            "include_payloads": "redacted",
        },
        headers=csrf_headers(api_client),
    )
    assert created.status_code == 201, created.text
    assert created.json()["status"] == "ready"
    download = await api_client.get(f"/v1/exports/{created.json()['id']}/download")
    assert download.status_code == 200, download.text
    bundle = _extract_export(download.content, tmp_path)
    report = verify_bundle(bundle, _trust_from_bundle(bundle))
    assert report.ok, report.errors
    assert set(event_ids) <= set(report.tombstones)


async def test_legal_hold_blocks_expiry_until_released(
    api_client: httpx.AsyncClient,
    client_factory: Any,
    api_settings,
    db_conn: Any,
) -> None:
    user = await register_user(api_client)
    org_id = user["org"]["id"]
    project_id = _project_id(db_conn, org_id)
    key = await create_api_key(api_client, ["ingest"], name="hold ingest")
    agent = f"hold-{uuid.uuid4().hex[:8]}"
    stream = f"agent:{agent}:production"
    decision_id = f"dec_{uuid.uuid4().hex[:16]}"
    body = ingest_body(agent)
    body["decisions"][0]["decision_id"] = decision_id
    response = await ingest(api_client, key["key"], body)
    assert response.status_code == 201, response.text

    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT event_id, event_type, key_id, retention_until
            FROM ledger_events WHERE org_id = %s AND stream_id = %s ORDER BY seq
            """,
            (org_id, stream),
        )
        rows = cur.fetchall()
    decision_row = next(row for row in rows if row[1] == "decision.recorded")
    future = max(row[3] for row in rows) + timedelta(days=1)

    hold_response = await api_client.post(
        "/v1/legal-holds",
        json={
            "project_id": project_id,
            "reason": "Pending litigation hold for claim review",
            "agent": agent,
            "subject_ref": "customer:9f2c",
            "decision_id": decision_id,
            "from_time": iso_z(-3600),
            "to_time": iso_z(3600),
        },
        headers=csrf_headers(api_client),
    )
    assert hold_response.status_code == 201, hold_response.text
    hold = hold_response.json()
    assert hold["active"] is True
    assert hold["created_by"] == user["user"]["id"]
    assert hold["scope"]["agent"] == agent
    assert hold["scope"]["decision_id"] == decision_id
    assert hold["scope"]["subject_ref_hash"] and len(hold["scope"]["subject_ref_hash"]) == 64
    assert "customer:9f2c" not in json.dumps(hold["scope"])

    store = build_object_store(api_settings)
    summary = await run_retention_expiry(api_settings, store, now=future, org_id=uuid.UUID(org_id))
    assert summary[0]["held"] == 1
    assert summary[0]["destroyed_keys"] == 3
    with db_conn.cursor() as cur:
        cur.execute(
            "SELECT status, wrapped_key IS NULL FROM encryption_keys WHERE id = %s",
            (decision_row[2],),
        )
        status, unwrapped = cur.fetchone()
        assert status == "active" and unwrapped is False
        cur.execute(
            """
            SELECT count(*) FROM ledger_events
            WHERE org_id = %s AND stream_id = %s AND event_type = 'retention.expired'
            """,
            (org_id, stream),
        )
        tombstone = cur.fetchone()[0]
    envelopes = _stream_envelopes(db_conn, org_id, stream)
    assert verify_event_chain(envelopes) == []
    latest = next(env for env in envelopes if env["event_type"] == "retention.expired")
    assert latest["payload_inline"]["event_ids"] == [
        row[0] for row in rows if row[0] != decision_row[0]
    ]
    assert tombstone == 1

    # Compliance officers can create/manage holds but cannot release them.
    officer_client = client_factory()
    await _second_member(officer_client, db_conn, org_id, role="compliance_officer")
    forbidden = await officer_client.post(
        f"/v1/legal-holds/{hold['id']}/release", headers=csrf_headers(officer_client)
    )
    assert forbidden.status_code == 403

    released = await api_client.post(
        f"/v1/legal-holds/{hold['id']}/release", headers=csrf_headers(api_client)
    )
    assert released.status_code == 200, released.text
    assert released.json()["active"] is False
    assert released.json()["released_by"] == user["user"]["id"]
    repeated = await api_client.post(
        f"/v1/legal-holds/{hold['id']}/release", headers=csrf_headers(api_client)
    )
    assert repeated.status_code == 409

    listed = await api_client.get("/v1/legal-holds", params={"active": "true"})
    assert listed.status_code == 200
    assert all(item["active"] for item in listed.json()["items"])
    assert hold["id"] not in {item["id"] for item in listed.json()["items"]}

    after_release = await run_retention_expiry(
        api_settings, store, now=future, org_id=uuid.UUID(org_id)
    )
    assert after_release[0]["held"] == 0
    assert after_release[0]["destroyed_keys"] == 1
    with db_conn.cursor() as cur:
        cur.execute(
            "SELECT status, wrapped_key FROM encryption_keys WHERE id = %s",
            (decision_row[2],),
        )
        assert cur.fetchone() == ("destroyed", None)


async def test_dsar_access_two_person_bundle_and_audit(
    api_client: httpx.AsyncClient,
    client_factory: Any,
    db_conn: Any,
) -> None:
    user = await register_user(api_client)
    org_id = user["org"]["id"]
    key = await create_api_key(api_client, ["ingest"], name="dsar ingest")
    agent = f"dsar-{uuid.uuid4().hex[:8]}"
    subject = f"customer:alice-{uuid.uuid4().hex[:8]}"
    _user, decision_event_id, _stream = await _ingest_subject(
        api_client, key["key"], agent, subject_ref=subject, summary="Denied claim CLM-access"
    )

    created = await api_client.post(
        "/v1/dsar",
        json={
            "kind": "access",
            "subject_ref": subject,
            "display_ref": "Alice Example",
            "legal_basis": "GDPR Art. 15",
        },
        headers=csrf_headers(api_client),
    )
    assert created.status_code == 201, created.text
    dsar = created.json()
    assert dsar["status"] == "received"
    assert dsar["display_ref"] == "Alice Example"
    assert len(dsar["subject_ref_hash"]) == 64
    assert subject not in dsar["subject_ref_hash"]

    self_approval = await api_client.post(
        f"/v1/dsar/{dsar['id']}/approve",
        json={"legal_basis": "Self approval should fail"},
        headers=csrf_headers(api_client),
    )
    assert self_approval.status_code == 403

    approver = client_factory()
    second = await _second_member(approver, db_conn, org_id, role="admin")
    premature = await api_client.post(
        f"/v1/dsar/{dsar['id']}/execute", headers=csrf_headers(api_client)
    )
    assert premature.status_code == 409

    approved = await approver.post(
        f"/v1/dsar/{dsar['id']}/approve",
        json={"legal_basis": "GDPR Art. 15 verified identity"},
        headers=csrf_headers(approver),
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "approved"
    assert approved.json()["approved_by"] == second["user"]["id"]
    assert approved.json()["legal_basis"] == "GDPR Art. 15 verified identity"

    executed = await api_client.post(
        f"/v1/dsar/{dsar['id']}/execute", headers=csrf_headers(api_client)
    )
    assert executed.status_code == 200, executed.text
    body = executed.json()
    assert body["status"] == "completed"
    result = body["result"]
    assert result["verified"] is True
    assert result["verify_after_erasure"] is None
    assert result["event_count"] >= 1
    assert decision_event_id in result["event_ids"]
    assert result["payload_count"] >= 1
    assert result["bundle_ref"] == f"orgs/{org_id}/dsar/{dsar['id']}/access-bundle.zip"
    assert result["bundle_sha256"].startswith("sha256:")
    assert result["requested_by"] == user["user"]["id"]
    assert result["approved_by"] == second["user"]["id"]
    assert result["executed_by"] == user["user"]["id"]
    assert result["verification"]["ok"] is True

    downloaded = await api_client.get(f"/v1/dsar/{dsar['id']}/bundle")
    assert downloaded.status_code == 200, downloaded.text
    assert downloaded.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(downloaded.content)) as archive:
        names = set(archive.namelist())
        assert {
            "dsar.json",
            "verification.json",
            "events.jsonl",
            "README.txt",
            f"payloads/{decision_event_id}.plaintext.json",
        } <= names
        meta = json.loads(archive.read("dsar.json"))
        assert meta["kind"] == "access"
        assert meta["subject_ref_hash"] == dsar["subject_ref_hash"]
        assert decision_event_id in meta["event_ids"]
        assert meta["payload_event_ids"] == [decision_event_id]
        assert meta["unavailable_event_ids"] == []
        events = [
            json.loads(line)
            for line in archive.read("events.jsonl").decode().splitlines()
            if line.strip()
        ]
        assert any(event["event_id"] == decision_event_id for event in events)
        payload = json.loads(archive.read(f"payloads/{decision_event_id}.plaintext.json"))
        assert payload["decision"]["summary"] == "Denied claim CLM-access"
        verification = json.loads(archive.read("verification.json"))
        assert verification["ok"] is True

    listed = await api_client.get("/v1/dsar")
    assert listed.status_code == 200
    assert any(item["id"] == dsar["id"] for item in listed.json()["items"])
    fetched = await api_client.get(f"/v1/dsar/{dsar['id']}")
    assert fetched.status_code == 200
    assert fetched.json()["status"] == "completed"

    access_actions = [
        env["payload_inline"]["action"] for env in _stream_envelopes(db_conn, org_id, "access")
    ]
    assert "dsar.created" in access_actions
    assert "dsar.payloads_revealed" in access_actions
    assert "dsar.bundle_downloaded" in access_actions
    governance_events = [
        env["event_type"] for env in _stream_envelopes(db_conn, org_id, "governance")
    ]
    assert "dsar.created" in governance_events
    assert "dsar.approved" in governance_events
    assert "dsar.executed" in governance_events


async def test_dsar_erasure_hold_conflict_verify_and_restore_replay(
    api_client: httpx.AsyncClient,
    client_factory: Any,
    api_settings,
    db_conn: Any,
    tmp_path: Path,
) -> None:
    user = await register_user(api_client)
    org_id = user["org"]["id"]
    project_id = _project_id(db_conn, org_id)
    key = await create_api_key(api_client, ["ingest"], name="erasure ingest")
    agent = f"erase-{uuid.uuid4().hex[:8]}"
    stream = f"agent:{agent}:production"
    subject_a = f"customer:erase-a-{uuid.uuid4().hex[:8]}"
    _u, event_a, _s = await _ingest_subject(
        api_client, key["key"], agent, subject_ref=subject_a, summary="Erase subject A"
    )

    approver = client_factory()
    _second = await _second_member(approver, db_conn, org_id, role="admin")

    created = await api_client.post(
        "/v1/dsar",
        json={
            "kind": "erasure",
            "subject_ref": subject_a,
            "display_ref": "Subject A",
            "legal_basis": "GDPR Art. 17",
        },
        headers=csrf_headers(api_client),
    )
    assert created.status_code == 201, created.text
    dsar_id = created.json()["id"]
    own = await api_client.post(f"/v1/dsar/{dsar_id}/approve", headers=csrf_headers(api_client))
    assert own.status_code == 403
    approved = await approver.post(f"/v1/dsar/{dsar_id}/approve", headers=csrf_headers(approver))
    assert approved.status_code == 200, approved.text
    executed = await approver.post(f"/v1/dsar/{dsar_id}/execute", headers=csrf_headers(approver))
    assert executed.status_code == 200, executed.text
    erasure = executed.json()
    assert erasure["status"] == "completed"
    result = erasure["result"]
    assert result["verified"] is True
    assert result["destroyed_count"] == 1
    assert result["destroyed_event_ids"] == [event_a]
    assert result["held_items"] == []
    assert len(result["destroyed_keys"]) == 1
    destroyed_key = result["destroyed_keys"][0]
    assert destroyed_key["event_id"] == event_a
    assert destroyed_key["stream_id"] == stream
    assert destroyed_key["key_id"] == result["key_ids"][0]
    assert result["tombstones"] and result["tombstones"][0]["event_ids"] == [event_a]
    assert result["verify_after_erasure"]["ok"] is True
    assert result["verify_after_erasure"]["destroyed_keys_checked"] == 1
    assert result["verify_after_erasure"]["destroyed_keys_unreadable"] is True
    assert result["legal_basis"] == "GDPR Art. 17"
    assert result["approved_by"] == _second["user"]["id"]
    key_id = destroyed_key["key_id"]

    with db_conn.cursor() as cur:
        cur.execute(
            "SELECT status, wrapped_key, destroy_reason FROM encryption_keys WHERE id = %s",
            (key_id,),
        )
        assert cur.fetchone() == ("destroyed", None, "dsar_erasure")
        cur.execute(
            """
            SELECT reason, event_id, stream_id, tombstone_event_id
            FROM key_destroyed_audit WHERE org_id = %s AND key_id = %s
            """,
            (org_id, key_id),
        )
        audit = cur.fetchone()
        assert audit[0] == "dsar_erasure" and audit[1] == event_a and audit[3]

    envelopes = _stream_envelopes(db_conn, org_id, stream)
    assert verify_event_chain(envelopes) == []
    tombstone = next(env for env in envelopes if env["event_type"] == "data.erased")
    inline = tombstone["payload_inline"]
    assert inline["subject_ref_hash"] == erasure["subject_ref_hash"]
    assert inline["dsar_id"] == dsar_id
    assert inline["legal_basis"] == "GDPR Art. 17"
    assert inline["approved_by"] == _second["user"]["id"]
    assert inline["executed_by"] == _second["user"]["id"]
    assert inline["events"][0]["event_id"] == event_a
    assert inline["events"][0]["key_id"] == key_id

    # Access after erasure still returns metadata but marks the payload unavailable.
    access_created = await api_client.post(
        "/v1/dsar",
        json={"kind": "access", "subject_ref": subject_a, "legal_basis": "GDPR Art. 15"},
        headers=csrf_headers(api_client),
    )
    assert access_created.status_code == 201
    access_id = access_created.json()["id"]
    assert (
        await approver.post(f"/v1/dsar/{access_id}/approve", headers=csrf_headers(approver))
    ).status_code == 200
    access_exec = await approver.post(
        f"/v1/dsar/{access_id}/execute", headers=csrf_headers(approver)
    )
    assert access_exec.status_code == 200, access_exec.text
    access_result = access_exec.json()["result"]
    assert access_result["event_count"] == 1
    assert access_result["payload_count"] == 0
    assert access_result["unavailable_event_ids"] == [event_a]

    # Export still verifies; the erased payload is covered by the tombstone.
    export = await api_client.post(
        "/v1/exports",
        json={
            "kind": "evidence_bundle",
            "stream_ids": [stream],
            "include_payloads": "redacted",
        },
        headers=csrf_headers(api_client),
    )
    assert export.status_code == 201, export.text
    download = await api_client.get(f"/v1/exports/{export.json()['id']}/download")
    assert download.status_code == 200
    bundle = _extract_export(download.content, tmp_path)
    report = verify_bundle(bundle, _trust_from_bundle(bundle))
    assert report.ok, report.errors
    assert event_a in report.tombstones

    # Restore drill: an old backup resurrects the wrapped key row; replay destroys it.
    with db_conn.cursor() as cur:
        cur.execute(
            "ALTER TABLE encryption_keys DISABLE TRIGGER encryption_keys_guard_update_delete"
        )
        cur.execute(
            """
            UPDATE encryption_keys
            SET wrapped_key = '\\x00112233'::bytea, status = 'active',
                destroyed_at = NULL, destroy_reason = NULL
            WHERE id = %s
            """,
            (key_id,),
        )
        cur.execute(
            "ALTER TABLE encryption_keys ENABLE TRIGGER encryption_keys_guard_update_delete"
        )
    db_conn.commit()
    with db_conn.cursor() as cur:
        cur.execute(
            "SELECT status, wrapped_key IS NOT NULL FROM encryption_keys WHERE id = %s",
            (key_id,),
        )
        assert cur.fetchone() == ("active", True)
        cur.execute(
            "SELECT destroyed_at, reason FROM key_destroyed_audit WHERE key_id = %s", (key_id,)
        )
        audit_destroyed_at, audit_reason = cur.fetchone()

    async with tenant_connection(api_settings, org_id=uuid.UUID(org_id)) as conn:
        replay = await replay_key_destructions(conn, org_id=uuid.UUID(org_id))
    assert replay["audit_rows"] >= 1
    assert replay["keys_destroyed"] == 1
    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT status, wrapped_key, destroy_reason, destroyed_at
            FROM encryption_keys WHERE id = %s
            """,
            (key_id,),
        )
        status, wrapped, reason, destroyed_at = cur.fetchone()
    assert status == "destroyed"
    assert wrapped is None
    assert reason == audit_reason == "dsar_erasure"
    assert destroyed_at == audit_destroyed_at

    # Legal hold scoped by subject blocks a second subject's erasure.
    subject_b = f"customer:erase-b-{uuid.uuid4().hex[:8]}"
    _u, event_b, _s = await _ingest_subject(
        api_client, key["key"], agent, subject_ref=subject_b, summary="Held subject B"
    )
    hold_response = await api_client.post(
        "/v1/legal-holds",
        json={
            "project_id": project_id,
            "reason": "Regulatory investigation hold",
            "subject_ref": subject_b,
        },
        headers=csrf_headers(api_client),
    )
    assert hold_response.status_code == 201, hold_response.text
    hold_id = hold_response.json()["id"]

    dsar_b = await api_client.post(
        "/v1/dsar",
        json={
            "kind": "erasure",
            "subject_ref": subject_b,
            "legal_basis": "GDPR Art. 17",
        },
        headers=csrf_headers(api_client),
    )
    assert dsar_b.status_code == 201, dsar_b.text
    dsar_b_id = dsar_b.json()["id"]
    assert (
        await approver.post(f"/v1/dsar/{dsar_b_id}/approve", headers=csrf_headers(approver))
    ).status_code == 200
    held_exec = await approver.post(f"/v1/dsar/{dsar_b_id}/execute", headers=csrf_headers(approver))
    assert held_exec.status_code == 200, held_exec.text
    held_body = held_exec.json()
    assert held_body["status"] == "partially_completed"
    held_result = held_body["result"]
    assert held_result["destroyed_count"] == 0
    assert held_result["held_items"]
    assert held_result["held_items"][0]["event_id"] == event_b
    assert held_result["held_items"][0]["hold_id"] == hold_id
    assert held_result["held_items"][0]["hold_reason"] == "Regulatory investigation hold"
    assert held_result["verify_after_erasure"]["ok"] is True
    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT k.status FROM encryption_keys k
            JOIN ledger_events e ON e.key_id = k.id
            WHERE e.event_id = %s
            """,
            (event_b,),
        )
        assert cur.fetchone()[0] == "active"

    assert (
        await api_client.post(
            f"/v1/legal-holds/{hold_id}/release", headers=csrf_headers(api_client)
        )
    ).status_code == 200
    dsar_b2 = await api_client.post(
        "/v1/dsar",
        json={"kind": "erasure", "subject_ref": subject_b, "legal_basis": "GDPR Art. 17"},
        headers=csrf_headers(api_client),
    )
    assert dsar_b2.status_code == 201
    b2_id = dsar_b2.json()["id"]
    assert (
        await approver.post(f"/v1/dsar/{b2_id}/approve", headers=csrf_headers(approver))
    ).status_code == 200
    b2_exec = await approver.post(f"/v1/dsar/{b2_id}/execute", headers=csrf_headers(approver))
    assert b2_exec.status_code == 200, b2_exec.text
    assert b2_exec.json()["status"] == "completed"
    assert b2_exec.json()["result"]["destroyed_event_ids"] == [event_b]


async def test_lifecycle_rbac_and_tenant_isolation(
    api_client: httpx.AsyncClient,
    client_factory: Any,
    db_conn: Any,
) -> None:
    user = await register_user(api_client)
    org_id = user["org"]["id"]
    project_id = _project_id(db_conn, org_id)
    key = await create_api_key(api_client, ["ingest"], name="rbac ingest")
    agent = f"rbac-{uuid.uuid4().hex[:8]}"
    subject = f"customer:rbac-{uuid.uuid4().hex[:8]}"
    await _ingest_subject(api_client, key["key"], agent, subject_ref=subject)

    viewer = client_factory()
    await _second_member(viewer, db_conn, org_id, role="viewer")
    assert (await viewer.get("/v1/dsar")).status_code == 200
    assert (await viewer.get("/v1/legal-holds")).status_code == 200
    assert (await viewer.get("/v1/retention-policies")).status_code == 200
    assert (
        await viewer.post(
            "/v1/retention-policies",
            json={"project_id": project_id, "retention_days": 365},
            headers=csrf_headers(viewer),
        )
    ).status_code == 403
    assert (
        await viewer.post(
            "/v1/legal-holds",
            json={"project_id": project_id, "reason": "Forbidden hold"},
            headers=csrf_headers(viewer),
        )
    ).status_code == 403
    assert (
        await viewer.post(
            "/v1/dsar",
            json={"kind": "access", "subject_ref": subject},
            headers=csrf_headers(viewer),
        )
    ).status_code == 403

    officer = client_factory()
    await _second_member(officer, db_conn, org_id, role="compliance_officer")
    officer_policy = await officer.post(
        "/v1/retention-policies",
        json={
            "project_id": project_id,
            "data_class": "default",
            "retention_days": 365,
            "legal_basis": "Policy by compliance officer",
        },
        headers=csrf_headers(officer),
    )
    assert officer_policy.status_code == 201, officer_policy.text

    created = await officer.post(
        "/v1/dsar",
        json={"kind": "access", "subject_ref": subject},
        headers=csrf_headers(officer),
    )
    assert created.status_code == 201, created.text
    dsar_id = created.json()["id"]
    # Compliance officer cannot approve (Owner/Admin only).
    assert (
        await officer.post(f"/v1/dsar/{dsar_id}/approve", headers=csrf_headers(officer))
    ).status_code == 403

    # API keys: write can create records, payload:reveal can execute; read cannot.
    limited = await create_api_key(api_client, ["read"], name="read only")
    limited_client = client_factory()
    limited_client.headers["Authorization"] = f"Bearer {limited['key']}"
    assert (await limited_client.get("/v1/dsar")).status_code == 200
    assert (
        await limited_client.post("/v1/dsar", json={"kind": "access", "subject_ref": subject})
    ).status_code == 403
    reveal_key = await create_api_key(api_client, ["write", "payload:reveal"], name="dsar executor")
    reveal_client = client_factory()
    reveal_client.headers["Authorization"] = f"Bearer {reveal_key['key']}"
    write_key = await create_api_key(api_client, ["write"], name="lifecycle writer")
    write_client = client_factory()
    write_client.headers["Authorization"] = f"Bearer {write_key['key']}"
    key_dsar = await write_client.post("/v1/dsar", json={"kind": "access", "subject_ref": subject})
    assert key_dsar.status_code == 201, key_dsar.text
    # The key was created by the owner, so requested_by is the owner; a second admin approves.
    admin = client_factory()
    await _second_member(admin, db_conn, org_id, role="admin")
    approved = await admin.post(
        f"/v1/dsar/{key_dsar.json()['id']}/approve", headers=csrf_headers(admin)
    )
    assert approved.status_code == 200, approved.text
    assert (await write_client.post(f"/v1/dsar/{key_dsar.json()['id']}/execute")).status_code == 403
    executed = await reveal_client.post(f"/v1/dsar/{key_dsar.json()['id']}/execute")
    assert executed.status_code == 200, executed.text
    assert executed.json()["status"] == "completed"
    assert (await reveal_client.get(f"/v1/dsar/{key_dsar.json()['id']}/bundle")).status_code == 200

    # Cross-tenant access is a 404.
    outsider = client_factory()
    await register_user(outsider)
    assert (await outsider.get(f"/v1/dsar/{dsar_id}")).status_code == 404
    assert (await outsider.get(f"/v1/dsar/{dsar_id}/bundle")).status_code == 404
    assert (
        await outsider.post(f"/v1/dsar/{dsar_id}/approve", headers=csrf_headers(outsider))
    ).status_code == 404
    assert (await outsider.get("/v1/dsar")).json()["items"] == []
    assert (await outsider.get("/v1/legal-holds")).json()["items"] == []
    assert (await outsider.get("/v1/retention-policies")).json()["items"] == []
    assert (
        await outsider.post(
            "/v1/retention-policies",
            json={"project_id": project_id, "retention_days": 365},
            headers=csrf_headers(outsider),
        )
    ).status_code == 404
