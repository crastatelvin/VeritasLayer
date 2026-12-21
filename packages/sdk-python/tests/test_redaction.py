"""Redaction v2 tests, including the labelled PII corpus gate."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from veritaslayer.redaction import (
    CustomRule,
    RedactionConfig,
    RedactionError,
    is_sensitive_key,
    redact_json,
)

CORPUS = json.loads(
    (Path(__file__).parent / "corpus" / "pii_corpus.json").read_text(encoding="utf-8")
)


@pytest.mark.parametrize("case", CORPUS, ids=[case["id"] for case in CORPUS])
def test_pii_corpus_zero_leaks(case: dict) -> None:
    result = redact_json(case["input"])
    serialized = json.dumps(result.value)
    for forbidden in case["forbidden"]:
        assert forbidden not in serialized, f"{case['id']}: leaked {forbidden!r}"
    for kind in case["kinds"]:
        assert result.findings.get(kind, 0) >= 1, f"{case['id']}: expected a {kind} finding"
    for kept in case.get("kept", []):
        assert kept in serialized, f"{case['id']}: expected {kept!r} to be kept"


@pytest.mark.parametrize(
    "key",
    [
        "api_key",
        "apiKey",
        "X-Api-Key",
        "authorization",
        "Authorization",
        "password",
        "hashed_password",
        "client_secret",
        "access_token",
        "refresh_token",
        "set-cookie",
        "private_key",
        "secret",
    ],
)
def test_sensitive_key_names(key: str) -> None:
    assert is_sensitive_key(key)


@pytest.mark.parametrize(
    "key", ["token_count", "prompt_tokens", "completion_tokens", "email", "summary", "cookie_count"]
)
def test_benign_key_names(key: str) -> None:
    assert not is_sensitive_key(key)


def test_original_input_is_not_mutated() -> None:
    original = {"api_key": "placeholder-not-a-secret", "items": [{"email": "a@b.test"}]}
    snapshot = json.dumps(original, sort_keys=True)
    redact_json(original)
    assert json.dumps(original, sort_keys=True) == snapshot


def test_mask_mode_keeps_last_four() -> None:
    result = redact_json(
        {"email": "alice@example.com"},
        RedactionConfig(modes={"email": "mask"}),
    )
    masked = result.value["email"]
    assert masked.endswith(".com")
    assert masked.startswith("*")
    assert "alice" not in masked


def test_short_values_are_fully_redacted_in_mask_mode() -> None:
    rule = CustomRule(name="pin", pattern=re.compile(r"\b\d{4}\b"))
    result = redact_json(
        {"code": "1234"}, RedactionConfig(custom_rules=(rule,), modes={"pin": "mask"})
    )
    assert result.value["code"] == "[REDACTED:pin]"


def test_balanced_preset_masks_email_and_redacts_secrets() -> None:
    result = redact_json(
        {"email": "alice@example.com", "api_key": "sk-abcdefghijklmnopqrstuvwx"},
        RedactionConfig(preset="balanced"),
    )
    assert result.value["email"] != "alice@example.com"
    assert result.value["email"].endswith(".com")
    assert result.value["api_key"] == "[REDACTED:sensitive]"


def test_off_preset_leaves_values_unchanged() -> None:
    payload = {"email": "alice@example.com", "api_key": "sk-abcdefghijklmnopqrstuvwx"}
    assert redact_json(payload, RedactionConfig(preset="off")).value == payload


def test_hash_mode_is_deterministic_and_pepper_dependent() -> None:
    pepper = b"tenant-pepper"
    config = RedactionConfig(modes={"email": "hash"}, hash_pepper=pepper)
    first = redact_json({"email": "alice@example.com"}, config).value["email"]
    second = redact_json({"email": "alice@example.com"}, config).value["email"]
    other = redact_json(
        {"email": "alice@example.com"}, RedactionConfig(modes={"email": "hash"}, hash_pepper=b"x")
    ).value["email"]

    assert first == second
    assert first.startswith("h_")
    assert first != other
    assert "alice" not in first


def test_hash_mode_requires_pepper() -> None:
    with pytest.raises(RedactionError, match="hash_pepper"):
        redact_json({"email": "a@b.test"}, RedactionConfig(modes={"email": "hash"}))


def test_allow_paths_preserve_selected_fields() -> None:
    payload = {
        "public_contact": "alice@example.com",
        "private_contact": "bob@example.com",
        "nested": {"api_key": "sk-abcdefghijklmnopqrstuvwx"},
    }
    config = RedactionConfig(allow_paths=frozenset({"public_contact", "nested"}))
    result = redact_json(payload, config)
    assert result.value["public_contact"] == "alice@example.com"
    assert result.value["private_contact"] != "bob@example.com"
    # Allow-listing a path exempts its whole subtree; everything else is still redacted.
    assert result.value["nested"]["api_key"] == "sk-abcdefghijklmnopqrstuvwx"


def test_custom_rule_is_applied() -> None:
    rule = CustomRule(name="employee_id", pattern=re.compile(r"EMP-\d{6}"))
    result = redact_json({"note": "owner EMP-123456"}, RedactionConfig(custom_rules=(rule,)))
    assert result.value["note"] == "owner [REDACTED:employee_id]"
    assert result.findings == {"employee_id": 1}


def test_invalid_custom_rule_rejected() -> None:
    with pytest.raises(RedactionError, match="lowercase"):
        CustomRule(name="Bad Name", pattern=re.compile(r"x"))
    with pytest.raises(RedactionError, match="compiled"):
        CustomRule(name="ok", pattern="not-compiled")  # type: ignore[arg-type]


def test_invalid_configs_are_rejected() -> None:
    with pytest.raises(RedactionError, match="unknown preset"):
        RedactionConfig(preset="paranoid")
    with pytest.raises(RedactionError, match="invalid mode"):
        RedactionConfig(modes={"email": "shred"})
    with pytest.raises(RedactionError, match="max_depth"):
        RedactionConfig(max_depth=0)


def test_max_depth_is_enforced() -> None:
    deep: dict[str, object] = {"value": "ok"}
    for _ in range(10):
        deep = {"nested": deep}
    with pytest.raises(RedactionError, match="maximum redaction depth"):
        redact_json(deep, RedactionConfig(max_depth=3))


def test_findings_count_without_values() -> None:
    result = redact_json({"a": "x@y.test", "b": ["z@w.test", "x@y.test"]})
    assert result.findings == {"email": 3}
    assert all(isinstance(count, int) for count in result.findings.values())


@pytest.mark.parametrize("char", ["x", "a", "1", ":", "A1:"])
def test_long_strings_are_scanned_in_linear_time(char: str) -> None:
    """A 200 KiB run must not trigger catastrophic backtracking (was O(n^2) for email)."""
    import time

    payload = {"blob": char * (200 * 1024)}
    started = time.perf_counter()
    result = redact_json(payload)
    elapsed = time.perf_counter() - started
    assert elapsed < 2.0, f"redaction took {elapsed:.2f}s on a 200 KiB run of {char!r}"
    assert len(result.value["blob"]) > 0
