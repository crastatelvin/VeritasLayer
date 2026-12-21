"""Anthropic Messages adapter."""

from __future__ import annotations

import json
import time
from typing import Any

from .base import LLMRequest, LLMResponse, ProviderCapabilities, ProviderError
from .http import HTTPProvider, normalize_usage, request_model, try_parse_json_object

_API_VERSION = "2023-06-01"


class AnthropicProvider(HTTPProvider):
    name = "anthropic"
    default_base_url = "https://api.anthropic.com"

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            json_schema=False,
            max_context_tokens=200_000,
            streaming=False,
            zero_retention=self._zero_retention,
            data_residency=None,
        )

    def _body(self, request: LLMRequest) -> dict[str, Any]:
        system_parts = [m.content for m in request.messages if m.role == "system"]
        if request.json_schema is not None:
            system_parts.append(
                "Return only a JSON object matching this JSON schema:\n"
                + json.dumps(request.json_schema, sort_keys=True)
            )
        body: dict[str, Any] = {
            "model": request_model(request, self._model),
            "max_tokens": request.max_output_tokens,
            "temperature": request.temperature,
            "messages": [
                {"role": "user", "content": m.content} for m in request.messages if m.role == "user"
            ],
        }
        if system_parts:
            body["system"] = "\n\n".join(system_parts)
        return body

    async def generate(self, request: LLMRequest) -> LLMResponse:
        started = time.perf_counter()
        data = await self._post_json(
            "/v1/messages",
            self._body(request),
            {"x-api-key": self._api_key, "anthropic-version": _API_VERSION},
        )
        try:
            blocks = data["content"]
            text = "".join(block["text"] for block in blocks if block.get("type") == "text")
        except (KeyError, TypeError) as exc:
            raise ProviderError(f"{self.name}: unexpected response shape") from exc
        raw_usage = data.get("usage") or {}
        return LLMResponse(
            text=text,
            parsed=try_parse_json_object(text),
            provider=self.name,
            model=str(data.get("model") or request_model(request, self._model)),
            usage=normalize_usage(raw_usage.get("input_tokens"), raw_usage.get("output_tokens")),
            finish_reason=data.get("stop_reason"),
            provider_request_id=data.get("id"),
            latency_ms=(time.perf_counter() - started) * 1000,
        )
