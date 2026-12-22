"""Sandboxed CEL engine: truth table, cache, cost limits, timeout and escapes."""

from __future__ import annotations

from typing import Any

import pytest

from veritas_api.policy import (
    CelEngine,
    CelLimits,
    PolicyCompileError,
    PolicyEvaluationError,
    PolicyLimitError,
    PolicyTimeoutError,
)


def _context(**overrides: Any) -> dict[str, Any]:
    context: dict[str, Any] = {
        "agent": {"name": "triage", "risk_class": "high", "metadata": {"tier": "core"}},
        "decision": {
            "type": "refund",
            "outcome": "approve",
            "amount_usd": 600.0,
            "attributes": {"channel": "web"},
        },
        "actor": {"id": "user-1", "role": "requester"},
        "environment": "production",
        "request": {"mode": "write"},
    }
    context.update(overrides)
    return context


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ('decision.type == "refund"', True),
        ('decision.type == "chargeback"', False),
        ("decision.amount_usd > 500.0", True),
        ("decision.amount_usd > 600.0", False),
        ('agent.risk_class in ["high", "critical"]', True),
        ('agent.risk_class in ["minimal", "limited"]', False),
        ('decision.type == "refund" && decision.amount_usd >= 600.0', True),
        ('decision.type == "refund" && agent.risk_class == "minimal"', False),
        ('decision.type == "refund" || agent.risk_class == "minimal"', True),
        ('!(agent.risk_class == "low")', True),
        ("has(decision.outcome)", True),
        ("has(decision.missing)", False),
        ('has(agent.metadata.tier) && agent.metadata.tier == "core"', True),
        ("size(request) == 1", True),
        ('"refund".startsWith("ref")', True),
        ('decision.type.matches("^ref")', True),
        ("1 + 2 * 3 == 7", True),
        ("[1, 2, 3].all(x, x > 0)", True),
        ("[1, 2, 3].exists(x, x > 2)", True),
        ("[1, 1, 2].exists_one(x, x == 2)", True),
        ("[1, 2, 3].filter(x, x > 1).size() == 2", True),
        ("[1, 2, 3].map(x, x * 2)[2] == 6", True),
        ("decision.amount_usd > 500.0 ? true : false", True),
        ('"yes" == "no" ? true : false', False),
        ('environment == "production"', True),
        ('request.mode == "write"', True),
        ('actor.role == "requester"', True),
        ('decision.attributes["channel"] == "web"', True),
        ("1 == 1 && 2 == 2 && 3 == 3", True),
    ],
)
def test_truth_table(source: str, expected: bool) -> None:
    # Semantics test: a generous timeout keeps a loaded CI machine from turning
    # this into a timeout test (the timeout path has its own dedicated test).
    cel = CelEngine(CelLimits(timeout_ms=1000.0))
    assert cel.evaluate(cel.compile(source), _context()) is expected


def test_compiled_expression_metadata() -> None:
    cel = CelEngine()
    compiled = cel.compile('decision.type == "refund"')
    assert compiled.source == 'decision.type == "refund"'
    assert compiled.nodes >= 1
    assert compiled.depth >= 1
    assert compiled.macros == 0
    macro = cel.compile("[1, 2].all(x, x > 0)")
    assert macro.macros == 1


@pytest.mark.parametrize(
    ("source", "code"),
    [
        ("1 +", "cel_compile_error"),
        ("decision.type ==", "cel_compile_error"),
        ("[1, 2", "cel_compile_error"),
        ("'unterminated", "cel_compile_error"),
        ('decision.type == "refund" ? true', "cel_compile_error"),
    ],
)
def test_compile_errors(source: str, code: str) -> None:
    cel = CelEngine()
    with pytest.raises(PolicyCompileError) as excinfo:
        cel.compile(source)
    assert excinfo.value.code == code
    assert excinfo.value.path == "when"


def test_compile_rejects_blank_and_control_characters() -> None:
    cel = CelEngine()
    for source in ("", " \t\n ", "true\x00", "true\x1b"):
        with pytest.raises(PolicyCompileError):
            cel.compile(source)
    with pytest.raises(PolicyCompileError):
        cel.compile(123)  # type: ignore[arg-type]


def test_compile_rejects_long_expression() -> None:
    cel = CelEngine(CelLimits(max_expression_chars=20))
    with pytest.raises(PolicyLimitError) as excinfo:
        cel.compile('decision.type == "refund"')
    assert "characters" in str(excinfo.value)


