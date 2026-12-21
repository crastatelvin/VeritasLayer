"""Provider-neutral LLM contract (invariant I7).

Adapters translate this request/response pair to and from their wire formats.
Provider-specific fields live only inside an adapter - never in the ledger, the
API contract, the database or the UI.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, runtime_checkable


@dataclass(frozen=True)
class ProviderCapabilities:
    json_schema: bool
    max_context_tokens: int
    streaming: bool
    zero_retention: bool
    data_residency: str | None = None


@dataclass(frozen=True)
class LLMMessage:
    role: Literal["system", "user"]
    content: str


@dataclass(frozen=True)
class LLMRequest:
    messages: tuple[LLMMessage, ...]
    model: str
    max_output_tokens: int = 1200
    temperature: float = 0.0
    json_schema: dict[str, Any] | None = None
    timeout_s: float = 30.0


@dataclass(frozen=True)
class LLMResponse:
    text: str
    parsed: dict[str, Any] | None
    provider: str
    model: str
    usage: dict[str, int] = field(default_factory=dict)
    finish_reason: str | None = None
    provider_request_id: str | None = None
    latency_ms: float = 0.0
    #: Names of providers that failed before this one answered (recorded, never hidden).
    fallback_chain: tuple[str, ...] = ()


class ProviderError(Exception):
    """A provider call failed; ``retryable`` decides whether to try the next one."""

    def __init__(self, message: str, *, retryable: bool = True) -> None:
        super().__init__(message)
        self.retryable = retryable


@runtime_checkable
class LLMProvider(Protocol):
    name: str

    async def generate(self, request: LLMRequest) -> LLMResponse: ...

    def capabilities(self) -> ProviderCapabilities: ...
