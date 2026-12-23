"""Signed webhooks: CRUD, SSRF protection, delivery signing and retries."""

from __future__ import annotations

import uuid
from typing import Any

import httpx
import pytest

from veritas_api.errors import ValidationFailed
from veritas_api.services import build_key_provider
from veritas_api.webhooks.security import sign_payload, validate_webhook_url, verify_signature
from veritas_api.webhooks.service import (
    WEBHOOK_DELIVER,
    WebhookDeliveryError,
    webhook_deliver_handler,
)

from .helpers import (
    PASSWORD,
    create_api_key,
    csrf_headers,
    ingest_body,
    register_user,
)
from .helpers import ingest as _ingest


async def _second_member(
    other_client: httpx.AsyncClient, db_conn: Any, org_id: str, *, role: str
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


async def _create_webhook(
    api_client: httpx.AsyncClient,
    *,
    url: str = "http://localhost:9911/hook",
    events: list[str] | None = None,
) -> dict[str, Any]:
    response = await api_client.post(
        "/v1/webhooks",
        json={"url": url, "events": events if events is not None else ["webhook.test"]},
        headers=csrf_headers(api_client),
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _queue_test_delivery(api_client: httpx.AsyncClient, webhook_id: str) -> dict[str, Any]:
    response = await api_client.post(
        f"/v1/webhooks/{webhook_id}/test", headers=csrf_headers(api_client)
    )
    assert response.status_code == 202, response.text
    return response.json()


def _mock_client_factory(responses: list[httpx.Response], captured: list[httpx.Request]) -> Any:
    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return responses.pop(0)

    def factory() -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(handler))

    return factory


async def test_webhook_crud_test_delivery_and_tenant_isolation(
    api_client: httpx.AsyncClient, client_factory: Any, db_conn: Any
) -> None:
    await register_user(api_client)
    created = await _create_webhook(
        api_client, events=["decision.recorded", "decision.recorded", "approval.decided"]
    )
    assert created["secret"].startswith("whsec_")
    assert created["events"] == ["approval.decided", "decision.recorded"]
    assert created["enabled"] is True
    hook_id = created["id"]

    listed = await api_client.get("/v1/webhooks")
    assert listed.status_code == 200
    item = listed.json()["items"][0]
    assert item["id"] == hook_id
    assert "secret" not in item

    updated = await api_client.patch(
        f"/v1/webhooks/{hook_id}",
        json={"enabled": False, "events": ["webhook.test"]},
        headers=csrf_headers(api_client),
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["enabled"] is False
    assert updated.json()["events"] == ["webhook.test"]

    tested = await _queue_test_delivery(api_client, hook_id)
    assert tested["delivery"]["status"] == "pending"
    assert tested["delivery"]["event_type"] == "webhook.test"
    assert tested["payload"]["kind"] == "webhook.test"
    deliveries = await api_client.get(f"/v1/webhooks/{hook_id}/deliveries")
    assert deliveries.status_code == 200
    assert [row["id"] for row in deliveries.json()["items"]] == [tested["delivery"]["id"]]

    deleted = await api_client.delete(f"/v1/webhooks/{hook_id}", headers=csrf_headers(api_client))
    assert deleted.status_code == 204
    assert (await api_client.get("/v1/webhooks")).json()["items"] == []
    missing = await api_client.patch(
        f"/v1/webhooks/{hook_id}", json={"enabled": True}, headers=csrf_headers(api_client)
    )
    assert missing.status_code == 404

    outsider = client_factory()
    await register_user(outsider)
    assert (await outsider.get("/v1/webhooks")).json()["items"] == []
    other = await outsider.post(
        "/v1/webhooks",
        json={"url": "http://localhost:9912/hook"},
        headers=csrf_headers(outsider),
    )
    assert other.status_code == 201
    assert (await api_client.get("/v1/webhooks")).json()["items"] == []
    assert (
        await api_client.get(f"/v1/webhooks/{other.json()['id']}/deliveries")
    ).status_code == 404


async def test_webhook_urls_are_ssrf_validated(api_client: httpx.AsyncClient) -> None:
    await register_user(api_client)

    async def create(url: str) -> httpx.Response:
        return await api_client.post(
            "/v1/webhooks", json={"url": url}, headers=csrf_headers(api_client)
        )

    assert (await create("http://example.com/hook")).status_code == 422
    assert (await create("ftp://example.com/hook")).status_code == 422
    assert (await create("https://user:pass@example.com/hook")).status_code == 422
    assert (await create("https://10.0.0.5/hook")).status_code == 422
    assert (await create("https://169.254.169.254/latest/meta-data")).status_code == 422
    assert (await create("not a url")).status_code == 422
    # Localhost HTTP is allowed for development.
    allowed = await create("http://localhost:9913/hook")
    assert allowed.status_code == 201, allowed.text


async def test_webhook_url_validation_rejects_non_public_resolution() -> None:
    async def validate(url: str, address: str) -> None:
        await validate_webhook_url(
            url,
            allow_http_localhost=True,
            resolver=lambda _host, _port: [address],
        )

    blocked_addresses = ("127.0.0.1", "10.0.0.5", "169.254.169.254", "192.168.1.4")
    for blocked in (*blocked_addresses, "::1", "0.0.0.0"):  # noqa: S104 - validation input
        with pytest.raises(ValidationFailed):
            await validate("https://internal.example/hook", blocked)
    await validate("https://public.example/hook", "93.184.216.34")


async def test_ingest_enqueues_matching_webhook_deliveries(
    api_client: httpx.AsyncClient, db_conn: Any
) -> None:
    user = await register_user(api_client)
    org_id = user["org"]["id"]
    hook = await _create_webhook(api_client, events=["decision.recorded"])
    unmatched = await _create_webhook(api_client, events=["approval.decided"])
    key = await create_api_key(api_client, ["ingest"], name="webhook ingest")
    agent = f"hook-{uuid.uuid4().hex[:8]}"
    response = await _ingest(api_client, key["key"], ingest_body(agent))
    assert response.status_code == 201, response.text

    with db_conn.cursor() as cur:
        cur.execute(
            "SELECT webhook_id, event_type, payload FROM webhook_deliveries WHERE org_id = %s",
            (org_id,),
        )
        rows = cur.fetchall()
        cur.execute(
            """
            SELECT count(*) FROM jobs j
            JOIN webhook_deliveries d ON d.id = (j.payload ->> 'delivery_id')::uuid
            WHERE j.kind = %s AND j.status = 'queued' AND d.webhook_id = %s
            """,
            (WEBHOOK_DELIVER, hook["id"]),
        )
        jobs = cur.fetchone()[0]
    assert len(rows) == 1
    assert str(rows[0][0]) == hook["id"]
    assert rows[0][1] == "decision.recorded"
    assert rows[0][2]["decision"]["type"] == "claim_denial"
    assert "summary" not in rows[0][2]
    assert str(unmatched["id"]) not in {str(row[0]) for row in rows}
    assert jobs == 1


async def test_delivery_signs_payload_and_marks_delivered(
    api_client: httpx.AsyncClient, api_settings, db_conn: Any
) -> None:
    user = await register_user(api_client)
    org_id = user["org"]["id"]
    hook = await _create_webhook(api_client)
    queued = await _queue_test_delivery(api_client, hook["id"])
    captured: list[httpx.Request] = []
    factory = _mock_client_factory([httpx.Response(200, json={"ok": True})], captured)

    await webhook_deliver_handler(
        {"delivery_id": queued["delivery"]["id"], "org_id": org_id},
        settings=api_settings,
        key_provider=build_key_provider(api_settings),
        client_factory=factory,
        resolver=lambda _host, _port: ["93.184.216.34"],
    )

    assert len(captured) == 1
    request = captured[0]
    assert request.url == httpx.URL("http://localhost:9911/hook")
    assert request.headers["X-VL-Event"] == "webhook.test"
    assert request.headers["X-VL-Delivery"] == queued["delivery"]["id"]
    signature = request.headers["X-VL-Signature"]
    secret = hook["secret"].encode()
    assert verify_signature(signature, secret, request.content)
    timestamp = int(signature.split(",")[0].removeprefix("t="))
    assert not verify_signature(signature, secret, request.content, now=timestamp + 3600)

    with db_conn.cursor() as cur:
        cur.execute(
            "SELECT status, attempts, delivered_at, last_error "
            "FROM webhook_deliveries WHERE id = %s",
            (queued["delivery"]["id"],),
        )
        status, attempts, delivered_at, last_error = cur.fetchone()
    assert status == "delivered"
    assert attempts == 1
    assert delivered_at is not None
    assert last_error is None


async def test_delivery_retries_then_succeeds(
    api_client: httpx.AsyncClient, api_settings, db_conn: Any
) -> None:
    user = await register_user(api_client)
    org_id = user["org"]["id"]
    hook = await _create_webhook(api_client)
    queued = await _queue_test_delivery(api_client, hook["id"])
    delivery_id = queued["delivery"]["id"]
    captured: list[httpx.Request] = []
    factory = _mock_client_factory(
        [httpx.Response(500, text="receiver exploded"), httpx.Response(204)], captured
    )

    with pytest.raises(WebhookDeliveryError):
        await webhook_deliver_handler(
            {"delivery_id": delivery_id, "org_id": org_id},
            settings=api_settings,
            key_provider=build_key_provider(api_settings),
            client_factory=factory,
            resolver=lambda _host, _port: ["93.184.216.34"],
        )
    with db_conn.cursor() as cur:
        cur.execute(
            "SELECT status, attempts, last_error, next_attempt_at "
            "FROM webhook_deliveries WHERE id = %s",
            (delivery_id,),
        )
        status, attempts, last_error, next_attempt = cur.fetchone()
    assert status == "pending"
    assert attempts == 1
    assert "HTTP 500" in last_error
    assert next_attempt is not None

    await webhook_deliver_handler(
        {"delivery_id": delivery_id, "org_id": org_id},
        settings=api_settings,
        key_provider=build_key_provider(api_settings),
        client_factory=factory,
        resolver=lambda _host, _port: ["93.184.216.34"],
    )
    with db_conn.cursor() as cur:
        cur.execute(
            "SELECT status, attempts, last_error FROM webhook_deliveries WHERE id = %s",
            (delivery_id,),
        )
        assert cur.fetchone() == ("delivered", 2, None)
    assert len(captured) == 2


async def test_delivery_revalidates_dns_and_blocks_rebinding(
    api_client: httpx.AsyncClient, api_settings, db_conn: Any
) -> None:
    user = await register_user(api_client)
    org_id = user["org"]["id"]
    hook = await _create_webhook(api_client)
    queued = await _queue_test_delivery(api_client, hook["id"])
    with db_conn.cursor() as cur:
        cur.execute(
            "UPDATE webhooks SET url = 'https://rebind.example/hook' WHERE id = %s",
            (hook["id"],),
        )
    db_conn.commit()

    captured: list[httpx.Request] = []
    factory = _mock_client_factory([httpx.Response(200)], captured)
    with pytest.raises(WebhookDeliveryError):
        await webhook_deliver_handler(
            {"delivery_id": queued["delivery"]["id"], "org_id": org_id},
            settings=api_settings,
            key_provider=build_key_provider(api_settings),
            client_factory=factory,
            resolver=lambda _host, _port: ["169.254.169.254"],
        )
    assert captured == []
    with db_conn.cursor() as cur:
        cur.execute(
            "SELECT status, last_error FROM webhook_deliveries WHERE id = %s",
            (queued["delivery"]["id"],),
        )
        status, last_error = cur.fetchone()
    assert status == "pending"
    assert "blocked URL" in last_error


async def test_webhook_management_requires_admin_role_or_scope(
    api_client: httpx.AsyncClient, client_factory: Any, db_conn: Any
) -> None:
    user = await register_user(api_client)
    org_id = user["org"]["id"]
    viewer = client_factory()
    await _second_member(viewer, db_conn, org_id, role="viewer")
    assert (await viewer.get("/v1/webhooks")).status_code == 200
    forbidden = await viewer.post(
        "/v1/webhooks",
        json={"url": "http://localhost:9914/hook"},
        headers=csrf_headers(viewer),
    )
    assert forbidden.status_code == 403

    read_key = await create_api_key(api_client, ["read"], name="webhook read")
    reader = client_factory()
    reader.headers["Authorization"] = f"Bearer {read_key['key']}"
    assert (await reader.get("/v1/webhooks")).status_code == 200
    assert (
        await reader.post("/v1/webhooks", json={"url": "http://localhost:9915/hook"})
    ).status_code == 403

    admin_key = await create_api_key(api_client, ["admin"], name="webhook admin")
    admin = client_factory()
    admin.headers["Authorization"] = f"Bearer {admin_key['key']}"
    created = await admin.post("/v1/webhooks", json={"url": "http://localhost:9916/hook"})
    assert created.status_code == 201, created.text
    assert (await admin.delete(f"/v1/webhooks/{created.json()['id']}")).status_code == 204


def test_signature_round_trip() -> None:
    secret = b"whsec_test_secret"
    body = b'{"kind":"webhook.test"}'
    header = sign_payload(secret, timestamp=1_700_000_000, body=body)
    assert verify_signature(header, secret, body, now=1_700_000_010)
    assert not verify_signature(header, secret, body + b" ", now=1_700_000_010)
    assert not verify_signature(header, b"other", body, now=1_700_000_010)
    assert not verify_signature(header, secret, body, now=1_700_000_400)
    assert not verify_signature("v1=deadbeef", secret, body)
