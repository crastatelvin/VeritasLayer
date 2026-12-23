"""Request/response models for ledger search."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel

SearchKind = Literal["decision", "trace", "agent"]


class SearchResultItem(BaseModel):
    kind: SearchKind
    id: str
    title: str
    subtitle: str | None = None
    project_id: uuid.UUID
    occurred_at: datetime
    snippet: str | None = None
    href: str | None = None


class SearchResultList(BaseModel):
    query: str
    items: list[SearchResultItem]
    next_cursor: str | None = None
