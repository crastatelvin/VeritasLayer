"""Webhook management API (``/v1/webhooks``)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Query, Request, Response

from ..db import tenant_connection
from ..identity.dependencies import ReadDep, WebhookManageDep
from ..services import get_key_provider
from ..settings import Settings
from .schemas import (
    WebhookCreated,
    WebhookCreateRequest,
    WebhookDeliveryList,
    WebhookList,
    WebhookTestResponse,
    WebhookUpdateRequest,
    WebhookView,
)
from .service import (
    create_test_delivery,
    create_webhook,
    delete_webhook,
    list_deliveries,
    list_webhooks,
    update_webhook,
)

router = APIRouter(prefix="/v1/webhooks", tags=["webhooks"])


def _settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


@router.get("", response_model=WebhookList)
async def list_all(request: Request, principal: ReadDep) -> WebhookList:
    async with tenant_connection(_settings(request), org_id=principal.org_id) as conn:
        items = await list_webhooks(conn, principal.org_id)
    return WebhookList(items=items)


@router.post("", status_code=201, response_model=WebhookCreated)
async def create(
    payload: WebhookCreateRequest, request: Request, principal: WebhookManageDep
) -> WebhookCreated:
    async with tenant_connection(_settings(request), org_id=principal.org_id) as conn:
        return await create_webhook(
            conn, _settings(request), get_key_provider(request), principal, payload
        )


@router.patch("/{webhook_id}", response_model=WebhookView)
async def update(
    webhook_id: uuid.UUID,
    payload: WebhookUpdateRequest,
    request: Request,
    principal: WebhookManageDep,
) -> WebhookView:
    async with tenant_connection(_settings(request), org_id=principal.org_id) as conn:
        return await update_webhook(conn, _settings(request), principal, webhook_id, payload)


@router.delete("/{webhook_id}", status_code=204)
async def remove(webhook_id: uuid.UUID, request: Request, principal: WebhookManageDep) -> Response:
    async with tenant_connection(_settings(request), org_id=principal.org_id) as conn:
        await delete_webhook(conn, principal, webhook_id)
    return Response(status_code=204)


@router.post("/{webhook_id}/test", status_code=202, response_model=WebhookTestResponse)
async def test(
    webhook_id: uuid.UUID, request: Request, principal: WebhookManageDep
) -> WebhookTestResponse:
    async with tenant_connection(_settings(request), org_id=principal.org_id) as conn:
        delivery, payload = await create_test_delivery(conn, principal, webhook_id)
    return WebhookTestResponse(delivery=delivery, payload=payload)


@router.get("/{webhook_id}/deliveries", response_model=WebhookDeliveryList)
async def deliveries(
    webhook_id: uuid.UUID,
    request: Request,
    principal: ReadDep,
    limit: int = Query(default=50, ge=1, le=200),
) -> WebhookDeliveryList:
    async with tenant_connection(_settings(request), org_id=principal.org_id) as conn:
        items = await list_deliveries(conn, principal.org_id, webhook_id, limit=limit)
    return WebhookDeliveryList(items=items)
