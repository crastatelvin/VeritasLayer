"""Google Gemini generateContent adapter."""

from __future__ import annotations

import time
from typing import Any

from .base import LLMRequest, LLMResponse, ProviderCapabilities, ProviderError
from .http import HTTPProvider, normalize_usage, request_model, try_parse_json_object


class GoogleProvider(HTTPProvider):
    name = "google"
    default_base_url = "https://generativelanguage.googleapis.com"

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            json_schema=True,
            max_context_tokens=1_000_000,
            streaming=False,
            zero_retention=self._zero_retention,
            data_residency=None,
        )

    def _body(self, request: LLMRequest) -> dict[str, Any]:
        system_parts = [m.content for m in request.messages if m.role == "system"]
        generation_config: dict[str, Any] = {
            "maxOutputTokens": request.max_output_tokens,
            "temperature": request.temperature,
        }
        if request.json_schema is not None:
            generation_config["responseMimeType"] = "application/json"
            generation_config["responseSchema"] = request.json_schema
        body: dict[str, Any] = {
            "contents": [
                {"role": "user", "parts": [{"text": m.content}]}
                for m in request.messages
                if m.role == "user"
            ],
            "generationConfig": generation_config,
        }
        if system_parts:
            body["systemInstruction"] = {"parts": [{"text": "\n\n".join(system_parts)}]}
        return body

    async def generate(self, request: LLMRequest) -> LLMResponse:
        started = time.perf_counter()
        model = request_model(request, self._model)
        data = await self._post_json(
            f"/v1beta/models/{model}:generateContent",
            self._body(request),
            {"x-goog-api-key": self._api_key},
        )
        try:
            text = data["candidates"][0]["content"]["parts"][0]["text"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderError(f"{self.name}: unexpected response shape") from exc
        raw_usage = data.get("usageMetadata") or {}
        return LLMResponse(
            text=text,
            parsed=try_parse_json_object(text),
            provider=self.name,
            model=model,
            usage=normalize_usage(
                raw_usage.get("promptTokenCount"), raw_usage.get("candidatesTokenCount")
            ),
            finish_reason=data["candidates"][0].get("finishReason"),
            provider_request_id=data.get("responseId"),
            latency_ms=(time.perf_counter() - started) * 1000,
        )
