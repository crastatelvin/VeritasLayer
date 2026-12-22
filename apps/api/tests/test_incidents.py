"""Incidents: Art. 73 clocks, timeline/ledger transitions, links and packet export."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from veritas_api.incidents.clocks import (
    CLOCK_DURATIONS,
    deadline_for,
    default_clock_for_severity,
    remaining,
)
from veritas_verify.canonical import canonicalize, sha256_bytes
from veritas_verify.events import verify_event_chain

from .helpers import (
    PASSWORD,
    create_api_key,
    csrf_headers,
    ingest,
    ingest_body,
    register_user,
)


def test_art73_clock_durations_and_labels() -> None:
    assert CLOCK_DURATIONS["general"] == timedelta(days=15)
    assert CLOCK_DURATIONS["death"] == timedelta(days=10)
    assert CLOCK_DURATIONS["widespread"] == timedelta(days=2)
    assert default_clock_for_severity("critical") == "widespread"
    assert default_clock_for_severity("high") == "death"
    assert default_clock_for_severity("medium") == "general"


def test_art73_deadline_is_utc_exact_across_timezones_and_dst() -> None:
    awareness = datetime(2026, 3, 8, 23, 59, 59, 999999, tzinfo=timezone(timedelta(hours=-5)))
    expected = datetime(2026, 3, 11, 4, 59, 59, 999999, tzinfo=UTC)

    # Same instant written with an offset, as UTC and in IST all give one deadline.
    assert deadline_for(awareness, "widespread") == expected
    assert deadline_for(awareness.astimezone(UTC), "widespread") == expected
    assert deadline_for(awareness.astimezone(ZoneInfo("Asia/Kolkata")), "widespread") == expected

    # US spring-forward happens on 2026-03-08: the deadline is exactly 48 hours,
    # not two wall-clock days (which would be 47 hours across the DST jump).
    before_dst = datetime(2026, 3, 7, 12, 0, tzinfo=ZoneInfo("America/New_York"))
    deadline = deadline_for(before_dst, "widespread")
    assert deadline is not None
    assert deadline - before_dst.astimezone(UTC) == timedelta(hours=48)
    assert deadline.astimezone(ZoneInfo("America/New_York")).hour == 13

    # Year boundary and no-clock/awareness edge cases.
    assert deadline_for(datetime(2026, 12, 31, 23, 30, tzinfo=UTC), "widespread") == datetime(
        2027, 1, 2, 23, 30, tzinfo=UTC
    )
    assert deadline_for(None, "general") is None
    assert deadline_for(awareness, "none") is None
    try:
        deadline_for(awareness, "bogus")
    except ValueError:
        pass
    else:  # pragma: no cover
        raise AssertionError("unknown clock must raise")

    # Remaining time is negative when overdue.
    now = datetime(2026, 1, 1, tzinfo=UTC)
    assert remaining(now + timedelta(days=1), now) == timedelta(days=1)
    assert remaining(now - timedelta(hours=1), now) == timedelta(hours=-1)
    assert remaining(None, now) is None


async def _create_incident(client: httpx.AsyncClient, **overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "title": "Model produced unsafe refund advice",
        "description": "Synthetic incident for tests.",
        "severity": "high",
        "reportable": True,
        "awareness_at": "2026-12-20T10:00:00Z",
    }
    body.update(overrides)
    response = await client.post("/v1/incidents", json=body, headers=csrf_headers(client))
    assert response.status_code == 201, response.text
    return response.json()


def _governance_envelopes(db_conn: Any, org_id: str) -> list[dict[str, Any]]:
    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT envelope FROM ledger_events
            WHERE org_id = %s AND stream_id = 'governance' ORDER BY seq
            """,
            (org_id,),
        )
        return [row[0] for row in cur.fetchall()]


