"""Signed webhook subscriptions and delivery (DESIGN §9.10).

Subscriptions belong to an organization (optionally one project) and store their
signing secret encrypted with the tenant data key. Ingest enqueues one delivery per
matching event in the same transaction as the ledger write; the worker POSTs the
redacted event projection with an ``X-VL-Signature`` HMAC header, retrying with
backoff through the durable job queue. URLs are SSRF-checked at creation and again
at delivery time, and redirects are never followed.
"""

from __future__ import annotations

import secrets
import time
import uuid
from collections.abc import Callable
from typing import Any

import httpx
from psycopg.types.json import Jsonb

from veritas_verify.canonical import canonicalize

from ..crypto import decrypt_payload, encrypt_payload
from ..db import DbConnection, DbRow, execute, fetchall, fetchone, tenant_connection
from ..errors import NotFound, ValidationFailed
from ..identity.dependencies import Principal, scoped_project_id
from ..jobs.queue import enqueue
from ..ledger.access import append_access_event, default_project_id
from ..ledger.keys import get_or_create_tenant_dek
from ..log import current_request_id, get_logger
from ..metrics import WEBHOOK_DELIVERIES_TOTAL
from ..settings import Settings
from ..timeutil import isoformat_z, utcnow
from .schemas import (
    WebhookCreated,
    WebhookCreateRequest,
    WebhookDeliveryView,
    WebhookUpdateRequest,
    WebhookView,
)
from .security import resolve_host, sign_payload, validate_webhook_url

log = get_logger("webhooks")

WEBHOOK_DELIVER = "webhook.deliver"
MAX_DELIVERY_ATTEMPTS = 5
_DELIVERY_TIMEOUT_SECONDS = 10.0


class WebhookDeliveryError(RuntimeError):
    """A delivery attempt failed; the job queue retries with backoff."""


def _actor(principal: Principal) -> dict[str, str]:
    if principal.kind == "api_key":
        return {"type": "api_key", "id": str(principal.api_key_id)}
    return {"type": "user", "id": str(principal.user_id)}


def _secret_aad(org_id: uuid.UUID, webhook_id: uuid.UUID) -> bytes:
    return f"webhook-secret:{org_id}:{webhook_id}".encode()


async def _seal_secret(
    conn: DbConnection,
    key_provider: Any,
    org_id: uuid.UUID,
    webhook_id: uuid.UUID,
    secret: str,
) -> bytes:
    tenant_dek = await get_or_create_tenant_dek(conn, org_id, key_provider)
    return encrypt_payload(secret.encode(), tenant_dek, _secret_aad(org_id, webhook_id))


async def _open_secret(
    conn: DbConnection,
    key_provider: Any,
    org_id: uuid.UUID,
    webhook_id: uuid.UUID,
    sealed: bytes,
) -> bytes:
    tenant_dek = await get_or_create_tenant_dek(conn, org_id, key_provider)
    return decrypt_payload(sealed, tenant_dek, _secret_aad(org_id, webhook_id))


