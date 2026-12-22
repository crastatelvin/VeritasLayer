"""Sandboxed CEL compilation, caching and evaluation for policy rules.

Policy ``when`` expressions run through ``cel-python`` with no custom functions
and no access to the host process: identifiers resolve only from the supplied
evaluation context, and the adapter converts plain JSON data into CEL values.
Cost is bounded on both sides of evaluation:

* before running, the expression source, AST size/depth and macro count are
  checked, and the serialized context is bounded in bytes, nesting depth and
  list length;
* during/after running, wall-clock time is compared to ``timeout_ms``.

Python ``eval`` is never used.
"""

from __future__ import annotations

import json
import time
from collections.abc import Mapping
from dataclasses import dataclass
from threading import Lock
from typing import Any

import celpy
from celpy.adapter import json_to_cel
from celpy.celtypes import BoolType
from lark import Token, Tree

__all__ = [
    "CelEngine",
    "CelLimits",
    "CompiledExpression",
    "PolicyCelError",
    "PolicyCompileError",
    "PolicyEvaluationError",
    "PolicyLimitError",
    "PolicyTimeoutError",
]

_MACRO_NAMES = frozenset({"all", "exists", "exists_one", "map", "filter"})


class PolicyCelError(Exception):
    """Base class for CEL compilation/evaluation failures (not a truth value)."""

    code = "cel_error"
    path = "when"

    def __init__(self, message: str, *, code: str | None = None, path: str | None = None) -> None:
        self.detail = message
        if code is not None:
            self.code = code
        if path is not None:
            self.path = path
        super().__init__(message)


class PolicyCompileError(PolicyCelError):
    code = "cel_compile_error"


class PolicyEvaluationError(PolicyCelError):
    code = "cel_evaluation_error"


class PolicyLimitError(PolicyCelError):
    code = "cel_limit_exceeded"


class PolicyTimeoutError(PolicyEvaluationError):
    code = "cel_timeout"


@dataclass(frozen=True)
class CelLimits:
    """Bounds that keep policy evaluation deterministic and cheap."""

    max_expression_chars: int = 2000
    max_ast_nodes: int = 250
    max_ast_depth: int = 40
    max_macros: int = 8
    max_context_bytes: int = 64 * 1024
    max_context_depth: int = 8
    max_list_items: int = 500
    max_cache_entries: int = 512
    timeout_ms: float = 10.0


class CompiledExpression:
    """A compiled CEL program plus static cost metadata."""

    __slots__ = ("depth", "macros", "nodes", "program", "source")

    def __init__(
        self,
        *,
        source: str,
        program: Any,
        nodes: int,
        depth: int,
        macros: int,
    ) -> None:
        self.source = source
        self.program = program
        self.nodes = nodes
        self.depth = depth
        self.macros = macros


def _analyze(tree: Tree[Token]) -> tuple[int, int, int]:
    """Count AST nodes, maximum depth and comprehension-macro invocations."""
    nodes = 0
    max_depth = 0
    macros = 0
    stack: list[tuple[Tree[Token], int]] = [(tree, 1)]
    while stack:
        node, depth = stack.pop()
        nodes += 1
        if depth > max_depth:
            max_depth = depth
        data = node.data
        if data == "member_dot_arg":
            for child in node.children:
                if isinstance(child, Token) and child.value in _MACRO_NAMES:
                    macros += 1
                    break
        for child in node.children:
            if isinstance(child, Tree):
                stack.append((child, depth + 1))
    return nodes, max_depth, macros


def _check_context(value: Any, limits: CelLimits, path: str = "context", depth: int = 0) -> None:
    if depth > limits.max_context_depth:
        raise PolicyLimitError(
            f"evaluation context nesting exceeds {limits.max_context_depth} levels at {path}"
        )
    if isinstance(value, Mapping):
        for key, item in value.items():
            if not isinstance(key, str):
                raise PolicyEvaluationError("evaluation context keys must be strings")
            _check_context(item, limits, f"{path}.{key}", depth + 1)
    elif isinstance(value, list):
        if len(value) > limits.max_list_items:
            raise PolicyLimitError(
                f"list at {path} has {len(value)} items (limit {limits.max_list_items})"
            )
        for index, item in enumerate(value):
            _check_context(item, limits, f"{path}[{index}]", depth + 1)


