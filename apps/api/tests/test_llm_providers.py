"""Contract tests for provider-neutral LLM adapters, chains and fallback."""

from __future__ import annotations

import dataclasses

import pytest

from veritas_api.explain.providers import (
    LLMMessage,
    LLMRequest,
    LLMResponse,
    MockProvider,
    NoneProvider,
    ProviderError,
    build_provider_chain,
    create_provider,
    generate_with_fallback,
    register_provider,
    resolve_provider_chain,
)
from veritas_api.settings import Settings


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {"_env_file": None, "env": "test"}
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def _request() -> LLMRequest:
    return LLMRequest(
        messages=(LLMMessage(role="system", content="You are an analyst."),),
        model="mock-1",
    )


def test_default_chain_is_template_only() -> None:
    assert resolve_provider_chain(_settings()) == ["none"]


def test_auto_without_key_falls_back_to_none() -> None:
    assert resolve_provider_chain(_settings(llm_provider="auto")) == ["none"]


def test_auto_with_key_picks_first_configured_provider() -> None:
    chain = resolve_provider_chain(_settings(llm_provider="auto", llm_api_key="sk-test"))
    assert chain == ["openai", "none"]


def test_explicit_provider_with_fallbacks_is_ordered_and_deduplicated() -> None:
    chain = resolve_provider_chain(
        _settings(
            llm_provider="anthropic",
            llm_fallbacks="openai, mock, anthropic, none",
            llm_api_key="sk-test",
        )
    )
    assert chain == ["anthropic", "openai", "mock", "none"]


def test_openai_compatible_requires_base_url() -> None:
    chain = resolve_provider_chain(
        _settings(llm_provider="auto", llm_api_key="sk-test", llm_base_url="")
    )
    assert chain[0] == "openai"
    compatible = resolve_provider_chain(
        _settings(
            llm_provider="openai_compatible",
            llm_fallbacks="",
            llm_api_key="sk-test",
            llm_base_url="http://127.0.0.1:11434/v1",
        )
    )
    assert compatible == ["openai_compatible", "none"]


def test_create_provider_variants() -> None:
    settings = _settings()
    assert create_provider("none", settings).name == "none"
    assert create_provider("mock", settings).name == "mock"
    with pytest.raises(ProviderError, match="unknown"):
        create_provider("not-a-provider", settings)
    with pytest.raises(ProviderError, match="no API key configured"):
        create_provider("openai", settings)
    configured = create_provider("openai", _settings(llm_api_key="sk-test"))
    assert configured.name == "openai"


def test_build_provider_chain() -> None:
    chain = build_provider_chain(_settings(llm_provider="mock"))
    assert [provider.name for provider in chain] == ["mock", "none"]


def test_none_and_mock_share_the_contract() -> None:
    for provider in (NoneProvider(), MockProvider()):
        capabilities = provider.capabilities()
        assert capabilities.max_context_tokens >= 0
        assert isinstance(capabilities.json_schema, bool)
        assert isinstance(capabilities.zero_retention, bool)


async def test_mock_is_deterministic() -> None:
    provider = MockProvider()
    first = await provider.generate(_request())
    second = await provider.generate(_request())
    assert first == second
    assert first.parsed is not None
    assert first.parsed["abstain"] is False
    assert first.usage["input_tokens"] >= 1


async def test_none_provider_refuses_generation() -> None:
    with pytest.raises(ProviderError, match="template"):
        await NoneProvider().generate(_request())


async def test_fallback_chain_records_failures() -> None:
    flaky = MockProvider(fail_times=1)
    healthy = MockProvider()
    response, attempts = await generate_with_fallback([flaky, healthy], _request())
    assert response is not None
    assert response.fallback_chain == attempts == ("mock:ProviderError",)


async def test_fallback_to_template_when_chain_reaches_none() -> None:
    failing = MockProvider(fail_times=5)
    response, attempts = await generate_with_fallback([failing, NoneProvider()], _request())
    assert response is None
    assert attempts == ("mock:ProviderError",)


async def test_all_providers_failing_returns_none() -> None:
    response, attempts = await generate_with_fallback([MockProvider(fail_times=2)], _request())
    assert response is None
    assert attempts == ("mock:ProviderError",)


def test_response_has_no_provider_specific_fields() -> None:
    """I7: the neutral response shape is fixed; adapters keep wire data to themselves."""
    assert {field.name for field in dataclasses.fields(LLMResponse)} == {
        "text",
        "parsed",
        "provider",
        "model",
        "usage",
        "finish_reason",
        "provider_request_id",
        "latency_ms",
        "fallback_chain",
    }


async def test_register_provider_replaces_adapter() -> None:
    register_provider("custom", lambda settings: MockProvider())
    try:
        provider = create_provider("custom", _settings())
        assert provider.name == "mock"
    finally:
        from veritas_api.explain.providers.registry import _REGISTRY

        _REGISTRY.pop("custom", None)
    with pytest.raises(ValueError, match="lowercase"):
        register_provider("Bad Name", lambda settings: MockProvider())
