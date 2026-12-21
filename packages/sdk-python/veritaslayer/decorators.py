"""``@AuditTrace`` decorator for sync and async functions.

If a trace is already active the decorated call becomes a child span (nested
spans get parent IDs automatically); otherwise it opens a trace and a root span.
The decorated function's return value and exceptions are never changed.
"""

from __future__ import annotations

import functools
import inspect
from collections.abc import Callable
from typing import Any, TypeVar

from .client import VeritasClient
from .context import get_current_trace

F = TypeVar("F", bound=Callable[..., Any])


def AuditTrace(
    client: VeritasClient,
    *,
    agent: str | None = None,
    agent_version: str | None = None,
    decision_type: str | None = None,
    capture: str | None = None,
) -> Callable[[F], F]:
    """Capture a trace + span around a function (or a child span when nested)."""
    if capture is not None and capture not in ("full", "metadata"):
        raise ValueError("capture must be 'full' or 'metadata'")

    def decorate(func: F) -> F:
        if inspect.isgeneratorfunction(func) or inspect.isasyncgenfunction(func):
            raise TypeError("@AuditTrace does not support generator functions")
        effective_capture = capture or client.config.capture
        attributes: dict[str, Any] = {}
        if agent is not None:
            attributes["agent"] = agent
        if agent_version is not None:
            attributes["agent_version"] = agent_version

        def capture_input(span: Any, args: tuple[Any, ...], kwargs: dict[str, Any]) -> None:
            if effective_capture == "full":
                span.record(input={"args": list(args), "kwargs": kwargs}, attributes=attributes)

        def capture_output(span: Any, result: Any) -> None:
            if effective_capture == "full":
                span.record(output=result)

        if inspect.iscoroutinefunction(func):

            @functools.wraps(func)
            async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
                if get_current_trace() is not None:
                    with client.span("chain", func.__qualname__) as span:
                        capture_input(span, args, kwargs)
                        result = await func(*args, **kwargs)
                        capture_output(span, result)
                        return result
                with (
                    client.trace(name=func.__qualname__),
                    client.span("agent", func.__qualname__) as span,
                ):
                    capture_input(span, args, kwargs)
                    result = await func(*args, **kwargs)
                    capture_output(span, result)
                    if decision_type is not None:
                        client.record_decision(
                            decision_type,
                            outcome="executed",
                            attributes={"function": func.__qualname__},
                        )
                    return result

            return async_wrapper  # type: ignore[return-value]

        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            if get_current_trace() is not None:
                with client.span("chain", func.__qualname__) as span:
                    capture_input(span, args, kwargs)
                    result = func(*args, **kwargs)
                    capture_output(span, result)
                    return result
            with (
                client.trace(name=func.__qualname__),
                client.span("agent", func.__qualname__) as span,
            ):
                capture_input(span, args, kwargs)
                result = func(*args, **kwargs)
                capture_output(span, result)
                if decision_type is not None:
                    client.record_decision(
                        decision_type,
                        outcome="executed",
                        attributes={"function": func.__qualname__},
                    )
                return result

        return wrapper  # type: ignore[return-value]

    return decorate
