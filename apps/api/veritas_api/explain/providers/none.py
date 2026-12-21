"""``none`` provider: deterministic template only, zero keys (the default)."""

from __future__ import annotations

from .base import LLMRequest, LLMResponse, ProviderCapabilities, ProviderError


class NoneProvider:
    name = "none"

    async def generate(self, request: LLMRequest) -> LLMResponse:
        raise ProviderError(
            "the 'none' provider cannot generate text; use the deterministic template",
            retryable=False,
        )

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            json_schema=False,
            max_context_tokens=0,
            streaming=False,
            zero_retention=True,
            data_residency=None,
        )
