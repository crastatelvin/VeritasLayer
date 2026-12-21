"""Hypothesis property tests for small invariants."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from veritas_api.middleware import _REQUEST_ID_RE

ROOT = Path(__file__).resolve().parents[3]


def _load_migrate() -> ModuleType:
    spec = importlib.util.spec_from_file_location("vl_migrate", ROOT / "db" / "migrate.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@settings(max_examples=100)
@given(st.text(alphabet=st.characters(blacklist_characters=";'\"$-\n"), max_size=200))
def test_plain_sql_without_special_tokens_is_one_statement(text: str) -> None:
    migrate = _load_migrate()
    stripped = text.strip()
    statements = migrate.split_statements(text)
    if not stripped:
        assert statements == []
    else:
        assert len(statements) == 1
        assert statements[0] == stripped


@settings(max_examples=100)
@given(st.text(alphabet="abcdef0123456789._-", min_size=1, max_size=100))
def test_generated_request_ids_are_accepted(suffix: str) -> None:
    assert _REQUEST_ID_RE.match(f"req_{suffix}") is not None


@pytest.mark.parametrize("value", ["0\n", "id\r\nX-Injected: 1", "with space", "x" * 129])
def test_request_id_regex_rejects_unsafe_values(value: str) -> None:
    assert _REQUEST_ID_RE.match(value) is None


@given(st.text(max_size=100))
def test_request_id_regex_rejects_anything_outside_safe_alphabet(value: str) -> None:
    allowed = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-")
    is_safe = bool(value) and len(value) <= 128 and all(ch in allowed for ch in value)
    assert bool(_REQUEST_ID_RE.match(value)) == is_safe
