"""Request/response models for webhook subscriptions and deliveries."""

from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

EVENT_TYPE_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+)+$")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _clean_events(events: list[str]) -> list[str]:
    cleaned = sorted({event.strip() for event in events if event.strip()})
    for event in cleaned:
        if not EVENT_TYPE_RE.match(event):
            raise ValueError(f"invalid event type: {event!r}")
    return cleaned


class WebhookCreateRequest(_Strict):
    url: str = Field(min_length=8, max_length=2048)
    events: list[str] = Field(default_factory=list, max_length=50)
    project_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _normalise(self) -> WebhookCreateRequest:
        self.url = self.url.strip()
        self.events = _clean_events(self.events)
        return self


class WebhookUpdateRequest(_Strict):
    url: str | None = Field(default=None, min_length=8, max_length=2048)
    events: list[str] | None = Field(default=None, max_length=50)
    enabled: bool | None = None

    @model_validator(mode="after")
    def _normalise(self) -> WebhookUpdateRequest:
        if self.url is not None:
            self.url = self.url.strip()
        if self.events is not None:
            self.events = _clean_events(self.events)
        if self.url is None and self.events is None and self.enabled is None:
            raise ValueError("nothing to update")
        return self


class WebhookView(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID | None
    url: str
    events: list[str]
    enabled: bool
    created_by: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


class WebhookCreated(WebhookView):
    """Returned once at creation: the signing secret is never shown again."""

    secret: str


class WebhookList(BaseModel):
    items: list[WebhookView]


class WebhookDeliveryView(BaseModel):
    id: uuid.UUID
    webhook_id: uuid.UUID
    event_id: str
    event_type: str
    status: str
    attempts: int
    last_error: str | None
    next_attempt_at: datetime | None
    delivered_at: datetime | None
    created_at: datetime


class WebhookDeliveryList(BaseModel):
    items: list[WebhookDeliveryView]


class WebhookTestResponse(BaseModel):
    delivery: WebhookDeliveryView
    payload: dict[str, Any]
