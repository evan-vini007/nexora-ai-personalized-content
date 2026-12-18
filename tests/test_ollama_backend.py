"""
The Ollama client: streamed responses, a queue wait before the first
token, stall and deadline detection after it, typed failures, health
states, and no global "unavailable" after one slow request (no live
server needed).
"""

import json
import threading
import time

import pytest
import requests

import llm as llm_package
import llm.ollama_backend as ollama_module
from llm import LLMUnavailable
from llm.ollama_backend import OllamaBackend


class FakeStream:

    def __init__(self, lines, status=200, delay=0.0, first_delay=0.0):
        self.lines = lines
        self.status_code = status
        self.delay = delay
        self.first_delay = first_delay
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.closed = True

    def close(self):
        self.closed = True

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code}")

    def iter_lines(self):
        for index, line in enumerate(self.lines):
            wait = self.first_delay if index == 0 else self.delay
            end = time.monotonic() + wait
            while time.monotonic() < end:
                if self.closed:
                    raise requests.ConnectionError("connection closed")
                time.sleep(0.02)
            if self.closed:
                raise requests.ConnectionError("connection closed")
            if isinstance(line, Exception):
                raise line
            yield line if isinstance(line, bytes) else json.dumps(line).encode()


def chunk(text, done=False, **extra):
    return {"message": {"content": text}, "done": done, **extra}


@pytest.fixture
def backend():
    return OllamaBackend("http://ollama", "qwen2.5:3b", timeout=2, stall_timeout=0.4, queue_timeout=300)


def post_returning(stream, sent=None):
    def fake_post(url, json=None, stream=None, timeout=None):
        if sent is not None:
            sent.update(payload=json, timeout=timeout)
        return fake
    fake = stream
    return fake_post


def test_streamed_tokens_are_joined_and_the_queue_wait_is_long(backend, monkeypatch):
    sent = {}
    monkeypatch.setattr(ollama_module.requests, "post", post_returning(
        FakeStream([chunk("TCP is "), chunk("reliable."), chunk("", done=True, eval_count=4, done_reason="stop")]),
        sent))
    result = backend.chat([{"role": "user", "content": "x"}])
    assert result.text == "TCP is reliable." and result.output_tokens == 4
    assert sent["payload"]["stream"] is True
    # 5 s to connect; then up to the queue timeout for the first token
    assert sent["timeout"] == (5, 300)


def test_a_stall_after_the_first_token_is_a_timeout(backend, monkeypatch):
    stream = FakeStream([chunk("a"), chunk("b", done=True)], delay=3)
    monkeypatch.setattr(ollama_module.requests, "post", post_returning(stream))
    with pytest.raises(LLMUnavailable, match="stopped producing text") as error:
        backend.chat([{"role": "user", "content": "x"}])
    assert error.value.kind == "timeout" and stream.closed


def test_the_total_deadline_counts_from_the_first_token(backend, monkeypatch):
    lines = [chunk(str(i)) for i in range(20)] + [chunk("", done=True)]
    stream = FakeStream(lines, delay=0.25, first_delay=1.0)     # 1 s queue + 5 s of tokens
    monkeypatch.setattr(ollama_module.requests, "post", post_returning(stream))
    with pytest.raises(LLMUnavailable, match="did not finish within 2 s") as error:
        backend.chat([{"role": "user", "content": "x"}])
    assert error.value.kind == "timeout"


def test_no_first_token_in_the_queue_time_is_busy_not_unavailable(backend, monkeypatch):
    monkeypatch.setattr(ollama_module.requests, "post", post_returning(
        FakeStream([requests.ReadTimeout("no data")])))
    with pytest.raises(LLMUnavailable, match="did not start answering") as error:
        backend.chat([{"role": "user", "content": "x"}])
    assert error.value.kind == "busy"


def test_a_refused_connection_is_service_unreachable(backend, monkeypatch):
    def refused(*a, **k):
        raise requests.ConnectionError("refused")
    monkeypatch.setattr(ollama_module.requests, "post", refused)
    with pytest.raises(LLMUnavailable, match="is Ollama running") as error:
        backend.chat([{"role": "user", "content": "x"}])
    assert error.value.kind == "service_unreachable"


