"""Opt-in auto-instrumentation for common agent frameworks.

``vl.instrument()`` patches what is importable and never raises: missing
frameworks are skipped and capture failures never break the application.
"""

from __future__ import annotations

import importlib.util
from typing import Any

from .langchain import create_langchain_handler
from .openai import instrument_openai

_PATCHED: set[str] = set()


def instrument(vl: Any, frameworks: tuple[str, ...] | None = None) -> dict[str, Any]:
    """Enable instrumentation; returns what was installed (empty when nothing applies)."""
    requested = set(frameworks) if frameworks else {"openai", "langchain"}
    installed: dict[str, Any] = {}
    if "openai" in requested and instrument_openai(vl, _PATCHED):
        installed["openai"] = True
    if "langchain" in requested and importlib.util.find_spec("langchain_core") is not None:
        installed["langchain"] = create_langchain_handler(vl)
    return installed


__all__ = ["create_langchain_handler", "instrument", "instrument_openai"]
