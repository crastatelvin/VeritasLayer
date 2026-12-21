"""SDK configuration with validation and environment overrides."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Literal
from urllib.parse import urlparse

FailMode = Literal["spool", "open", "closed"]
CaptureMode = Literal["full", "metadata"]


class ConfigError(ValueError):
    """Invalid SDK configuration."""


@dataclass(frozen=True)
class Config:
    """Client configuration.

    ``transport`` and ``enable_background_flush`` are test/CLI hooks: production
    code uses the defaults (real HTTP, background flusher).
    """

    base_url: str = "http://127.0.0.1:8000"
    api_key: str = ""
    agent: str = "default-agent"
    agent_version: str = "1.0.0"
    environment: str = "production"
    timeout_s: float = 10.0
    batch_size: int = 200
    max_batch_bytes: int = 1024 * 1024
    flush_interval_s: float = 2.0
    max_retries: int = 5
    spool_path: str = ".veritas/spool.db"
    spool_max_mb: int = 100
    fail_mode: FailMode = "spool"
    spool_block_timeout_s: float = 5.0
    capture: CaptureMode = "full"
    redaction_preset: str = "strict"
    enable_background_flush: bool = True
    transport: object | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        parsed = urlparse(self.base_url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ConfigError("base_url must be an absolute http(s) URL")
        if self.fail_mode not in ("spool", "open", "closed"):
            raise ConfigError("fail_mode must be spool, open or closed")
        if self.capture not in ("full", "metadata"):
            raise ConfigError("capture must be full or metadata")
        if self.batch_size < 1:
            raise ConfigError("batch_size must be >= 1")
        if self.max_batch_bytes < 1024:
            raise ConfigError("max_batch_bytes must be >= 1024")
        if self.timeout_s <= 0 or self.flush_interval_s <= 0:
            raise ConfigError("timeouts must be positive")
        if self.max_retries < 0 or self.spool_max_mb < 1:
            raise ConfigError("max_retries must be >= 0 and spool_max_mb >= 1")

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> Config:
        """Build from ``VERITAS_SDK_*`` variables (missing values use defaults)."""
        values = os.environ if env is None else env
        kwargs: dict[str, object] = {}
        mapping = {
            "VERITAS_SDK_BASE_URL": "base_url",
            "VERITAS_SDK_API_KEY": "api_key",
            "VERITAS_SDK_AGENT": "agent",
            "VERITAS_SDK_AGENT_VERSION": "agent_version",
            "VERITAS_SDK_ENVIRONMENT": "environment",
            "VERITAS_SDK_SPOOL_PATH": "spool_path",
            "VERITAS_SDK_FAIL_MODE": "fail_mode",
            "VERITAS_SDK_CAPTURE": "capture",
            "VERITAS_SDK_REDACTION_PRESET": "redaction_preset",
        }
        for variable, key in mapping.items():
            if variable in values:
                kwargs[key] = values[variable]
        for variable, key, cast in (
            ("VERITAS_SDK_BATCH_SIZE", "batch_size", int),
            ("VERITAS_SDK_SPOOL_MAX_MB", "spool_max_mb", int),
            ("VERITAS_SDK_TIMEOUT_S", "timeout_s", float),
        ):
            if variable in values:
                kwargs[key] = cast(values[variable])
        return cls(**kwargs)  # type: ignore[arg-type]
