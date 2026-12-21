"""Contract tests for the real provider adapters using httpx mock transports.

No network and no keys: each test asserts the adapter's wire request and the
normalized response, plus error mapping.
"""

from __future__ import annotations

import json
import os
from typing import Any

import httpx
import pytest

from veritas_api.explain.providers import (
    AnthropicProvider,
    GoogleProvider,
    LLMMessage,
    LLMRequest,
    OpenAICompatibleProvider,
    OpenAIProvider,
    ProviderError,
    estimate_cost_usd,
)

Handler = Any


def _client(handler: Handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _request(json_schema: dict | None = None) -> LLMRequest:
    return LLMRequest(
        messages=(
            LLMMessage(role="system", content="You are an analyst."),
            LLMMessage(role="user", content="Explain evt_1."),
        ),
        model="test-model",
        json_schema=json_schema,
        max_output_tokens=256,
    )


def _capture(captured: dict[str, Any], response: dict[str, Any], status: int = 200) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        captured["method"] = request.method
        captured["url"] = str(request.url)
        captured["headers"] = dict(request.headers)
        captured["body"] = json.loads(request.content)
        return httpx.Response(status, json=response)

    return handler


async def test_openai_wire_format_and_normalization() -> None:
    captured: dict[str, Any] = {}
    provider = OpenAIProvider(
        api_key="sk-test",
        model="gpt-test",
        client=_client(
            _capture(
                captured,
                {
                    "id": "req_1",
                    "model": "gpt-test",
                    "choices": [
                        {"message": {"content": '{"summary": "ok"}'}, "finish_reason": "stop"}
                    ],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 5},
                },
            )
        ),
    )
    response = await provider.generate(_request(json_schema={"type": "object"}))

    assert captured["method"] == "POST"
    assert captured["url"] == "https://api.openai.com/v1/chat/completions"
    assert captured["headers"]["authorization"] == "Bearer sk-test"
    assert captured["body"]["model"] == "test-model"
    assert captured["body"]["max_completion_tokens"] == 256
    assert captured["body"]["response_format"]["json_schema"]["strict"] is True
    assert response.parsed == {"summary": "ok"}
    assert response.usage == {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15}
    assert response.provider == "openai"
    assert response.provider_request_id == "req_1"


