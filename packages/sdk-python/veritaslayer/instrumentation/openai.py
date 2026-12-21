"""OpenAI SDK auto-instrumentation (opt-in, failure-isolated).

Patches ``Completions.create`` and ``AsyncCompletions.create`` to open an ``llm``
span inside the active trace and record the model, messages, output and token
usage. Capture failures are swallowed: the wrapped call always behaves exactly
like the original.
"""

from __future__ import annotations

import contextlib
import functools
from collections.abc import Callable
from typing import Any

from ..context import get_current_trace


def _response_content(response: Any) -> Any:
    try:
        choices = response.choices if hasattr(response, "choices") else response["choices"]
        first = choices[0]
        message = first.message if hasattr(first, "message") else first["message"]
        return message.content if hasattr(message, "content") else message["content"]
    except AttributeError, IndexError, KeyError, TypeError:
        return None


def _usage(response: Any) -> dict[str, int]:
    usage = getattr(response, "usage", None)
    if usage is None:
        return {}
    prompt = getattr(usage, "prompt_tokens", None)
    completion = getattr(usage, "completion_tokens", None)
    result: dict[str, int] = {}
    if isinstance(prompt, int):
        result["input_tokens"] = prompt
    if isinstance(completion, int):
        result["output_tokens"] = completion
    return result


def _attributes(response: Any, kwargs: dict[str, Any]) -> dict[str, Any]:
    model = getattr(response, "model", None) or kwargs.get("model")
    attributes: dict[str, Any] = {"provider": "openai"}
    if model is not None:
        attributes["model"] = model
    attributes.update(_usage(response))
    return attributes


def _capture_input(span: Any, kwargs: dict[str, Any]) -> None:
    span.record(
        input={
            "model": kwargs.get("model"),
            "messages": kwargs.get("messages"),
            "temperature": kwargs.get("temperature"),
        }
    )


def _capture_completion(manager: Any, span: Any, response: Any, kwargs: dict[str, Any]) -> None:
    with contextlib.suppress(Exception):
        span.record(output=_response_content(response), attributes=_attributes(response, kwargs))
    with contextlib.suppress(Exception):
        manager.__exit__(None, None, None)


def _capture_failure(manager: Any, exc: BaseException) -> None:
    with contextlib.suppress(Exception):
        manager.__exit__(type(exc), exc, exc.__traceback__)


def wrap_sync(vl: Any, original: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(original)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        if get_current_trace() is None:
            return original(*args, **kwargs)
        try:
            manager = vl.span("llm", "openai.chat.completions")
            span = manager.__enter__()
        except Exception:
            return original(*args, **kwargs)
        with contextlib.suppress(Exception):
            _capture_input(span, kwargs)
        try:
            response = original(*args, **kwargs)
        except BaseException as exc:
            _capture_failure(manager, exc)
            raise
        _capture_completion(manager, span, response, kwargs)
        return response

    return wrapper


def wrap_async(vl: Any, original: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(original)
    async def wrapper(*args: Any, **kwargs: Any) -> Any:
        if get_current_trace() is None:
            return await original(*args, **kwargs)
        try:
            manager = vl.span("llm", "openai.chat.completions")
            span = manager.__enter__()
        except Exception:
            return await original(*args, **kwargs)
        with contextlib.suppress(Exception):
            _capture_input(span, kwargs)
        try:
            response = await original(*args, **kwargs)
        except BaseException as exc:
            _capture_failure(manager, exc)
            raise
        _capture_completion(manager, span, response, kwargs)
        return response

    return wrapper


def instrument_openai(
    vl: Any,
    patched: set[str],
    *,
    completions_cls: Any = None,
    async_completions_cls: Any = None,
) -> bool:
    """Patch the OpenAI chat completions classes. Returns False when unavailable."""
    if completions_cls is None or async_completions_cls is None:
        try:
            from openai.resources.chat.completions import (  # type: ignore[import-not-found]
                AsyncCompletions,
                Completions,
            )
        except Exception:
            return False
        completions_cls = completions_cls or Completions
        async_completions_cls = async_completions_cls or AsyncCompletions
    try:
        if "openai.sync" not in patched:
            completions_cls.create = wrap_sync(vl, completions_cls.create)
            patched.add("openai.sync")
        if "openai.async" not in patched:
            async_completions_cls.create = wrap_async(vl, async_completions_cls.create)
            patched.add("openai.async")
    except Exception:
        return False
    return True