async def test_incident_lifecycle_timeline_links_and_export(
    api_client: httpx.AsyncClient, db_conn: Any
) -> None:
    user = await register_user(api_client)
    org_id = user["org"]["id"]
    created = await _create_incident(api_client)
    incident_id = created["id"]
    assert created["status"] == "open"
    assert created["clock_kind"] == "death"
    assert created["deadline_at"] == "2026-12-30T10:00:00.000Z"
    assert [event["kind"] for event in created["events"]] == ["created"]

    # Severity change recalculates the suggested clock and deadline.
    updated = await api_client.patch(
        f"/v1/incidents/{incident_id}",
        json={"severity": "critical", "status": "investigating"},
        headers=csrf_headers(api_client),
    )
    assert updated.status_code == 200, updated.text
    body = updated.json()
    assert body["severity"] == "critical"
    assert body["status"] == "investigating"
    assert body["clock_kind"] == "widespread"
    assert body["deadline_at"] == "2026-12-22T10:00:00.000Z"
    kinds = [event["kind"] for event in body["events"]]
    assert kinds == ["created", "status_changed", "severity_changed", "clock_changed"]

    comment = await api_client.post(
        f"/v1/incidents/{incident_id}/comments",
        json={"body": "Mitigation deployed; monitoring the refund agent."},
        headers=csrf_headers(api_client),
    )
    assert comment.status_code == 200, comment.text
    comment_event = comment.json()["events"][-1]
    assert comment_event["kind"] == "comment"
    assert comment_event["payload"]["body"].startswith("Mitigation deployed")

    # Link and unlink a real decision.
    key = await create_api_key(api_client, ["ingest"], name="incident ingest")
    assert (await ingest(api_client, key["key"], ingest_body("incident-agent"))).status_code == 201
    with db_conn.cursor() as cur:
        cur.execute("SELECT decision_id FROM decisions WHERE org_id = %s", (org_id,))
        decision_id = cur.fetchone()[0]
    db_conn.commit()
    linked = await api_client.post(
        f"/v1/incidents/{incident_id}/links",
        json={"decision_id": decision_id},
        headers=csrf_headers(api_client),
    )
    assert linked.status_code == 200, linked.text
    assert [link["decision_id"] for link in linked.json()["links"]] == [decision_id]
    unknown_link = await api_client.post(
        f"/v1/incidents/{incident_id}/links",
        json={"decision_id": "dec_missing"},
        headers=csrf_headers(api_client),
    )
    assert unknown_link.status_code == 404

    packet = await api_client.post(
        f"/v1/incidents/{incident_id}/export", headers=csrf_headers(api_client)
    )
    assert packet.status_code == 200, packet.text
    document = packet.json()
    assert document["schema"] == "veritaslayer.incident_packet.v1"
    manifest = document.pop("manifest_hash")
    assert manifest == f"sha256:{sha256_bytes(canonicalize(document)).hex()}"
    assert document["incident"]["id"] == incident_id
    assert [decision["decision_id"] for decision in document["linked_decisions"]] == [decision_id]

    unlinked = await api_client.delete(
        f"/v1/incidents/{incident_id}/links/{decision_id}", headers=csrf_headers(api_client)
    )
    assert unlinked.status_code == 204
    unlink_again = await api_client.delete(
        f"/v1/incidents/{incident_id}/links/{decision_id}", headers=csrf_headers(api_client)
    )
    assert unlink_again.status_code == 404

    detail = await api_client.get(f"/v1/incidents/{incident_id}")
    assert detail.status_code == 200
    final_kinds = [event["kind"] for event in detail.json()["events"]]
    assert final_kinds[-4:] == ["comment", "decision_linked", "exported", "decision_unlinked"]

    envelopes = _governance_envelopes(db_conn, org_id)
    assert verify_event_chain(envelopes) == []
    event_types = [envelope["event_type"] for envelope in envelopes]
    for expected in (
        "incident.created",
        "incident.severity_changed",
        "incident.clock_changed",
        "incident.status_changed",
        "incident.commented",
        "incident.decision_linked",
        "incident.exported",
        "incident.decision_unlinked",
    ):
        assert expected in event_types, expected
    commented = next(e for e in envelopes if e["event_type"] == "incident.commented")
    assert "body" not in commented["payload_inline"]
    assert commented["payload_inline"]["body_hash"].startswith("sha256:")

    listed = await api_client.get("/v1/incidents", params={"severity": "critical"})
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()["items"]] == [incident_id]
    page_one = await api_client.get("/v1/incidents", params={"limit": 1})
    assert page_one.json()["next_cursor"] is None


async def test_incident_permissions_and_tenant_isolation(
    api_client: httpx.AsyncClient, client_factory: Any, db_conn: Any
) -> None:
    owner = await register_user(api_client)
    org_id = owner["org"]["id"]
    created = await _create_incident(api_client, severity="medium")

    other = client_factory()
    await register_user(other)
    assert (await other.get(f"/v1/incidents/{created['id']}")).status_code == 404
    assert (await other.get("/v1/incidents")).json()["items"] == []
    cross_update = await other.patch(
        f"/v1/incidents/{created['id']}",
        json={"status": "closed"},
        headers=csrf_headers(other),
    )
    assert cross_update.status_code == 404

    auditor_client = client_factory()
    auditor = await register_user(auditor_client)
    with db_conn.cursor() as cur:
        cur.execute(
            "INSERT INTO org_memberships (org_id, user_id, role) VALUES (%s, %s, 'auditor')",
            (org_id, auditor["user"]["id"]),
        )
    db_conn.commit()
    login = await auditor_client.post(
        "/v1/auth/login",
        json={
            "email": auditor["user"]["email"],
            "password": PASSWORD,
            "org_id": org_id,
        },
    )
    assert login.status_code == 200, login.text
    assert (await auditor_client.get("/v1/incidents")).status_code == 200
    forbidden = await auditor_client.patch(
        f"/v1/incidents/{created['id']}",
        json={"status": "closed"},
        headers=csrf_headers(auditor_client),
    )
    assert forbidden.status_code == 403
