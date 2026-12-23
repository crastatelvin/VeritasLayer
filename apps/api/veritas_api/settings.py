"""Typed application settings loaded from VERITAS_* environment variables."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

INSECURE_SECRET_VALUES = frozenset(
    {"", "change-me-in-production", "changeme", "secret", "development", "test"}
)


class Settings(BaseSettings):
    """All runtime configuration for the API and worker.

    Values come from environment variables prefixed ``VERITAS_`` and an optional
    ``.env`` file (never committed). Production refuses insecure defaults at boot.
    """

    model_config = SettingsConfigDict(
        env_prefix="VERITAS_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- Core ---
    env: Literal["development", "test", "staging", "production"] = "development"
    debug: bool = False
    log_level: str = "INFO"
    service_name: str = "veritas-api"
    api_host: str = "127.0.0.1"
    api_port: int = 8000
    public_url: str = "http://127.0.0.1:8000"
    cors_origins: str = "http://127.0.0.1:5173"
    request_id_header: str = "X-Request-ID"

    # --- Database ---
    database_url: str = "postgresql://127.0.0.1:55432/veritas_dev"
    test_database_url: str = "postgresql://127.0.0.1:55432/veritas_test"
    db_pool_min: int = 1
    db_pool_max: int = 10
    db_role: str = ""

    # --- Storage and keys ---
    data_dir: str = ".data"
    object_store: Literal["local", "s3"] = "local"
    key_provider: Literal["local", "aws_kms", "vault"] = "local"
    signer: Literal["local", "aws_kms", "vault"] = "local"
    allow_local_keys: bool = False
    s3_bucket: str = ""
    s3_region: str = ""
    s3_endpoint_url: str = ""
    s3_object_lock_days: int = 2555

    # --- Sessions and security ---
    session_secret: str = ""
    session_idle_hours: int = 12
    session_absolute_days: int = 7
    api_key_pepper: str = ""
    cookie_secure: bool = False
    mfa_required_for_admins: bool = False

    # --- Ingest limits ---
    max_request_bytes: int = 5 * 1024 * 1024
    max_event_bytes: int = 1024 * 1024
    max_batch_items: int = 1000
    rate_limit_ingest_per_min: int = 6000
    rate_limit_login_per_min: int = 10
    rate_limit_api_per_min: int = 6000
    rate_limit_org_per_min: int = 60000
    rate_limit_email_per_min: int = 5
    # Observability (M4.7): all optional. /metrics requires this bearer token when
    # set and is disabled in production without it (bind it to an internal network
    # otherwise).
    metrics_token: str = ""
    # Transactional email (M5.3): console logs messages/links in development;
    # SMTP or Postmark deliver in deployments.
    email_backend: str = "console"
    email_from: str = "VeritasLayer <no-reply@veritaslayer.dev>"
    email_web_url: str = ""
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_starttls: bool = True
    postmark_token: str = ""
    invitation_ttl_hours: int = 168
    password_reset_ttl_minutes: int = 60
    otel_exporter_otlp_endpoint: str = ""
    sentry_dsn: str = ""

    # --- Checkpoints and retention ---
    checkpoint_interval_seconds: int = 60
    checkpoint_max_events: int = 1000
    default_retention_days: int = 30
    retention_job_interval_seconds: int = 3600
    export_sync_max_events: int = 500
    export_ttl_days: int = 7

    # --- Policy governance ---
    require_two_person_policy: bool = True
    policy_eval_ledger_budget_ms: float = 20.0
    policy_simulation_inline_max: int = 200
    policy_simulation_max_decisions: int = 2000
    policy_simulation_sample_limit: int = 50

    # --- LLM provider (default none => deterministic template explainer, zero keys) ---
    llm_provider: str = "none"
    llm_model: str = ""
    llm_api_key: str = ""
    llm_base_url: str = ""
    llm_fallbacks: str = ""
    llm_timeout_s: int = 30
    llm_max_output_tokens: int = 1200
    llm_verifier_provider: str = ""
    llm_zero_retention: bool = True
    llm_monthly_explanation_cap: int = 1000

    @property
    def is_production(self) -> bool:
        return self.env == "production"

    @property
    def cors_origin_list(self) -> list[str]:
        return [
            origin.strip().rstrip("/") for origin in self.cors_origins.split(",") if origin.strip()
        ]

    @property
    def llm_fallback_list(self) -> list[str]:
        return [name.strip() for name in self.llm_fallbacks.split(",") if name.strip()]

    @model_validator(mode="after")
    def _validate_production(self) -> Settings:
        if not self.is_production:
            return self
        problems: list[str] = []
        if self.debug:
            problems.append("VERITAS_DEBUG must be false in production")
        if self.session_secret in INSECURE_SECRET_VALUES or len(self.session_secret) < 32:
            problems.append(
                "VERITAS_SESSION_SECRET must be a random value of at least 32 characters"
            )
        if self.api_key_pepper in INSECURE_SECRET_VALUES or len(self.api_key_pepper) < 32:
            problems.append(
                "VERITAS_API_KEY_PEPPER must be a random value of at least 32 characters"
            )
        if not self.cookie_secure:
            problems.append("VERITAS_COOKIE_SECURE must be true in production")
        if "*" in self.cors_origin_list:
            problems.append("VERITAS_CORS_ORIGINS must not contain '*' in production")
        if self.key_provider == "local" and not self.allow_local_keys:
            problems.append(
                "local key provider requires VERITAS_ALLOW_LOCAL_KEYS=true in production"
            )
        if problems:
            raise ValueError("insecure production configuration: " + "; ".join(problems))
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide settings singleton."""
    return Settings()
