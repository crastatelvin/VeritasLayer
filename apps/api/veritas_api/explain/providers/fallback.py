"""Ordered fallback across providers, recording every failed attempt."""

from __future__ import annotations

from dataclasses import replace

from .base import LLMProvider, LLMRequest, LLMResponse, ProviderError


async def generate_with_fallback(
    providers: list[LLMProvider], request: LLMRequest
) -> LLMResponse | None:
    """Try providers in order; ``None`` means fall back to the deterministic template."""
    attempts: list[str] = []
    for provider in providers:
        if provider.name == "none":
            return None
        try:
            response = await provider.generate(request)
        except (ProviderError, TimeoutError) as exc:
            attempts.append(f"{provider.name}:{type(exc).__name__}")
            continue
        return replace(response, fallback_chain=tuple(attempts))
    return None