def _view(row: DbRow) -> WebhookView:
    return WebhookView(
        id=row["id"],
        project_id=row["project_id"],
        url=row["url"],
        events=list(row["events"] or []),
        enabled=row["enabled"],
        created_by=row["created_by"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _delivery_view(row: DbRow) -> WebhookDeliveryView:
    return WebhookDeliveryView(
        id=row["id"],
        webhook_id=row["webhook_id"],
        event_id=row["event_id"],
        event_type=row["event_type"],
        status=row["status"],
        attempts=row["attempts"],
        last_error=row["last_error"],
        next_attempt_at=row["next_attempt_at"],
        delivered_at=row["delivered_at"],
        created_at=row["created_at"],
    )


async def _log_access(conn: DbConnection, principal: Principal, action: str, resource: str) -> None:
    project_id = principal.project_id or await default_project_id(conn, principal.org_id)
    await append_access_event(
        conn,
        org_id=principal.org_id,
        project_id=project_id,
        actor=_actor(principal),
        action=action,
        resource=resource,
        request_id=current_request_id(),
    )


async def create_webhook(
    conn: DbConnection,
    settings: Settings,
    key_provider: Any,
    principal: Principal,
    payload: WebhookCreateRequest,
) -> WebhookCreated:
    await validate_webhook_url(payload.url, allow_http_localhost=settings.env != "production")
    project_id = scoped_project_id(principal, payload.project_id)
    webhook_id = uuid.uuid4()
    secret = f"whsec_{secrets.token_urlsafe(32)}"
    sealed = await _seal_secret(conn, key_provider, principal.org_id, webhook_id, secret)
    row = await fetchone(
        conn,
        """
        INSERT INTO webhooks (id, org_id, project_id, url, secret_enc, events, created_by)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        RETURNING *
        """,
        (
            webhook_id,
            principal.org_id,
            project_id,
            payload.url,
            sealed,
            payload.events,
            principal.user_id or principal.api_key_created_by,
        ),
    )
    assert row is not None
    await _log_access(conn, principal, "webhook.created", f"webhook:{webhook_id}")
    return WebhookCreated(**_view(row).model_dump(), secret=secret)


async def list_webhooks(conn: DbConnection, org_id: uuid.UUID) -> list[WebhookView]:
    rows = await fetchall(
        conn,
        "SELECT * FROM webhooks WHERE org_id = %s ORDER BY created_at DESC, id DESC",
        (org_id,),
    )
    return [_view(row) for row in rows]


async def get_webhook(conn: DbConnection, org_id: uuid.UUID, webhook_id: uuid.UUID) -> DbRow:
    row = await fetchone(
        conn,
        "SELECT * FROM webhooks WHERE org_id = %s AND id = %s",
        (org_id, webhook_id),
    )
    if row is None:
        raise NotFound("Webhook not found")
    return row


async def update_webhook(
    conn: DbConnection,
    settings: Settings,
    principal: Principal,
    webhook_id: uuid.UUID,
    payload: WebhookUpdateRequest,
) -> WebhookView:
    row = await get_webhook(conn, principal.org_id, webhook_id)
    if payload.url is not None and payload.url != row["url"]:
        await validate_webhook_url(payload.url, allow_http_localhost=settings.env != "production")
    updated = await fetchone(
        conn,
        """
        UPDATE webhooks SET
            url = COALESCE(%s, url),
            events = COALESCE(%s, events),
            enabled = COALESCE(%s, enabled),
            updated_at = now()
        WHERE org_id = %s AND id = %s
        RETURNING *
        """,
        (payload.url, payload.events, payload.enabled, principal.org_id, webhook_id),
    )
    assert updated is not None
    await _log_access(conn, principal, "webhook.updated", f"webhook:{webhook_id}")
    return _view(updated)


async def delete_webhook(conn: DbConnection, principal: Principal, webhook_id: uuid.UUID) -> None:
    deleted = await fetchone(
        conn,
        "DELETE FROM webhooks WHERE org_id = %s AND id = %s RETURNING id",
        (principal.org_id, webhook_id),
    )
    if deleted is None:
        raise NotFound("Webhook not found")
    await _log_access(conn, principal, "webhook.deleted", f"webhook:{webhook_id}")


async def list_deliveries(
    conn: DbConnection,
    org_id: uuid.UUID,
    webhook_id: uuid.UUID,
    *,
    limit: int = 50,
) -> list[WebhookDeliveryView]:
    await get_webhook(conn, org_id, webhook_id)
    rows = await fetchall(
        conn,
        """
        SELECT * FROM webhook_deliveries
        WHERE org_id = %s AND webhook_id = %s
        ORDER BY created_at DESC, id DESC
        LIMIT %s
        """,
        (org_id, webhook_id, limit),
    )
    return [_delivery_view(row) for row in rows]


# --- Delivery production and consumption --------------------------------------


async def enqueue_event_deliveries(
    conn: DbConnection,
    org_id: uuid.UUID,
    project_id: uuid.UUID,
    events: list[dict[str, Any]],
) -> int:
    """Queue deliveries for new ledger events. Runs inside the ingest transaction."""
    if not events:
        return 0
    hooks = await fetchall(
        conn,
        """
        SELECT id, events FROM webhooks
        WHERE org_id = %s AND enabled
          AND (project_id IS NULL OR project_id = %s)
        """,
        (org_id, project_id),
    )
    if not hooks:
        return 0
    queued = 0
    for event in events:
        for hook in hooks:
            subscribed = hook["events"] or []
            if subscribed and event["event_type"] not in subscribed:
                continue
            delivery = await fetchone(
                conn,
                """
                INSERT INTO webhook_deliveries (org_id, webhook_id, event_id, event_type, payload)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (webhook_id, event_id) DO NOTHING
                RETURNING id
                """,
                (
                    org_id,
                    hook["id"],
                    event["event_id"],
                    event["event_type"],
                    Jsonb(event["payload"]),
                ),
            )
            if delivery is not None:
                await enqueue(
                    conn,
                    WEBHOOK_DELIVER,
                    {"delivery_id": str(delivery["id"]), "org_id": str(org_id)},
                )
                queued += 1
    return queued


async def create_test_delivery(
    conn: DbConnection, principal: Principal, webhook_id: uuid.UUID
) -> tuple[WebhookDeliveryView, dict[str, Any]]:
    hook = await get_webhook(conn, principal.org_id, webhook_id)
    del hook
    payload: dict[str, Any] = {
        "kind": "webhook.test",
        "webhook_id": str(webhook_id),
        "sent_at": isoformat_z(utcnow()),
        "message": "VeritasLayer webhook test delivery",
    }
    event_id = f"test_{uuid.uuid4().hex}"
    delivery = await fetchone(
        conn,
        """
        INSERT INTO webhook_deliveries (org_id, webhook_id, event_id, event_type, payload)
        VALUES (%s, %s, %s, 'webhook.test', %s)
        ON CONFLICT (webhook_id, event_id) DO NOTHING
        RETURNING *
        """,
        (principal.org_id, webhook_id, event_id, Jsonb(payload)),
    )
    assert delivery is not None
    await enqueue(
        conn,
        WEBHOOK_DELIVER,
        {"delivery_id": str(delivery["id"]), "org_id": str(principal.org_id)},
    )
    await _log_access(conn, principal, "webhook.tested", f"webhook:{webhook_id}")
    return _delivery_view(delivery), payload


async def _record_failure(
    settings: Settings,
    org_id: uuid.UUID,
    delivery_id: uuid.UUID,
    error: str,
    *,
    attempts: int,
) -> None:
    failed = attempts + 1 >= MAX_DELIVERY_ATTEMPTS
    async with tenant_connection(settings, org_id=org_id) as conn:
        await execute(
            conn,
            """
            UPDATE webhook_deliveries SET
                attempts = %s,
                status = %s,
                last_error = %s,
                next_attempt_at = CASE
                    WHEN %s THEN NULL
                    ELSE now() + make_interval(secs => LEAST(3600, 30 * power(2, %s)))
                END
            WHERE org_id = %s AND id = %s
            """,
            (
                attempts + 1,
                "failed" if failed else "pending",
                error[:2000],
                failed,
                attempts,
                org_id,
                delivery_id,
            ),
        )


async def webhook_deliver_handler(
    payload: dict[str, Any],
    *,
    settings: Settings,
    key_provider: Any,
    client_factory: Callable[[], httpx.AsyncClient] | None = None,
    resolver: Callable[[str, int], list[str]] = resolve_host,
) -> None:
    """Worker entry point for ``webhook.deliver`` jobs."""
    delivery_id = uuid.UUID(str(payload["delivery_id"]))
    org_id = uuid.UUID(str(payload["org_id"]))
    async with tenant_connection(settings, org_id=org_id) as conn:
        row = await fetchone(
            conn,
            """
            SELECT d.*, w.url, w.secret_enc, w.enabled, w.id AS hook_id
            FROM webhook_deliveries d
            JOIN webhooks w ON w.id = d.webhook_id AND w.org_id = d.org_id
            WHERE d.org_id = %s AND d.id = %s
            """,
            (org_id, delivery_id),
        )
    if row is None or row["status"] == "delivered":
        return
    attempts = int(row["attempts"])

    try:
        await validate_webhook_url(
            row["url"],
            allow_http_localhost=settings.env != "production",
            resolver=resolver,
        )
    except ValidationFailed as exc:
        blocked_error = f"blocked URL at delivery time: {exc}"
        await _record_failure(settings, org_id, delivery_id, blocked_error, attempts=attempts)
        raise WebhookDeliveryError(blocked_error) from exc

    async with tenant_connection(settings, org_id=org_id) as conn:
        secret = await _open_secret(conn, key_provider, org_id, row["hook_id"], row["secret_enc"])

    body = canonicalize(row["payload"])
    timestamp = int(time.time())
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "VeritasLayer-Webhook/2.0",
        "X-VL-Signature": sign_payload(secret, timestamp=timestamp, body=body),
        "X-VL-Delivery": str(delivery_id),
        "X-VL-Event": row["event_type"],
    }
    factory = client_factory or (
        lambda: httpx.AsyncClient(timeout=_DELIVERY_TIMEOUT_SECONDS, follow_redirects=False)
    )
    error: str | None = None
    try:
        async with factory() as client:
            response = await client.post(row["url"], content=body, headers=headers)
        if not 200 <= response.status_code < 300:
            error = f"HTTP {response.status_code}: {response.text[:300]}"
    except httpx.HTTPError as exc:
        error = f"request failed: {exc}"

    if error is not None:
        WEBHOOK_DELIVERIES_TOTAL.labels(result="failed").inc()
        await _record_failure(settings, org_id, delivery_id, error, attempts=attempts)
        raise WebhookDeliveryError(error)

    WEBHOOK_DELIVERIES_TOTAL.labels(result="delivered").inc()
    async with tenant_connection(settings, org_id=org_id) as conn:
        await execute(
            conn,
            """
            UPDATE webhook_deliveries SET
                attempts = %s, status = 'delivered', last_error = NULL,
                next_attempt_at = NULL, delivered_at = now()
            WHERE org_id = %s AND id = %s
            """,
            (attempts + 1, org_id, delivery_id),
        )


__all__ = [
    "MAX_DELIVERY_ATTEMPTS",
    "WEBHOOK_DELIVER",
    "WebhookDeliveryError",
    "create_test_delivery",
    "create_webhook",
    "delete_webhook",
    "enqueue_event_deliveries",
    "get_webhook",
    "list_deliveries",
    "list_webhooks",
    "update_webhook",
    "webhook_deliver_handler",
]
