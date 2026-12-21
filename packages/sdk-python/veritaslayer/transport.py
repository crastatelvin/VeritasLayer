"""HTTP transport with gzip, idempotency keys, retries, jitter and 429 handling."""

from __future__ import annotations

import gzip
import random
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

import httpx

from .config import Config

_sleep: Callable[[float], None] = time.sleep


@dataclass(frozen=True)
class SendResult:
    status: Literal["delivered", "retry", "dropped"]
    retry_after_s: float = 0.0
    http_status: int | None = None


def backoff_seconds(attempt: int, *, base: float = 0.5, cap: float = 30.0) -> float:
    """Exponential backoff with full jitter (attempt is 0-based)."""
    ceiling = min(cap, base * (2**attempt))
    return ceiling / 2 + random.SystemRandom().random() * (ceiling / 2)


def send_ingest(config: Config, payload: bytes, idempotency_key: str) -> SendResult:
    """Deliver one spooled batch, retrying transient failures inside ``max_retries``."""
    url = f"{config.base_url.rstrip('/')}/v1/ingest"
    headers = {
        "Authorization": f"Bearer {config.api_key}",
        "Content-Type": "application/json",
        "Content-Encoding": "gzip",
        "Idempotency-Key": idempotency_key,
        "User-Agent": "veritaslayer-sdk/2.0.0",
    }
    body = gzip.compress(payload)
    last_delay = backoff_seconds(0)
    for attempt in range(config.max_retries + 1):
        try:
            with httpx.Client(
                timeout=config.timeout_s,
                transport=config.transport,  # type: ignore[arg-type]
            ) as client:
                response = client.post(url, content=body, headers=headers)
        except httpx.HTTPError:
            last_delay = backoff_seconds(attempt)
            if attempt >= config.max_retries:
                return SendResult("retry", last_delay)
            _sleep(last_delay)
            continue

        status = response.status_code
        if 200 <= status < 300:
            return SendResult("delivered", 0.0, status)
        if status == 429:
            retry_after = response.headers.get("Retry-After")
            try:
                last_delay = (
                    float(retry_after) if retry_after is not None else backoff_seconds(attempt)
                )
            except ValueError:
                last_delay = backoff_seconds(attempt)
            if attempt >= config.max_retries:
                return SendResult("retry", last_delay, status)
            _sleep(last_delay)
            continue
        if status >= 500:
            last_delay = backoff_seconds(attempt)
            if attempt >= config.max_retries:
                return SendResult("retry", last_delay, status)
            _sleep(last_delay)
            continue
        # Other 4xx: the request is invalid; retrying cannot succeed.
        return SendResult("dropped", 0.0, status)
    return SendResult("retry", last_delay)
