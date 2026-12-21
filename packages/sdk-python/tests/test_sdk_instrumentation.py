"""Tests for SDK auto-instrumentation (OpenAI wrapper, LangChain handler)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from veritaslayer import AuditTrace, VeritasClient
from veritaslayer.context import get_current_trace
from veritaslayer.instrumentation import instrument
from veritaslayer.instrumentation.langchain import create_langchain_handler
from veritaslayer.instrumentation.openai import instrument_openai

from .test_sdk_core import Recorder, _config


def _client(tmp_path: Path) -> tuple[VeritasClient, Recorder]:
    recorder = Recorder()
    return VeritasClient(_config(tmp_path, recorder)), recorder


class FakeMessage:
    def __init__(self, content: str) -> None:
        self.content = content


class FakeUsage:
    prompt_tokens = 11
    completion_tokens = 7


class FakeResponse:
    model = "gpt-fake"
    usage = FakeUsage()

    def __init__(self) -> None:
        self.choices = [SimpleNamespace(message=FakeMessage("hello from the model"))]


class FakeCompletions:
    def create(self, **kwargs: Any) -> FakeResponse:
        return FakeResponse()


class FakeAsyncCompletions:
    async def create(self, **kwargs: Any) -> FakeResponse:
        return FakeResponse()


def test_openai_wrapper_records_llm_span(tmp_path: Path) -> None:
    client, recorder = _client(tmp_path)
    sync_cls = type("Completions", (), {"create": FakeCompletions.create})
    async_cls = type("AsyncCompletions", (), {"create": FakeAsyncCompletions.create})
    assert instrument_openai(
        client, set(), completions_cls=sync_cls, async_completions_cls=async_cls
    )

    with client.trace(name="openai-test"):
        result = sync_cls().create(model="gpt-fake", messages=[{"role": "user", "content": "hi"}])
    assert result.choices[0].message.content == "hello from the model"
    client.flush()
    client.shutdown()

    span = recorder.bodies[0]["spans"][0]
    assert span["kind"] == "llm"
    assert span["attributes"]["output"] == "hello from the model"
    assert span["attributes"]["model"] == "gpt-fake"
    assert span["attributes"]["input_tokens"] == 11
    assert span["attributes"]["output_tokens"] == 7
    assert span["attributes"]["input"]["messages"][0]["content"] == "hi"


async def test_openai_async_wrapper_records_llm_span(tmp_path: Path) -> None:
    client, recorder = _client(tmp_path)
    sync_cls = type("Completions", (), {"create": FakeCompletions.create})
    async_cls = type("AsyncCompletions", (), {"create": FakeAsyncCompletions.create})
    instrument_openai(client, set(), completions_cls=sync_cls, async_completions_cls=async_cls)

    with client.trace(name="openai-async"):
        response = await async_cls().create(model="gpt-fake", messages=[])
    assert response.model == "gpt-fake"
    await client.async_flush()
    client.shutdown()
    assert recorder.bodies[0]["spans"][0]["kind"] == "llm"


def test_openai_wrapper_is_transparent_without_trace(tmp_path: Path) -> None:
    client, _recorder = _client(tmp_path)
    sync_cls = type("Completions", (), {"create": FakeCompletions.create})
    instrument_openai(client, set(), completions_cls=sync_cls, async_completions_cls=object)
    assert get_current_trace() is None
    assert sync_cls().create(model="m").choices[0].message.content == "hello from the model"
    client.shutdown()


def test_openai_capture_errors_never_break_the_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _recorder = _client(tmp_path)
    sync_cls = type("Completions", (), {"create": FakeCompletions.create})
    instrument_openai(client, set(), completions_cls=sync_cls, async_completions_cls=object)

    def broken_span(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("capture is broken")

    monkeypatch.setattr(client, "span", broken_span)
    with client.trace(name="broken"):
        response = sync_cls().create(model="m")
    assert response.choices[0].message.content == "hello from the model"
    client.shutdown()


def test_openai_error_propagates_and_span_is_closed(tmp_path: Path) -> None:
    client, _recorder = _client(tmp_path)

    class Exploding:
        def create(self, **kwargs: Any) -> None:
            raise ValueError("provider error")

    cls = type("Completions", (), {"create": Exploding.create})
    instrument_openai(client, set(), completions_cls=cls, async_completions_cls=object)
    with client.trace(name="exploding"), pytest.raises(ValueError, match="provider error"):
        cls().create(model="m")
    client.shutdown()


def test_langchain_handler_records_llm_tool_and_retrieval_spans(tmp_path: Path) -> None:
    client, recorder = _client(tmp_path)
    handler = create_langchain_handler(client)

    with client.trace(name="chain"):
        handler.on_llm_start({"name": "gpt"}, ["prompt"], run_id="run-1")
        handler.on_llm_end(SimpleNamespace(generations=[["a"]]), run_id="run-1")
        handler.on_tool_start({"name": "search"}, "query", run_id="run-2")
        handler.on_tool_end("tool output", run_id="run-2")
        handler.on_retriever_start({"name": "docs"}, "policy?", run_id="run-3")
        handler.on_retriever_end([{"page": 1}], run_id="run-3")
        handler.on_tool_start({"name": "failing"}, "q", run_id="run-4")
        handler.on_tool_error(ValueError("tool broke"), run_id="run-4")

    client.flush()
    client.shutdown()
    spans = recorder.bodies[0]["spans"]
    kinds = sorted(span["kind"] for span in spans)
    assert kinds == ["llm", "retrieval", "tool", "tool"]
    failing = next(span for span in spans if span["name"] == "failing")
    assert failing["status"] == "error"


def test_langchain_handler_is_safe_without_trace(tmp_path: Path) -> None:
    client, recorder = _client(tmp_path)
    handler = create_langchain_handler(client)
    handler.on_llm_start({"name": "gpt"}, ["prompt"], run_id="run-1")
    handler.on_llm_end(SimpleNamespace(generations=[]), run_id="run-1")
    handler.on_llm_end(SimpleNamespace(generations=[]), run_id="unknown")
    client.shutdown()
    assert recorder.bodies == []


def test_instrument_is_opt_in_and_does_not_raise(tmp_path: Path) -> None:
    client, _recorder = _client(tmp_path)
    # Neither openai nor langchain is installed in this workspace.
    assert instrument(client) == {}
    assert client.instrument(("openai",)) == {}
    client.shutdown()


def test_readme_mentions_instrumentation() -> None:
    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    assert "instrument" in readme.lower() or "AuditTrace" in readme


async def test_async_gather_with_instrumented_openai(tmp_path: Path) -> None:
    client, _recorder = _client(tmp_path)
    sync_cls = type("Completions", (), {"create": FakeCompletions.create})
    async_cls = type("AsyncCompletions", (), {"create": FakeAsyncCompletions.create})
    instrument_openai(client, set(), completions_cls=sync_cls, async_completions_cls=async_cls)

    @AuditTrace(client)
    async def call(index: int) -> int:
        await async_cls().create(model="gpt-fake", messages=[])
        return index

    assert await asyncio.gather(call(1), call(2)) == [1, 2]
    await client.async_flush()
    client.shutdown()
