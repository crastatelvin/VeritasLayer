"""LangChain / LangGraph callback handler (opt-in, failure-isolated).

Maps LLM, tool and retriever callbacks to VeritasLayer spans inside the active
trace. Every callback swallows capture errors so it can never break the chain.
"""

from __future__ import annotations

import contextlib
from typing import Any


def _base_class() -> type:
    try:
        from langchain_core.callbacks import BaseCallbackHandler  # type: ignore[import-not-found]

        return BaseCallbackHandler  # type: ignore[no-any-return]
    except Exception:  # pragma: no cover - exercised only without the dependency
        return object


def create_langchain_handler(vl: Any) -> Any:
    """Build a callback handler bound to ``vl`` (subclasses BaseCallbackHandler if installed)."""
    base = _base_class()

    class VeritasCallbackHandler(base):  # type: ignore[misc, valid-type]
        """Records LangChain LLM/tool/retriever runs as spans."""

        def __init__(self) -> None:
            with contextlib.suppress(Exception):
                super().__init__()
            self._managers: dict[str, Any] = {}

        def _start(self, run_id: Any, kind: str, name: str, attributes: dict[str, Any]) -> None:
            if str(run_id) in self._managers:
                return
            with contextlib.suppress(Exception):
                manager = vl.span(kind, name)
                span = manager.__enter__()
                span.record(attributes=attributes)
                self._managers[str(run_id)] = manager

        def _end(self, run_id: Any, *, output: Any = None, error: Any = None) -> None:
            manager = self._managers.pop(str(run_id), None)
            if manager is None:
                return
            with contextlib.suppress(Exception):
                if error is not None:
                    manager.__exit__(type(error), error, error.__traceback__)
                else:
                    manager.__exit__(None, None, None)

        # --- LLM ---
        def on_llm_start(
            self, serialized: Any, prompts: Any, *, run_id: Any, **kwargs: Any
        ) -> None:
            name = (serialized or {}).get("name") or "llm"
            self._start(run_id, "llm", str(name), {"prompts": prompts})

        def on_chat_model_start(
            self, serialized: Any, messages: Any, *, run_id: Any, **kwargs: Any
        ) -> None:
            name = (serialized or {}).get("name") or "chat_model"
            self._start(run_id, "llm", str(name), {"messages": messages})

        def on_llm_end(self, response: Any, *, run_id: Any, **kwargs: Any) -> None:
            self._end(run_id, output=getattr(response, "generations", None))

        def on_llm_error(self, error: Any, *, run_id: Any, **kwargs: Any) -> None:
            self._end(run_id, error=error)

        # --- tools ---
        def on_tool_start(
            self, serialized: Any, input_str: str, *, run_id: Any, **kwargs: Any
        ) -> None:
            name = (serialized or {}).get("name") or "tool"
            self._start(run_id, "tool", str(name), {"input": input_str})

        def on_tool_end(self, output: Any, *, run_id: Any, **kwargs: Any) -> None:
            self._end(run_id, output=output)

        def on_tool_error(self, error: Any, *, run_id: Any, **kwargs: Any) -> None:
            self._end(run_id, error=error)

        # --- retrievers ---
        def on_retriever_start(
            self, serialized: Any, query: str, *, run_id: Any, **kwargs: Any
        ) -> None:
            name = (serialized or {}).get("name") or "retriever"
            self._start(run_id, "retrieval", str(name), {"query": query})

        def on_retriever_end(self, documents: Any, *, run_id: Any, **kwargs: Any) -> None:
            self._end(run_id, output=documents)

        def on_retriever_error(self, error: Any, *, run_id: Any, **kwargs: Any) -> None:
            self._end(run_id, error=error)

    return VeritasCallbackHandler()
