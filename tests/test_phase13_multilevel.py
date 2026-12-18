"""Multi-level answers: all three learning levels from one request."""

import json

import pytest

import answering
import app as app_module
import history
from app import app

LEVELS = ["beginner", "intermediate", "advanced"]


@pytest.fixture
def client():
    app.config["TESTING"] = True
    answering.clear_cache()
    history.clear()
    return app.test_client()


def generate(client, level="beginner", question="What is inheritance in Java?", **extra):
    return client.post("/generate", json={
        "topic": question,
        "preferences": {"level": level, "style": "practical", "interests": ["AI", "Java"], **extra},
    }).get_json()


def read_events(response):
    events = []
    for block in response.get_data(as_text=True).split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.split("\n") if ": " in line)
        if "event" in lines:
            events.append((lines["event"], json.loads(lines["data"])))
    return events


# ------------------------------------------------------------
# ONE REQUEST, THREE LEVELS
# ------------------------------------------------------------

@pytest.mark.parametrize("preferred", LEVELS)
def test_every_level_is_produced_and_the_chosen_one_comes_first(client, preferred):
    data = generate(client, level=preferred)

    assert data["preferred_level"] == preferred
    assert data["selected_level"] == preferred
    assert data["levels"][0] == preferred
    assert sorted(data["levels"]) == sorted(LEVELS)
    assert data["variants_complete"] is True

    for level in LEVELS:
        variant = data["variants"][level]
        assert variant["status"] == "ready", level
        assert variant["content"]["level"] == level
        assert variant["content"]["content"]

    # the top-level fields describe the chosen level (as before)
    assert data["content"]["level"] == preferred
    assert data["content"]["content"] == data["variants"][preferred]["content"]["content"]
    assert data["reliability"] == data["variants"][preferred]["reliability"]


def test_levels_differ_in_content_but_share_style_and_interests(client):
    data = generate(client, level="intermediate")
    contents = [data["variants"][level]["content"] for level in LEVELS]

    assert len({c["content"] for c in contents}) == 3
    assert {c["style"] for c in contents} == {"practical"}
    assert all(c["interests"] == ["AI", "Java"] for c in contents)
    assert data["preferences"]["level"] == "intermediate"


def test_each_level_has_its_own_analysis(client):
    data = generate(client)

    for level in LEVELS:
        variant = data["variants"][level]
        answer = variant["content"]["content"]
        for claim in variant["claims"]["claims"]:
            if claim.get("method") != "deterministic":
                # claims come from this level's own answer
                assert claim["text"].split()[0] in answer
        assert variant["reliability"]["claims_total"] == len(variant["claims"]["claims"])

    ids = {id(data["variants"][level]["claims"]) for level in LEVELS}
    assert len(ids) == 3


def test_understanding_and_evidence_run_once_per_question(client, monkeypatch):
    calls = {"understand": 0, "search": 0}
    real_understand = answering.understand_question
    real_retrieve = answering.retrieve_evidence

    def counting_understand(*args, **kwargs):
        calls["understand"] += 1
        return real_understand(*args, **kwargs)

    def counting_retrieve(*args, **kwargs):
        calls["search"] += 1
        return real_retrieve(*args, **kwargs)

    monkeypatch.setattr(answering, "understand_question", counting_understand)
    monkeypatch.setattr(answering, "retrieve_evidence", counting_retrieve)

    data = generate(client, question="What is polymorphism in Java?")

    assert data["variants_complete"]
    assert calls == {"understand": 1, "search": 1}


def test_one_history_record_holds_all_levels(client):
    data = generate(client, level="advanced")

    listing = client.get("/history").get_json()
    assert listing["total"] == 1
    assert listing["items"][0]["level"] == "advanced"

    saved = client.get(f"/history/{data['interaction_id']}").get_json()
    assert sorted(saved["variants"]) == sorted(LEVELS)
    assert all(v["status"] == "ready" for v in saved["variants"].values())
    assert saved["preferred_level"] == "advanced"


