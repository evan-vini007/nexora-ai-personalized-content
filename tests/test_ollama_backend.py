"""
The Ollama client: streamed responses, a real total deadline, stall
detection, and clear failures (no live server needed).
"""

import json

import pytest
import requests

import llm.ollama_backend as ollama_module
from llm import LLMUnavailable
from llm.ollama_backend import OllamaBackend


class FakeStream:

    def __init__(self, lines, status=200, delay=None):
        self.lines = lines
        self.status = status
        self.delay = delay
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.closed = True

    def raise_for_status(self):
        if self.status >= 400:
            raise requests.HTTPError(f"{self.status}")

    def iter_lines(self):
        for line in self.lines:
            if self.delay:
                self.delay()
            yield line if isinstance(line, bytes) else json.dumps(line).encode()


def chunk(text, done=False, **extra):
    return {"message": {"content": text}, "done": done, **extra}


@pytest.fixture
def backend():
    return OllamaBackend("http://ollama", "qwen2.5:3b", timeout=10, stall_timeout=5)


def test_streamed_tokens_are_joined(backend, monkeypatch):
    stream = FakeStream([chunk("TCP is "), chunk("reliable."),
                         chunk("", done=True, eval_count=4, done_reason="stop")])
    sent = {}

    def fake_post(url, json=None, stream=None, timeout=None):
        sent.update(payload=json, stream=stream, timeout=timeout)
        return fake

    fake = stream
    monkeypatch.setattr(ollama_module.requests, "post", fake_post)

    result = backend.chat([{"role": "user", "content": "x"}])

    assert result.text == "TCP is reliable."
    assert result.output_tokens == 4
    assert result.metadata["done_reason"] == "stop"
    assert sent["payload"]["stream"] is True
    assert sent["timeout"] == (5, 5)


def test_total_deadline_is_enforced(backend, monkeypatch):
    clock = iter([0.0, 3.0, 6.0, 12.0, 15.0])
    monkeypatch.setattr(ollama_module.time, "perf_counter", lambda: next(clock))
    stream = FakeStream([chunk("a"), chunk("b"), chunk("c"), chunk("d", done=True)])
    monkeypatch.setattr(ollama_module.requests, "post", lambda *a, **k: stream)

    with pytest.raises(LLMUnavailable, match="did not finish within 10 s"):
        backend.chat([{"role": "user", "content": "x"}])

    assert stream.closed  # closing the stream cancels the generation


def test_stalled_stream_fails(backend, monkeypatch):
    def stall():
        raise requests.ReadTimeout("no token for 5 s")

    monkeypatch.setattr(ollama_module.requests, "post",
                        lambda *a, **k: FakeStream([chunk("a")], delay=stall))

    with pytest.raises(LLMUnavailable, match="request failed"):
        backend.chat([{"role": "user", "content": "x"}])


def test_stream_that_ends_early_fails(backend, monkeypatch):
    monkeypatch.setattr(ollama_module.requests, "post",
                        lambda *a, **k: FakeStream([chunk("half an answer")]))

    with pytest.raises(LLMUnavailable, match="before finishing"):
        backend.chat([{"role": "user", "content": "x"}])


def test_error_chunk_fails(backend, monkeypatch):
    monkeypatch.setattr(ollama_module.requests, "post",
                        lambda *a, **k: FakeStream([{"error": "model not found"}]))

    with pytest.raises(LLMUnavailable, match="model not found"):
        backend.chat([{"role": "user", "content": "x"}])


def test_http_error_fails(backend, monkeypatch):
    monkeypatch.setattr(ollama_module.requests, "post",
                        lambda *a, **k: FakeStream([], status=500))

    with pytest.raises(LLMUnavailable):
        backend.chat([{"role": "user", "content": "x"}])


def test_untagged_model_name_gets_latest():
    assert OllamaBackend("http://x", "llama3.2").model == "llama3.2:latest"


def test_after_a_failure_calls_fail_fast_for_a_while(backend, monkeypatch):
    calls = []

    def stalled(*a, **k):
        calls.append(1)
        raise requests.ReadTimeout("stalled")

    monkeypatch.setattr(ollama_module.requests, "post", stalled)

    with pytest.raises(LLMUnavailable):
        backend.chat([{"role": "user", "content": "x"}])
    with pytest.raises(LLMUnavailable, match="failed moments ago"):
        backend.chat([{"role": "user", "content": "x"}])

    assert len(calls) == 1
    assert backend.is_available() is False


def test_cooldown_expires(backend, monkeypatch):
    backend._failed_at = ollama_module.time.monotonic() - 61
    stream = FakeStream([chunk("ok", done=True)])
    monkeypatch.setattr(ollama_module.requests, "post", lambda *a, **k: stream)

    assert backend.chat([{"role": "user", "content": "x"}]).text == "ok"
    assert backend._failed_at is None
