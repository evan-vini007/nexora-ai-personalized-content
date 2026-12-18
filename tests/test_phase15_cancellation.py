"""Stopping a generation: the queue, the model, the stream and history."""

import json
import threading
import time

import pytest

import answering
import app as app_module
import cancellation
import history
from app import app, process_generation
from cancellation import CancelToken, GenerationCancelled
from llm.ollama_backend import OllamaBackend

LEVELS = ["beginner", "intermediate", "advanced"]
PREFS = {"level": "beginner", "style": "practical", "interests": []}


@pytest.fixture
def client():
    app.config["TESTING"] = True
    answering.clear_cache()
    history.clear()
    return app.test_client()


@pytest.fixture
def stop_at(monkeypatch):
    """stop_at(level, stage): the reader presses Stop when `level` reaches
    `stage` (a pipeline stage, or None for "as soon as it starts")."""

    calls = []
    real = app_module.answer_question

    def install(level, stage=None):
        def answer_question(question, preferences, progress=None, **kwargs):
            calls.append(preferences["level"])

            def watch(s, status, detail=""):
                if preferences["level"] == level and s == stage and status == "active":
                    cancellation.current().cancel()
                if progress is not None:
                    progress(s, status, detail)

            if preferences["level"] == level and stage is None:
                cancellation.current().cancel()
            return real(question, preferences, progress=watch, **kwargs)

        monkeypatch.setattr(app_module, "answer_question", answer_question)
        return calls

    return install


def run_with_token(token, **kwargs):
    cancellation.bind(token)
    try:
        return process_generation("Explain recursion in Java", dict(PREFS), **kwargs)
    finally:
        cancellation.bind(None)


def read_events(response):
    events = []
    for block in response.get_data(as_text=True).split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.split("\n") if ": " in line and not line.startswith(":"))
        if "event" in lines:
            events.append((lines["event"], json.loads(lines["data"])))
    return events


def stream(client, question="Explain recursion in Java", level="beginner"):
    return client.post("/generate/stream", json={
        "topic": question, "preferences": {**PREFS, "level": level}})


# ------------------------------------------------------------
# THE TOKEN
# ------------------------------------------------------------

def test_cancellation_is_not_an_ordinary_exception():
    # Fallback handlers ("except Exception") must not swallow a stop.
    with pytest.raises(GenerationCancelled):
        try:
            token = CancelToken()
            token.cancel()
            token.check()
        except Exception:  # noqa: BLE001 - the point of the test
            pytest.fail("GenerationCancelled was caught as an Exception")


def test_jobs_are_stopped_by_id_and_forgotten_when_done():
    token = CancelToken()
    job = cancellation.register(token)
    assert cancellation.cancel(job) is True and token.cancelled
    cancellation.release(job)
    assert cancellation.cancel(job) is False
    assert cancellation.cancel("unknown") is False


def test_without_a_token_nothing_is_ever_stopped():
    cancellation.bind(None)
    cancellation.check()            # no error


# ------------------------------------------------------------
# THE MODEL STOPS WRITING
# ------------------------------------------------------------

class FakeStream:
    def __init__(self, lines):
        self.lines, self.closed, self.read = lines, False, 0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.closed = True          # the connection to Ollama is closed

    def raise_for_status(self):
        pass

    def iter_lines(self):
        for line in self.lines:
            self.read += 1
            yield line


def test_the_model_stops_mid_answer_and_the_connection_is_closed(monkeypatch):
    lines = [json.dumps({"message": {"content": f"word{i} "}}).encode() for i in range(50)]
    lines.append(json.dumps({"done": True, "message": {"content": ""}}).encode())
    response = FakeStream(lines)
    monkeypatch.setattr("llm.ollama_backend.requests.post", lambda *a, **k: response)

    backend = OllamaBackend("http://localhost:11434", "fake")
    token = CancelToken()
    received = []

    def on_token(piece):
        received.append(piece)
        if len(received) == 3:
            token.cancel()

    cancellation.bind(token)
    try:
        with pytest.raises(GenerationCancelled):
            backend.chat([{"role": "user", "content": "hi"}], on_token=on_token)
    finally:
        cancellation.bind(None)

    assert len(received) == 3
    assert response.read == 4 and response.closed
    assert not backend._thread_failed()      # a stop is not a model failure


class FailingClose(FakeStream):
    """Closing the connection mid-chunk raises, as urllib3 can."""

    def __exit__(self, *exc):
        import requests
        self.closed = True
        raise requests.ConnectionError("connection broken while closing")


def test_a_failed_close_after_a_stop_is_still_a_stop(monkeypatch):
    lines = [json.dumps({"message": {"content": f"w{i} "}}).encode() for i in range(20)]
    monkeypatch.setattr("llm.ollama_backend.requests.post", lambda *a, **k: FailingClose(lines))

    backend = OllamaBackend("http://localhost:11434", "fake")
    token = CancelToken()
    cancellation.bind(token)
    try:
        with pytest.raises(GenerationCancelled):
            backend.chat([{"role": "user", "content": "hi"}],
                         on_token=lambda piece: token.cancel())
    finally:
        cancellation.bind(None)

    # not counted as a model failure: the next question uses the model
    assert not backend._thread_failed()