def test_level_aliases(client):
    data = generate(client, level="simple")
    assert data["preferred_level"] == "beginner"


def test_single_level_can_still_be_requested():
    from personalization import personalize_preferences
    answering.clear_cache()
    data = app_module.process_generation(
        "What is inheritance in Java?", personalize_preferences({"level": "intermediate"}),
        levels=["intermediate"])

    assert list(data["variants"]) == ["intermediate"]
    assert data["variants_complete"]


# ------------------------------------------------------------
# FAILURES ARE PER LEVEL
# ------------------------------------------------------------

def failing_for(monkeypatch, *levels):
    real = app_module.answer_question

    def answer(question, preferences, **kwargs):
        if preferences["level"] in levels:
            raise RuntimeError(f"model crashed on {preferences['level']}")
        return real(question, preferences, **kwargs)

    monkeypatch.setattr(app_module, "answer_question", answer)


def test_a_failed_level_does_not_hide_the_others(client, monkeypatch):
    failing_for(monkeypatch, "advanced")
    data = generate(client)

    assert data["status"] == "success"
    assert data["variants"]["advanced"]["status"] == "failed"
    # the internal error stays in the server log; the learner reads a plain sentence
    assert "model crashed" not in data["variants"]["advanced"]["error"]
    assert "try again" in data["variants"]["advanced"]["error"].lower()
    assert "content" not in data["variants"]["advanced"]
    assert data["variants"]["beginner"]["status"] == "ready"
    assert data["variants"]["intermediate"]["status"] == "ready"
    assert data["variants_complete"]


def test_if_the_chosen_level_fails_the_next_one_is_shown(client, monkeypatch):
    failing_for(monkeypatch, "beginner")
    data = generate(client, level="beginner")

    assert data["preferred_level"] == "beginner"
    assert data["selected_level"] == "intermediate"
    assert data["content"]["level"] == "intermediate"
    assert data["variants"]["beginner"]["status"] == "failed"


# ------------------------------------------------------------
# STREAMING
# ------------------------------------------------------------

def test_stream_reports_each_level_and_saves_one_record(client):
    response = client.post("/generate/stream", json={
        "topic": "What is inheritance in Java?", "preferences": {"level": "intermediate"}})
    events = read_events(response)

    variant_events = [d for e, d in events if e == "variant"]
    assert [d["level"] for d in variant_events] == ["intermediate", "beginner", "advanced"]

    # the first level is shown as soon as it is ready, with an id
    first = variant_events[0]["interaction"]
    assert first["interaction_id"]
    assert first["variants"]["intermediate"]["status"] == "ready"
    assert first["variants"]["beginner"]["status"] == "pending"
    assert first["variants_complete"] is False

    # later levels update the same interaction
    assert {d["interaction"]["interaction_id"] for d in variant_events} == {first["interaction_id"]}

    kind, result = events[-1]
    assert kind == "result"
    assert result["variants_complete"] is True
    assert result["interaction_id"] == first["interaction_id"]

    assert client.get("/history").get_json()["total"] == 1
    saved = client.get(f"/history/{first['interaction_id']}").get_json()
    assert all(v["status"] == "ready" for v in saved["variants"].values())
    assert saved["created_at"] == first["created_at"]


def test_stream_tags_background_levels_and_streams_only_the_first(client):
    events = read_events(client.post("/generate/stream", json={
        "topic": "What is polymorphism in Java?", "preferences": {"level": "advanced"}}))

    level_stages = [d for e, d in events if e == "level_stage"]
    assert {d["level"] for d in level_stages} == {"beginner", "intermediate"}
    assert all(d["status"] != "token" for d in level_stages)
    # the existing per-stage events still describe only the first level
    stage_reliability = [d for e, d in events if e == "stage" and d["stage"] == "reliability"]
    assert len(stage_reliability) == 1


def test_update_does_not_recreate_a_deleted_interaction(client):
    data = generate(client)
    client.delete(f"/history/{data['interaction_id']}")

    assert history.update(data["interaction_id"], data) is False
    assert client.get("/history").get_json()["total"] == 0
