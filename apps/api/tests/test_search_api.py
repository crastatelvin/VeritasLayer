"""Full-text search over redacted projections: RLS, filters and pagination."""

from __future__ import annotations

import uuid

import httpx

from .helpers import create_api_key, ingest_body, register_user
from .helpers import ingest as _ingest


async def _ingest_decision(
    api_client: httpx.AsyncClient, key: str, agent: str, *, summary: str
) -> dict:
    body = ingest_body(agent, decision_summary=summary)
    response = await _ingest(api_client, key, body)
    assert response.status_code == 201, response.text
    return response.json()


async def test_search_finds_redacted_projection_but_not_raw_pii(
    api_client: httpx.AsyncClient,
) -> None:
    await register_user(api_client)
    key = await create_api_key(api_client, ["ingest"], name="search ingest")
    token = f"zq{uuid.uuid4().hex[:12]}"
    agent = f"search-agent-{uuid.uuid4().hex[:8]}"
    await _ingest_decision(
        api_client,
        key["key"],
        agent,
        summary=f"Denied claim {token} for alice@example.com",
    )

    found = await api_client.get("/v1/search", params={"q": token})
    assert found.status_code == 200, found.text
    body = found.json()
    assert body["query"] == token
    assert len(body["items"]) == 1
    item = body["items"][0]
    assert item["kind"] == "decision"
    assert item["id"].startswith("dec_")
    assert token in item["title"]
    assert item["href"].startswith("/decisions/")
    assert token in item["snippet"]

    # The summary is redacted before storage, so the raw email is not searchable.
    pii = await api_client.get("/v1/search", params={"q": "alice@example.com"})
    assert pii.status_code == 200
    assert pii.json()["items"] == []
    redacted = await api_client.get("/v1/search", params={"q": "REDACTED"})
    assert any(entry["id"] == item["id"] for entry in redacted.json()["items"])

    # Agent names are a separate result kind.
    agents = await api_client.get("/v1/search", params={"q": agent, "kind": "agent"})
    assert agents.status_code == 200
    assert [entry["kind"] for entry in agents.json()["items"]] == ["agent"]
    assert agents.json()["items"][0]["title"] == agent
    every_kind = await api_client.get("/v1/search", params={"q": agent})
    assert "agent" in {entry["kind"] for entry in every_kind.json()["items"]}


async def test_search_respects_tenant_and_project_scope(
    api_client: httpx.AsyncClient, client_factory
) -> None:
    await register_user(api_client)
    key = await create_api_key(api_client, ["ingest"], name="scope ingest")
    token = f"zq{uuid.uuid4().hex[:12]}"
    agent = f"scope-agent-{uuid.uuid4().hex[:8]}"
    await _ingest_decision(api_client, key["key"], agent, summary=f"Scoped decision {token}")

    decisions = (await api_client.get("/v1/decisions")).json()["items"]
    project_id = decisions[0]["project_id"]
    own = await api_client.get("/v1/search", params={"q": token, "project_id": project_id})
    assert len(own.json()["items"]) == 1
    other_project = await api_client.get(
        "/v1/search", params={"q": token, "project_id": str(uuid.uuid4())}
    )
    assert other_project.status_code == 200
    assert other_project.json()["items"] == []

    outsider = client_factory()
    await register_user(outsider)
    leaked = await outsider.get("/v1/search", params={"q": token})
    assert leaked.status_code == 200
    assert leaked.json()["items"] == []


async def test_search_validates_and_paginates(api_client: httpx.AsyncClient) -> None:
    await register_user(api_client)
    key = await create_api_key(api_client, ["ingest"], name="page ingest")
    token = f"zq{uuid.uuid4().hex[:12]}"
    agent = f"page-agent-{uuid.uuid4().hex[:8]}"
    for _ in range(3):
        await _ingest_decision(api_client, key["key"], agent, summary=f"Paginated {token}")

    first = await api_client.get("/v1/search", params={"q": token, "limit": 2})
    assert first.status_code == 200
    assert len(first.json()["items"]) == 2
    cursor = first.json()["next_cursor"]
    assert cursor
    second = await api_client.get("/v1/search", params={"q": token, "limit": 2, "cursor": cursor})
    assert len(second.json()["items"]) == 1
    assert second.json()["next_cursor"] is None
    seen = {item["id"] for item in first.json()["items"] + second.json()["items"]}
    assert len(seen) == 3

    assert (await api_client.get("/v1/search")).status_code == 422
    assert (await api_client.get("/v1/search", params={"q": ""})).status_code == 422
    assert (
        await api_client.get("/v1/search", params={"q": token, "cursor": "nope"})
    ).status_code == 422
    naive = await api_client.get(
        "/v1/search", params={"q": token, "from_time": "2026-01-01T00:00:00"}
    )
    assert naive.status_code == 422
    future = await api_client.get(
        "/v1/search", params={"q": token, "from_time": "2099-01-01T00:00:00Z"}
    )
    assert future.status_code == 200
    assert future.json()["items"] == []
