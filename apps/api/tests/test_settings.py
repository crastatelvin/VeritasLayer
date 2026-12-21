"""Settings validation tests."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from veritas_api.settings import Settings


def test_development_defaults_are_safe_and_local() -> None:
    settings = Settings(_env_file=None)
    assert settings.llm_provider == "none"
    assert settings.is_production is False
    assert settings.cors_origin_list == ["http://127.0.0.1:5173"]
    assert settings.llm_fallback_list == []


def test_lists_are_parsed_from_comma_separated_strings() -> None:
    settings = Settings(
        _env_file=None,
        cors_origins="https://a.example, https://b.example/",
        llm_fallbacks="anthropic, openai_compatible",
    )
    assert settings.cors_origin_list == ["https://a.example", "https://b.example"]
    assert settings.llm_fallback_list == ["anthropic", "openai_compatible"]


def test_production_refuses_insecure_defaults() -> None:
    with pytest.raises(ValidationError) as exc_info:
        Settings(_env_file=None, env="production")
    message = str(exc_info.value)
    assert "VERITAS_SESSION_SECRET" in message
    assert "VERITAS_API_KEY_PEPPER" in message
    assert "VERITAS_COOKIE_SECURE" in message
    assert "VERITAS_ALLOW_LOCAL_KEYS" in message


def test_production_refuses_debug_and_wildcard_cors() -> None:
    with pytest.raises(ValidationError) as exc_info:
        Settings(
            _env_file=None,
            env="production",
            debug=True,
            session_secret="s" * 40,
            api_key_pepper="p" * 40,
            cookie_secure=True,
            allow_local_keys=True,
            cors_origins="*",
        )
    message = str(exc_info.value)
    assert "VERITAS_DEBUG" in message
    assert "VERITAS_CORS_ORIGINS" in message


def test_production_accepts_explicit_secure_configuration() -> None:
    settings = Settings(
        _env_file=None,
        env="production",
        session_secret="s" * 40,
        api_key_pepper="p" * 40,
        cookie_secure=True,
        allow_local_keys=True,
        cors_origins="https://app.veritaslayer.dev",
    )
    assert settings.is_production is True
