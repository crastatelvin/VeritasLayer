"""SSE live tail helpers: replay cursor, frame shape and tenant isolation."""

from __future__ import annotations

import json
import uuid

import httpx

from veritas_api.db import tenant_connection
from veritas_api.stream.service import (
    REPLAY_LIMIT,
    event_frame,
    fetch_after,
    frame_category,
)

from .helpers import create_api_key, ingest_body, register_user
from .helpers import ingest as _ingest


async def test_stream_replays_from_cursor_without_gaps_or_duplicates(
    api_client: httpx.AsyncClient, api_settings, client_factory
) -> None:
    user = await register_user(api_client)
    org_id = uuid.UUID(user["org"]["id"])
    key = await create_api_key(api_client, ["ingest"], name="stream ingest")
    agent = f"stream-{uuid.uuid4().hex[:8]}"
    body = ingest_body(agent)
    response = await _ingest(api_client, key["key"], body)
    assert response.status_code == 201, response.text
    project_id = None

    async with tenant_connection(api_settings, org_id=org_id) as conn:
        rows = await fetch_after(conn, org_id, project_id=project_id, after=0)
        assert rows
        seqs = [int(row["global_seq"]) for row in rows]
        assert seqs == sorted(seqs)
        assert len(set(seqs)) == len(seqs)

        first_page = await fetch_after(conn, org_id, project_id=project_id, after=0, limit=2)
        assert len(first_page) == 2
        cursor = int(first_page[-1]["global_seq"])
        second_page = await fetch_after(conn, org_id, project_id=project_id, after=cursor)
        assert second_page
        assert min(int(row["global_seq"]) for row in second_page) > cursor
        assert not ({int(row["global_seq"]) for row in second_page} & {seqs[0], seqs[1]})

        head = seqs[-1]
        assert await fetch_after(conn, org_id, project_id=project_id, after=head) == []

        # Project filter: another project id sees nothing.
        other = await fetch_after(conn, org_id, project_id=uuid.uuid4(), after=0)
        assert other == []

    outsider = client_factory()
    await register_user(outsider)
    other_org = uuid.UUID((await outsider.get("/v1/auth/me")).json()["org"]["id"])
    async with tenant_connection(api_settings, org_id=other_org) as conn:
        outsider_rows = await fetch_after(conn, other_org, project_id=None, after=0)
    assert not ({row["event_id"] for row in outsider_rows} & {row["event_id"] for row in rows})


async def test_stream_frames_carry_redacted_metadata_only(
    api_client: httpx.AsyncClient, api_settings
) -> None:
    user = await register_user(api_client)
    org_id = uuid.UUID(user["org"]["id"])
    key = await create_api_key(api_client, ["ingest"], name="frame ingest")
    agent = f"frame-{uuid.uuid4().hex[:8]}"
    response = await _ingest(api_client, key["key"], ingest_body(agent))
    assert response.status_code == 201

    async with tenant_connection(api_settings, org_id=org_id) as conn:
        rows = await fetch_after(conn, org_id, project_id=None, after=0, limit=REPLAY_LIMIT)
    decision_row = next(row for row in rows if row["event_type"] == "decision.recorded")
    frame = event_frame(decision_row)
    lines = frame.splitlines()
    assert lines[0] == f"id: {decision_row['global_seq']}"
    assert lines[1] == "event: decision"
    data = json.loads(lines[2].removeprefix("data: "))
    assert data["event_id"] == decision_row["event_id"]
    assert data["event_type"] == "decision.recorded"
    assert data["decision"]["type"] == "claim_denial"
    assert data["decision"]["id"].startswith("dec_")
    # The stored summary is redacted; raw payload/rationale text is never streamed.
    assert "rationale" not in json.dumps(data)
    assert "sk-" not in json.dumps(data)

    assert frame_category("decision.recorded") == "decision"
    assert frame_category("access.logged") == "access"
    assert frame_category("retention.expired") == "retention"
    assert frame_category("something.unknown") == "ledger"
