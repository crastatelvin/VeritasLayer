"""Shared HTTP plumbing for provider adapters.

Adapters own their wire formats; this base only centralizes timeouts, transport
errors, status-code mapping and JSON parsing. Error messages never include
response bodies (they may contain model output or provider internals).
"""

from __future__ import annotations

import json
from typing import Any

import httpx

from .base import LLMRequest, LLMResponse, ProviderCapabilities, ProviderError


class HTTPProvider:
    name = "http"
    default_base_url = ""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str | None = None,
        model: str = "",
        timeout_s: float = 30.0,
        zero_retention: bool = True,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        if not api_key:
            raise ProviderError(f"{self.name}: an API key is required", retryable=False)
        self._api_key = api_key
        self._base_url = (base_url or self.default_base_url).rstrip("/")
        self._model = model
        self._timeout_s = timeout_s
        self._zero_retention = zero_retention
        self._client = client

    @property
    def model(self) -> str:
        return self._model

    async def generate(self, request: LLMRequest) -> LLMResponse:
        raise NotImplementedError

    def capabilities(self) -> ProviderCapabilities:
        raise NotImplementedError

    async def _post_json(
        self, path: str, body: dict[str, Any], headers: dict[str, str]
    ) -> dict[str, Any]:
        url = f"{self._base_url}{path}"
        merged = {"content-type": "application/json", **headers}
        try:
            if self._client is not None:
                response = await self._client.post(
                    url, json=body, headers=merged, timeout=self._timeout_s
                )
            else:
                async with httpx.AsyncClient(timeout=self._timeout_s) as client:
                    response = await client.post(url, json=body, headers=merged)
        except httpx.TimeoutException as exc:
            raise ProviderError(f"{self.name}: request timed out", retryable=True) from exc
        except httpx.HTTPError as exc:
            raise ProviderError(f"{self.name}: transport error", retryable=True) from exc

        if response.status_code == 429 or response.status_code >= 500:
            raise ProviderError(f"{self.name}: HTTP {response.status_code}", retryable=True)
        if response.status_code >= 400:
            raise ProviderError(f"{self.name}: HTTP {response.status_code}", retryable=False)
        try:
            data = response.json()
        except ValueError as exc:
            raise ProviderError(f"{self.name}: invalid JSON response", retryable=True) from exc
        if not isinstance(data, dict):
            raise ProviderError(f"{self.name}: unexpected response shape", retryable=True)
        return data


def normalize_usage(input_tokens: int | None, output_tokens: int | None) -> dict[str, int]:
    input_count = max(0, int(input_tokens or 0))
    output_count = max(0, int(output_tokens or 0))
    return {
        "input_tokens": input_count,
        "output_tokens": output_count,
        "total_tokens": input_count + output_count,
    }


def try_parse_json_object(text: str) -> dict[str, Any] | None:
    """Parse a strict JSON object from model text; no repair, no guessing."""
    if not isinstance(text, str) or not text.strip().startswith("{"):
        return None
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None


def request_model(request: LLMRequest, configured: str) -> str:
    return request.model or configured