def test_a_stopped_generation_never_falls_back_to_the_rules(monkeypatch):
    from llm import LLMUnavailable

    class Unavailable:
        name, model = "fake", "fake"

        def is_available(self):
            return True

        def chat(self, *args, **kwargs):
            cancellation.current().cancel()
            raise LLMUnavailable("connection lost")

    answering.clear_cache()
    cancellation.bind(CancelToken())
    try:
        with pytest.raises(GenerationCancelled):
            answering.answer_question("What is TCP?", dict(PREFS), llm=Unavailable())
    finally:
        cancellation.bind(None)


# ------------------------------------------------------------
# THE LEVEL QUEUE
# ------------------------------------------------------------

def test_stop_during_the_first_level_keeps_nothing(client, stop_at):
    calls = stop_at("beginner", "claims")
    with pytest.raises(GenerationCancelled):
        run_with_token(CancelToken())
    assert calls == ["beginner"]             # no other level was started


def test_stop_after_the_first_level_keeps_it_and_starts_no_other(client, stop_at):
    calls = stop_at("intermediate", None)
    body = run_with_token(CancelToken())

    assert calls == ["beginner", "intermediate"]
    assert body["cancelled"] is True and body["variants_complete"] is True
    assert body["variants"]["beginner"]["status"] == "ready"
    assert body["variants"]["intermediate"]["status"] == "cancelled"
    assert body["variants"]["advanced"]["status"] == "cancelled"
    assert body["selected_level"] == "beginner"


def test_stop_during_the_last_level_keeps_the_two_finished(client, stop_at):
    calls = stop_at("advanced", "verification")
    body = run_with_token(CancelToken())

    assert calls == LEVELS
    assert [body["variants"][lv]["status"] for lv in LEVELS] == ["ready", "ready", "cancelled"]


def test_stop_during_a_stage_of_a_queued_level(client, stop_at):
    stop_at("intermediate", "generation")
    body = run_with_token(CancelToken())
    assert [body["variants"][lv]["status"] for lv in LEVELS] == ["ready", "cancelled", "cancelled"]
    # the stopped level left nothing behind in the answer cache
    assert not any(key[1] == "intermediate" for key in answering._cache)


def test_a_queued_generation_can_be_stopped_while_it_waits(client):
    token = CancelToken()
    outcome = []

    def waiting():
        try:
            run_with_token(token)
        except GenerationCancelled:
            outcome.append("stopped")

    with app_module.GENERATION_LOCK:            # another generation is running
        thread = threading.Thread(target=waiting)
        thread.start()
        time.sleep(0.3)
        token.cancel()
        thread.join(timeout=3)

    assert outcome == ["stopped"]


def test_a_new_question_works_right_after_a_stop(client, stop_at, monkeypatch):
    stop_at("beginner", "generation")
    with pytest.raises(GenerationCancelled):
        run_with_token(CancelToken())
    monkeypatch.undo()

    body = process_generation("What is inheritance in Java?", dict(PREFS))
    assert body.get("cancelled") is False
    assert all(body["variants"][lv]["status"] == "ready" for lv in LEVELS)


# ------------------------------------------------------------
# STREAM, CANCEL ENDPOINT AND HISTORY
# ------------------------------------------------------------

def test_the_stream_gives_a_job_id_first(client):
    events = read_events(stream(client))
    assert events[0][0] == "started" and len(events[0][1]["job_id"]) == 32
    assert events[-1][0] == "result"
    # finished: the job can no longer be stopped
    reply = client.post("/generate/cancel", json={"job_id": events[0][1]["job_id"]}).get_json()
    assert reply["stopping"] is False


def test_the_cancel_endpoint_needs_a_job_id(client):
    assert client.post("/generate/cancel", json={}).status_code == 400


def test_stopped_stream_saves_only_finished_levels(client, stop_at):
    stop_at("intermediate", "claims")
    events = read_events(stream(client))
    names = [name for name, _ in events]

    assert names[-1] == "cancelled" and "result" not in names and "error" not in names
    interaction = events[-1][1]["interaction"]
    assert interaction["cancelled"] is True

    assert history.list_interactions()["total"] == 1
    saved = history.get(interaction["interaction_id"])
    assert [saved["variants"][lv]["status"] for lv in LEVELS] == ["ready", "cancelled", "cancelled"]
    assert saved["variants"]["beginner"]["content"]["content"]


def test_stopped_before_any_level_saves_nothing(client, stop_at):
    stop_at("beginner", "generation")
    events = read_events(stream(client))
    assert events[-1] == ("cancelled", {"interaction": None})
    assert history.list_interactions()["total"] == 0


def test_a_reader_who_leaves_stops_the_generation(client, monkeypatch):
    seen = {}

    def answer_question(question, preferences, progress=None, **kwargs):
        token = cancellation.current()
        deadline = time.monotonic() + 10
        while not token.cancelled and time.monotonic() < deadline:
            time.sleep(0.05)
        seen["stopped"] = token.cancelled
        token.check()

    monkeypatch.setattr(app_module, "answer_question", answer_question)

    response = client.post("/generate/stream", json={"topic": "Explain recursion",
                                                    "preferences": PREFS}, buffered=False)
    first = next(response.response)
    assert b"started" in first
    response.close()                            # the browser went away

    deadline = time.monotonic() + 5
    while "stopped" not in seen and time.monotonic() < deadline:
        time.sleep(0.05)
    assert seen.get("stopped") is True