@pytest.mark.parametrize("stream", [FakeStream([], status=404), FakeStream([{"error": "model 'x' not found"}])])
def test_a_missing_model_is_model_missing(backend, monkeypatch, stream):
    monkeypatch.setattr(ollama_module.requests, "post", post_returning(stream))
    with pytest.raises(LLMUnavailable) as error:
        backend.chat([{"role": "user", "content": "x"}])
    assert error.value.kind == "model_missing"


def test_other_failures_are_generation_failures(backend, monkeypatch):
    for stream, match in ((FakeStream([chunk("half an answer")]), "before finishing"),
                          (FakeStream([], status=500), "answered with an error"),
                          (FakeStream([{"error": "out of memory"}]), "out of memory")):
        monkeypatch.setattr(ollama_module.requests, "post", post_returning(stream))
        with pytest.raises(LLMUnavailable, match=match) as error:
            backend.chat([{"role": "user", "content": "x"}])
        assert error.value.kind == "generation_failed"


def test_untagged_model_name_gets_latest():
    assert OllamaBackend("http://x", "llama3.2").model == "llama3.2:latest"


def test_a_timeout_stops_further_calls_of_the_same_request_only(backend, monkeypatch):
    calls = []

    def busy(*a, **k):
        calls.append(1)
        return FakeStream([requests.ReadTimeout("queued")])

    monkeypatch.setattr(ollama_module.requests, "post", busy)
    with pytest.raises(LLMUnavailable):
        backend.chat([{"role": "user", "content": "x"}])
    with pytest.raises(LLMUnavailable, match="not waiting again"):
        backend.chat([{"role": "user", "content": "x"}])
    assert len(calls) == 1

    # another request (thread) is not affected: this was the old bug
    monkeypatch.setattr(ollama_module.requests, "post",
                        lambda *a, **k: FakeStream([chunk("ok", done=True)]))
    outcome = {}
    other = threading.Thread(target=lambda: outcome.update(text=backend.chat([{"role": "user", "content": "x"}]).text))
    other.start()
    other.join(10)
    assert outcome["text"] == "ok"

    # and a new request on the same thread starts clean
    backend.forget_thread_failures()
    assert backend.chat([{"role": "user", "content": "x"}]).text == "ok"


class Tags:
    def __init__(self, names=None, error=None):
        self.names, self.error = names or [], error

    def __call__(self, url, timeout=None):
        if self.error:
            raise self.error
        response = requests.Response()
        response.status_code = 200
        response._content = json.dumps({"models": [{"name": n} for n in self.names]}).encode()
        return response


@pytest.mark.parametrize("tags, state, available", [
    (Tags(["qwen2.5:3b", "llama3.2:3b"]), "ready", True),
    (Tags(["llama3.2:3b"]), "model_missing", False),
    (Tags(error=requests.ConnectionError("refused")), "service_unreachable", False),
    (Tags(error=requests.ReadTimeout("slow")), "busy", True),
])
def test_health_states(backend, monkeypatch, tags, state, available):
    monkeypatch.setattr(ollama_module.requests, "get", tags)
    health = backend.health()
    assert health["state"] == state and backend.is_available() is available
    assert health["host"] == "http://ollama" and health["model"] == "qwen2.5:3b"


def test_health_recovers_when_the_server_comes_back(backend, monkeypatch):
    monkeypatch.setattr(ollama_module.requests, "get", Tags(error=requests.ConnectionError("refused")))
    assert backend.health()["state"] == "service_unreachable"
    monkeypatch.setattr(ollama_module.requests, "get", Tags(["qwen2.5:3b"]))
    backend._health_at -= ollama_module.FAILED_TTL_SECONDS + 1      # the short cache ran out
    assert backend.health()["state"] == "ready" and backend.is_available()


def test_deep_health_checks_one_token(backend, monkeypatch):
    monkeypatch.setattr(ollama_module.requests, "get", Tags(["qwen2.5:3b"]))
    sent = {}
    monkeypatch.setattr(ollama_module.requests, "post", post_returning(FakeStream([chunk("OK", done=True)]), sent))
    assert backend.health(deep=True)["generation"] == "ok"
    assert sent["payload"]["options"]["num_predict"] == 1


def test_new_request_helper_clears_the_thread(monkeypatch):
    fake = OllamaBackend("http://x", "m:1")
    fake._thread_timeouts[threading.get_ident()] = time.monotonic()
    monkeypatch.setattr(llm_package, "get_backend", lambda: fake)
    llm_package.new_request()
    assert not fake._thread_failed()
