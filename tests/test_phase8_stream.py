"""
Phase 8: live pipeline progress over Server-Sent Events.
"""

import json

import pytest

import answering
import app as app_module
from app import app


@pytest.fixture
def client():
    app.config["TESTING"] = True
    answering.clear_cache()
    yield app.test_client()
    answering.clear_cache()


def read_events(response):
    events = []
    for block in response.get_data(as_text=True).strip().split("\n\n"):
        # lines starting with ":" are SSE comments (the keep-alive)
        lines = dict(line.split(": ", 1) for line in block.split("\n")
                     if ": " in line and not line.startswith(":"))
        if "event" in lines:
            events.append((lines["event"], json.loads(lines["data"])))
    return events


def test_stages_arrive_in_order_then_the_result(client):
    response = client.post("/generate/stream", json={"topic": "What is inheritance in Java?"})

    assert response.mimetype == "text/event-stream"
    events = read_events(response)

    stage_events = [d for e, d in events if e == "stage"]
    done_order = [d["stage"] for d in stage_events if d["status"] in ("done", "skipped")]

    assert done_order == ["understanding", "evidence", "generation", "claims",
                          "verification", "correction", "checks", "reliability"]
    # every stage except the final reliability step is announced first
    active = [d["stage"] for d in stage_events if d["status"] == "active"]
    assert active == ["understanding", "evidence", "generation", "claims",
                      "verification", "correction", "checks"]

    kind, result = events[-1]
    assert kind == "result"
    assert result["status"] == "success"
    assert "reliability" in result and "claims" in result


def test_stage_details_describe_the_actual_result(client):
    events = read_events(client.post("/generate/stream",
                                     json={"topic": "What is inheritance in Java?"}))
    details = {d["stage"]: d["detail"] for e, d in events
               if e == "stage" and d["status"] != "active"}

    result = events[-1][1]
    text_claims = [c for c in result["claims"]["claims"] if not c["id"].startswith(("code", "calc"))]
    assert details["claims"].startswith(f"{len(text_claims)} claim")
    assert f"{len(result['evidence'])} passage" in details["evidence"]
    # verification is off in unit tests, and the stream says so
    assert "not" in details["verification"] or "off" in details["verification"]


def test_elapsed_time_never_decreases(client):
    events = read_events(client.post("/generate/stream", json={"topic": "What is TCP?"}))
    times = [d["elapsed_ms"] for e, d in events if e == "stage"]

    assert times == sorted(times)


def test_repeated_question_reports_reuse(client):
    # Read the first stream to the end: the pipeline runs in its own
    # thread and only caches once it has finished.
    read_events(client.post("/generate/stream", json={"topic": "What is polymorphism?"}))
    events = read_events(client.post("/generate/stream", json={"topic": "What is polymorphism?"}))

    assert all("reused" in d["detail"] for e, d in events
               if e == "stage" and d["stage"] != "reliability")


def test_invalid_request_is_rejected_before_streaming(client):
    assert client.post("/generate/stream", json={"topic": ""}).status_code == 400
    assert client.post("/generate/stream", json={"topic": "x", "adaptation": "louder"}).status_code == 400


def test_pipeline_failure_becomes_an_error_event(client, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("model crashed")

    monkeypatch.setattr(app_module, "answer_question", broken)

    events = read_events(client.post("/generate/stream", json={"topic": "What is TCP?"}))

    # the internal error stays in the server log; the page gets a plain sentence
    assert events[-1][0] == "error" and "model crashed" not in events[-1][1]["message"]
    assert "try again" in events[-1][1]["message"].lower()



def test_health_reports_model_readiness(client):
    data = client.get("/health").get_json()

    assert data["llm"]["warm"] in ("off", "loading", "ready", "failed")
    assert data["verifier"]["warm"] in ("off", "loading", "ready", "failed")
    assert "installed" in data["verifier"]


def test_answer_is_announced_before_checking(client, monkeypatch):
    events = read_events(client.post("/generate/stream",
                                     json={"topic": "What is inheritance in Java?"}))
    order = [(d["stage"], d["status"]) for e, d in events if e == "stage"]

    assert ("answer", "ready") in order
    assert order.index(("answer", "ready")) < order.index(("verification", "active"))