class CelEngine:
    """Compiles and evaluates policy expressions with a per-source cache."""

    def __init__(self, limits: CelLimits | None = None) -> None:
        self._limits = limits or CelLimits()
        self._env = celpy.Environment()
        self._cache: dict[str, CompiledExpression] = {}
        self._lock = Lock()
        self.cache_hits = 0
        self.cache_misses = 0

    @property
    def limits(self) -> CelLimits:
        return self._limits

    def compile(self, source: str) -> CompiledExpression:
        """Compile ``source`` (cached) or raise :class:`PolicyCompileError`."""
        limits = self._limits
        if not isinstance(source, str) or not source.strip():
            raise PolicyCompileError("expression must be a non-empty string")
        if len(source) > limits.max_expression_chars:
            raise PolicyLimitError(
                f"expression is {len(source)} characters (limit {limits.max_expression_chars})"
            )
        if "\x00" in source or any(ord(ch) < 0x20 and ch not in "\t\n\r" for ch in source):
            raise PolicyCompileError("expression contains a control character")
        with self._lock:
            cached = self._cache.get(source)
            if cached is not None:
                self.cache_hits += 1
                return cached
        try:
            tree = self._env.compile(source)
        except Exception as exc:  # celpy raises parser errors and lark errors
            raise PolicyCompileError(f"invalid CEL expression: {exc}") from exc
        nodes, depth, macros = _analyze(tree)
        if nodes > limits.max_ast_nodes:
            raise PolicyLimitError(
                f"expression has {nodes} AST nodes (limit {limits.max_ast_nodes})"
            )
        if depth > limits.max_ast_depth:
            raise PolicyLimitError(f"expression depth {depth} exceeds limit {limits.max_ast_depth}")
        if macros > limits.max_macros:
            raise PolicyLimitError(f"expression uses {macros} macros (limit {limits.max_macros})")
        try:
            program = self._env.program(tree)
        except Exception as exc:  # pragma: no cover - compile already validated syntax
            raise PolicyCompileError(f"cannot compile CEL expression: {exc}") from exc
        compiled = CompiledExpression(
            source=source, program=program, nodes=nodes, depth=depth, macros=macros
        )
        with self._lock:
            self._cache[source] = compiled
            self.cache_misses += 1
            # Keep the cache bounded: expressions are small, but drafts are unbounded.
            while len(self._cache) > max(1, limits.max_cache_entries):
                self._cache.pop(next(iter(self._cache)))
        return compiled

    def evaluate(self, compiled: CompiledExpression, context: Mapping[str, Any]) -> bool:
        """Evaluate a compiled expression against a JSON-like context."""
        limits = self._limits
        if not isinstance(context, Mapping):
            raise PolicyEvaluationError("evaluation context must be a mapping")
        payload = dict(context)
        _check_context(payload, limits)
        try:
            encoded = json.dumps(
                payload, ensure_ascii=False, separators=(",", ":"), default=_reject
            )
        except (TypeError, ValueError) as exc:
            raise PolicyEvaluationError(
                f"evaluation context is not JSON-serializable: {exc}"
            ) from exc
        if len(encoded.encode("utf-8")) > limits.max_context_bytes:
            raise PolicyLimitError(f"evaluation context exceeds {limits.max_context_bytes} bytes")
        started = time.perf_counter()
        try:
            activation = json_to_cel(payload)
            result = compiled.program.evaluate(activation)
        except Exception as exc:
            raise PolicyEvaluationError(f"CEL evaluation failed: {exc}") from exc
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        if elapsed_ms > limits.timeout_ms:
            raise PolicyTimeoutError(
                f"CEL evaluation took {elapsed_ms:.2f} ms (limit {limits.timeout_ms} ms)"
            )
        if not isinstance(result, BoolType):
            raise PolicyEvaluationError(
                f"CEL expression must return bool, got {type(result).__name__}"
            )
        return bool(result)


def _reject(value: Any) -> Any:
    raise TypeError(f"unsupported value of type {type(value).__name__}")