async def test_openai_compatible_uses_base_url_and_max_tokens() -> None:
    captured: dict[str, Any] = {}
    provider = OpenAICompatibleProvider(
        api_key="local-key",
        base_url="http://127.0.0.1:11434/v1/",
        model="llama",
        client=_client(
            _capture(
                captured,
                {
                    "choices": [{"message": {"content": "plain text"}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 3, "completion_tokens": 2},
                },
            )
        ),
    )
    response = await provider.generate(_request(json_schema={"type": "object"}))

    assert captured["url"] == "http://127.0.0.1:11434/v1/chat/completions"
    assert captured["body"]["max_tokens"] == 256
    assert "response_format" not in captured["body"]  # compatible servers may not support it
    assert response.parsed is None  # not JSON: never repaired or guessed


async def test_anthropic_wire_format_and_normalization() -> None:
    captured: dict[str, Any] = {}
    provider = AnthropicProvider(
        api_key="ant-test",
        model="claude-test",
        client=_client(
            _capture(
                captured,
                {
                    "id": "msg_1",
                    "model": "claude-test",
                    "content": [{"type": "text", "text": '{"summary": "ok"}'}],
                    "stop_reason": "end_turn",
                    "usage": {"input_tokens": 12, "output_tokens": 4},
                },
            )
        ),
    )
    response = await provider.generate(_request(json_schema={"type": "object"}))

    assert captured["url"] == "https://api.anthropic.com/v1/messages"
    assert captured["headers"]["x-api-key"] == "ant-test"
    assert captured["headers"]["anthropic-version"] == "2023-06-01"
    assert captured["body"]["max_tokens"] == 256
    assert [m["role"] for m in captured["body"]["messages"]] == ["user"]
    assert "You are an analyst." in captured["body"]["system"]
    assert "JSON schema" in captured["body"]["system"]
    assert response.parsed == {"summary": "ok"}
    assert response.usage == {"input_tokens": 12, "output_tokens": 4, "total_tokens": 16}


async def test_google_wire_format_and_normalization() -> None:
    captured: dict[str, Any] = {}
    provider = GoogleProvider(
        api_key="goog-test",
        model="gemini-test",
        client=_client(
            _capture(
                captured,
                {
                    "responseId": "resp_1",
                    "candidates": [
                        {
                            "content": {"parts": [{"text": '{"summary": "ok"}'}]},
                            "finishReason": "STOP",
                        }
                    ],
                    "usageMetadata": {"promptTokenCount": 9, "candidatesTokenCount": 3},
                },
            )
        ),
    )
    response = await provider.generate(_request(json_schema={"type": "object"}))

    assert captured["url"] == (
        "https://generativelanguage.googleapis.com/v1beta/models/test-model:generateContent"
    )
    assert captured["headers"]["x-goog-api-key"] == "goog-test"
    assert captured["body"]["generationConfig"]["responseMimeType"] == "application/json"
    assert captured["body"]["systemInstruction"]["parts"][0]["text"] == "You are an analyst."
    assert response.parsed == {"summary": "ok"}
    assert response.usage == {"input_tokens": 9, "output_tokens": 3, "total_tokens": 12}


@pytest.mark.parametrize(
    ("status", "retryable"),
    [(429, True), (500, True), (503, True), (400, False), (401, False), (403, False)],
)
async def test_http_errors_are_mapped(status: int, retryable: bool) -> None:
    provider = OpenAIProvider(
        api_key="sk-test", client=_client(lambda request: httpx.Response(status, json={}))
    )
    with pytest.raises(ProviderError) as excinfo:
        await provider.generate(_request())
    assert excinfo.value.retryable is retryable
    assert str(status) in str(excinfo.value)


async def test_timeout_and_transport_errors_are_retryable() -> None:
    def timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    provider = OpenAIProvider(api_key="sk-test", client=_client(timeout))
    with pytest.raises(ProviderError, match="timed out") as excinfo:
        await provider.generate(_request())
    assert excinfo.value.retryable is True


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, text="not json"),
        httpx.Response(200, json={"unexpected": "shape"}),
        httpx.Response(200, json={"choices": []}),
    ],
)
async def test_malformed_responses_are_provider_errors(response: httpx.Response) -> None:
    provider = OpenAIProvider(api_key="sk-test", client=_client(lambda request: response))
    with pytest.raises(ProviderError):
        await provider.generate(_request())


async def test_api_key_is_required() -> None:
    with pytest.raises(ProviderError, match="API key"):
        OpenAIProvider(api_key="")


def test_cost_estimates() -> None:
    usage = {"input_tokens": 1_000_000, "output_tokens": 500_000}
    assert estimate_cost_usd("openai", "gpt-4o", usage) == pytest.approx(2.5 + 5.0)
    assert estimate_cost_usd("openai", "unknown-model", usage) is None


@pytest.mark.live
async def test_live_openai_smoke() -> None:
    if os.environ.get("VERITAS_LIVE_LLM") != "1" or not os.environ.get("VERITAS_LLM_API_KEY"):
        pytest.skip("live LLM smoke requires VERITAS_LIVE_LLM=1 and VERITAS_LLM_API_KEY")
    provider = OpenAIProvider(
        api_key=os.environ["VERITAS_LLM_API_KEY"],
        model=os.environ.get("VERITAS_LLM_MODEL", "gpt-4o-mini"),
    )
    response = await provider.generate(
        LLMRequest(messages=(LLMMessage(role="user", content='Reply with {"ok": true}'),), model="")
    )
    assert response.text
