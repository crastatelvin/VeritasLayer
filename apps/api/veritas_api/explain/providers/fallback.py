"""Ordered fallback across providers, recording every failed attempt."""

from __future__ import annotations

from dataclasses import replace

from ...metrics import LLM_FALLBACK_TOTAL
from .base import LLMProvider, LLMRequest, LLMResponse, ProviderError


async def generate_with_fallback(
    providers: list[LLMProvider], request: LLMRequest
) -> tuple[LLMResponse | None, tuple[str, ...]]:
    """Try providers in order; ``(None, attempts)`` means fall back to the template."""
    attempts: list[str] = []
    for provider in providers:
        if provider.name == "none":
            return None, tuple(attempts)
        try:
            response = await provider.generate(request)
        except (ProviderError, TimeoutError) as exc:
            attempts.append(f"{provider.name}:{type(exc).__name__}")
            LLM_FALLBACK_TOTAL.labels(provider=provider.name).inc()
            continue
        return replace(response, fallback_chain=tuple(attempts)), tuple(attempts)
    return None, tuple(attempts)
