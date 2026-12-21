"""Provider factory and configuration resolution (``none|auto|openai|...``).

Adapters for real providers arrive in M2.3; until then the registry knows the
configured names but raises a clear ``ProviderError`` instead of pretending.
"""

from __future__ import annotations

from collections.abc import Callable

from ...settings import Settings
from .anthropic import AnthropicProvider
from .base import LLMProvider, ProviderError
from .google import GoogleProvider
from .http import HTTPProvider
from .mock import MockProvider
from .none import NoneProvider
from .openai import OpenAICompatibleProvider, OpenAIProvider

ProviderFactory = Callable[[Settings], LLMProvider]

KNOWN_PROVIDERS = ("none", "mock", "openai", "anthropic", "google", "openai_compatible")
_AUTO_ORDER = ("openai", "anthropic", "google", "openai_compatible")


def _http_factory(adapter: type[HTTPProvider]) -> ProviderFactory:
    def factory(settings: Settings) -> LLMProvider:
        if not settings.llm_api_key:
            raise ProviderError(f"{adapter.name}: no API key configured", retryable=False)
        return adapter(
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url or None,
            model=settings.llm_model,
            timeout_s=settings.llm_timeout_s,
            zero_retention=settings.llm_zero_retention,
        )

    return factory


_REGISTRY: dict[str, ProviderFactory] = {
    "none": lambda settings: NoneProvider(),
    "mock": lambda settings: MockProvider(),
    "openai": _http_factory(OpenAIProvider),
    "anthropic": _http_factory(AnthropicProvider),
    "google": _http_factory(GoogleProvider),
    "openai_compatible": _http_factory(OpenAICompatibleProvider),
}


def register_provider(name: str, factory: ProviderFactory) -> None:
    """Register or replace an adapter (used by adapters and tests)."""
    if not name or name != name.lower():
        raise ValueError("provider name must be lowercase and non-empty")
    _REGISTRY[name] = factory


def create_provider(name: str, settings: Settings) -> LLMProvider:
    factory = _REGISTRY.get(name)
    if factory is None:
        raise ProviderError(f"unknown LLM provider {name!r}", retryable=False)
    return factory(settings)


def _has_credentials(settings: Settings, name: str) -> bool:
    if not settings.llm_api_key:
        return False
    return not (name == "openai_compatible" and not settings.llm_base_url)


def resolve_provider_chain(settings: Settings) -> list[str]:
    """Ordered provider names for this configuration, always ending with ``none``.

    ``auto`` picks the first provider with configured credentials (else ``none``);
    fallbacks follow in configured order without duplicates.
    """
    primary = (settings.llm_provider or "none").strip().lower()
    if primary == "auto":
        primary = next((name for name in _AUTO_ORDER if _has_credentials(settings, name)), "none")
    chain = [primary]
    for name in settings.llm_fallback_list:
        normalized = name.strip().lower()
        if normalized and normalized not in chain:
            chain.append(normalized)
    if "none" not in chain:
        chain.append("none")
    return chain


def build_provider_chain(settings: Settings) -> list[LLMProvider]:
    return [create_provider(name, settings) for name in resolve_provider_chain(settings)]
