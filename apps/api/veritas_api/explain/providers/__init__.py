"""Provider-neutral LLM adapters (invariant I7)."""

from .base import (
    LLMMessage,
    LLMProvider,
    LLMRequest,
    LLMResponse,
    ProviderCapabilities,
    ProviderError,
)
from .fallback import generate_with_fallback
from .mock import MockProvider
from .none import NoneProvider
from .registry import (
    KNOWN_PROVIDERS,
    build_provider_chain,
    create_provider,
    register_provider,
    resolve_provider_chain,
)

__all__ = [
    "KNOWN_PROVIDERS",
    "LLMMessage",
    "LLMProvider",
    "LLMRequest",
    "LLMResponse",
    "MockProvider",
    "NoneProvider",
    "ProviderCapabilities",
    "ProviderError",
    "build_provider_chain",
    "create_provider",
    "generate_with_fallback",
    "register_provider",
    "resolve_provider_chain",
]
