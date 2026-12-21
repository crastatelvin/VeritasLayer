"""OpenAI Chat Completions adapter (also the base for OpenAI-compatible servers)."""

from __future__ import annotations

import time
from typing import Any

from .base import LLMRequest, LLMResponse, ProviderCapabilities, ProviderError
from .http import HTTPProvider, normalize_usage, request_model, try_parse_json_object


class OpenAIProvider(HTTPProvider):
    name = "openai"
    default_base_url = "https://api.openai.com/v1"
    supports_json_schema = True
    uses_max_completion_tokens = True

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            json_schema=self.supports_json_schema,
            max_context_tokens=128_000,
            streaming=False,
            zero_retention=self._zero_retention,
            data_residency=None,
        )

    def _body(self, request: LLMRequest) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": request_model(request, self._model),
            "messages": [
                {"role": message.role, "content": message.content} for message in request.messages
            ],
            "temperature": request.temperature,
        }
        if self.uses_max_completion_tokens:
            body["max_completion_tokens"] = request.max_output_tokens
        else:
            body["max_tokens"] = request.max_output_tokens
        if request.json_schema is not None and self.supports_json_schema:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "veritas_explanation",
                    "schema": request.json_schema,
                    "strict": True,
                },
            }
        return body

    def _headers(self) -> dict[str, str]:
        headers = {"authorization": f"Bearer {self._api_key}"}
        if self._zero_retention:
            headers["openai-beta"] = "no-training"
        return headers

    async def generate(self, request: LLMRequest) -> LLMResponse:
        started = time.perf_counter()
        data = await self._post_json("/chat/completions", self._body(request), self._headers())
        try:
            choice = data["choices"][0]
            text = choice["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderError(f"{self.name}: unexpected response shape") from exc
        if not isinstance(text, str):
            raise ProviderError(f"{self.name}: unexpected response shape")
        raw_usage = data.get("usage") or {}
        return LLMResponse(
            text=text,
            parsed=try_parse_json_object(text),
            provider=self.name,
            model=str(data.get("model") or request_model(request, self._model)),
            usage=normalize_usage(
                raw_usage.get("prompt_tokens"), raw_usage.get("completion_tokens")
            ),
            finish_reason=choice.get("finish_reason"),
            provider_request_id=data.get("id"),
            latency_ms=(time.perf_counter() - started) * 1000,
        )


class OpenAICompatibleProvider(OpenAIProvider):
    """Any OpenAI-compatible endpoint (Azure, Ollama, vLLM, LM Studio, Groq, ...)."""

    name = "openai_compatible"
    default_base_url = "http://127.0.0.1:11434/v1"
    supports_json_schema = False
    uses_max_completion_tokens = False

    def _headers(self) -> dict[str, str]:
        return {"authorization": f"Bearer {self._api_key}"}