def test_compile_rejects_ast_size_depth_and_macros() -> None:
    with pytest.raises(PolicyLimitError) as excinfo:
        CelEngine(CelLimits(max_ast_nodes=8)).compile("1 + 2 + 3 + 4 == 10")
    assert "AST nodes" in str(excinfo.value)

    with pytest.raises(PolicyLimitError) as excinfo:
        CelEngine(CelLimits(max_ast_depth=5)).compile("((((((1 + 1)))))) == 2")
    assert "depth" in str(excinfo.value)

    with pytest.raises(PolicyLimitError) as excinfo:
        CelEngine(CelLimits(max_macros=1)).compile(
            "[1, 2].all(x, x > 0) && [3, 4].exists(y, y > 3)"
        )
    assert "macros" in str(excinfo.value)


def test_compile_cache_and_eviction() -> None:
    cel = CelEngine(CelLimits(max_cache_entries=2))
    first = cel.compile('decision.type == "refund"')
    again = cel.compile('decision.type == "refund"')
    assert first is again
    assert (cel.cache_hits, cel.cache_misses) == (1, 1)

    cel.compile("1 == 1")
    cel.compile("2 == 2")
    assert len(cel._cache) == 2
    cel.compile('decision.type == "refund"')
    assert (cel.cache_hits, cel.cache_misses) == (1, 4)


def test_non_bool_result_is_rejected() -> None:
    cel = CelEngine()
    for source in ("1", "decision.type", "[1, 2]", "decision.amount_usd"):
        compiled = cel.compile(source)
        with pytest.raises(PolicyEvaluationError) as excinfo:
            cel.evaluate(compiled, _context())
        assert "must return bool" in str(excinfo.value)


@pytest.mark.parametrize(
    "source",
    [
        "decision.missing == 1",
        "decision.amount_usd > 500.0",
        "1 / 0 == 1",
        'decision.type + 1 == "x"',
    ],
)
def test_runtime_errors_are_normalized(source: str) -> None:
    cel = CelEngine()
    compiled = cel.compile(source)
    context = _context()
    context["decision"].pop("amount_usd")
    with pytest.raises(PolicyEvaluationError) as excinfo:
        cel.evaluate(compiled, context)
    assert excinfo.value.code == "cel_evaluation_error"


def test_timeout_enforced() -> None:
    cel = CelEngine(CelLimits(timeout_ms=0.0))
    compiled = cel.compile("1 + 1 == 2")
    with pytest.raises(PolicyTimeoutError) as excinfo:
        cel.evaluate(compiled, _context())
    assert excinfo.value.code == "cel_timeout"


def test_context_limits() -> None:
    cel = CelEngine(CelLimits(max_list_items=2))
    compiled = cel.compile("size(request.items) >= 0")
    with pytest.raises(PolicyLimitError) as excinfo:
        cel.evaluate(compiled, _context(request={"items": [1, 2, 3]}))
    assert "list at context.request.items" in str(excinfo.value)

    cel = CelEngine(CelLimits(max_context_depth=2))
    with pytest.raises(PolicyLimitError):
        cel.evaluate(compiled, _context(request={"items": [1]}))

    cel = CelEngine(CelLimits(max_context_bytes=64))
    with pytest.raises(PolicyLimitError) as excinfo:
        cel.evaluate(cel.compile("true"), _context())
    assert "bytes" in str(excinfo.value)

    cel = CelEngine()
    with pytest.raises(PolicyEvaluationError):
        cel.evaluate(cel.compile("true"), _context(request={"bad": object()}))
    with pytest.raises(PolicyEvaluationError):
        cel.evaluate(cel.compile("true"), _context(request={1: "int-key"}))  # type: ignore[dict-item]
    with pytest.raises(PolicyEvaluationError):
        cel.evaluate(cel.compile("true"), [])  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "source",
    [
        '__import__("os").system("id") == ""',
        'open("/etc/passwd") == ""',
        'eval("1") == 1',
        'exec("x = 1") == 1',
        'getattr(decision, "type") == "refund"',
        "globals() == {}",
        'os.system("true") == 0',
        'decision.__class__ == "x"',
        'decision.type.__class__ == "x"',
        'decision["__class__"] == "x"',
        'sys.modules["os"] == 1',
        'compile("1", "x", "eval") == 1',
    ],
)
def test_sandbox_blocks_host_access(source: str) -> None:
    cel = CelEngine()
    compiled = cel.compile(source)  # may fail at compile time
    with pytest.raises(PolicyEvaluationError):
        cel.evaluate(compiled, _context())


def test_string_literal_mentioning_builtin_is_not_code() -> None:
    cel = CelEngine()
    assert cel.evaluate(cel.compile('"__import__" == "__import__"'), _context()) is True


def test_evaluation_never_mutates_context() -> None:
    cel = CelEngine()
    context = _context()
    before = repr(context)
    compiled = cel.compile(
        "[1, 2, 3].map(x, x * 2) == [2, 4, 6] && decision.attributes.channel == 'web'"
    )
    assert cel.evaluate(compiled, context) is True
    assert repr(context) == before
    assert isinstance(context["decision"]["attributes"], dict)
