"""Persistent interaction history (backend/history.py and /history endpoints)."""

import json

import pytest

import history
from app import app


@pytest.fixture
def client():
    app.config["TESTING"] = True
    history.clear()
    return app.test_client()


def generate(client, question, **preferences):
    return client.post("/generate", json={
        "topic": question,
        "preferences": {"level": "beginner", "style": "practical", "interests": ["AI"], **preferences},
    }).get_json()


def stream_result(client, question):
    response = client.post("/generate/stream", json={"topic": question})
    events = [block for block in response.get_data(as_text=True).split("\n\n") if block]
    last = events[-1].split("\n")
    assert last[0] == "event: result"
    return json.loads(last[1][len("data: "):])


def test_generation_is_saved_once_with_its_full_result(client):
    data = generate(client, "What is inheritance in Java?")

    assert data["interaction_id"]
    assert data["created_at"]
    assert data["history_error"] is None

    listing = client.get("/history").get_json()
    assert listing["total"] == 1
    [item] = listing["items"]
    assert item["id"] == data["interaction_id"]
    assert item["question"] == "What is inheritance in Java?"
    assert item["level"] == "beginner" and item["style"] == "practical"
    assert item["interests"] == ["AI"]

    saved = client.get(f"/history/{data['interaction_id']}").get_json()
    assert saved["content"]["content"] == data["content"]["content"]
    assert saved["claims"] == data["claims"]
    assert saved["reliability"] == data["reliability"]
    assert saved["interaction_id"] == data["interaction_id"]


def test_streamed_generation_is_saved_too(client):
    result = stream_result(client, "What is polymorphism in Java?")

    assert result["interaction_id"]
    assert client.get("/history").get_json()["items"][0]["id"] == result["interaction_id"]


def test_each_request_is_one_entry_and_newest_comes_first(client):
    first = generate(client, "What is inheritance in Java?")
    second = generate(client, "What is polymorphism in Java?")

    ids = [i["id"] for i in client.get("/history").get_json()["items"]]
    assert ids == [second["interaction_id"], first["interaction_id"]]


def test_reading_history_does_not_add_entries(client):
    data = generate(client, "What is inheritance in Java?")
    for _ in range(3):
        client.get(f"/history/{data['interaction_id']}")
        client.get("/history")

    assert client.get("/history").get_json()["total"] == 1


def test_search_matches_every_word_in_any_order(client):
    generate(client, "What is inheritance in Java?")
    generate(client, "What is polymorphism in Java?")

    def search(q):
        return [i["question"] for i in client.get("/history", query_string={"q": q}).get_json()["items"]]

    assert search("polymorphism") == ["What is polymorphism in Java?"]
    assert search("java INHERITANCE") == ["What is inheritance in Java?"]
    assert len(search("java")) == 2
    assert search("100%") == []          # LIKE wildcards are literal


def test_delete_one_and_missing_ids(client):
    keep = generate(client, "What is inheritance in Java?")
    drop = generate(client, "What is polymorphism in Java?")

    assert client.delete(f"/history/{drop['interaction_id']}").status_code == 200
    assert client.get(f"/history/{drop['interaction_id']}").status_code == 404
    assert client.delete(f"/history/{drop['interaction_id']}").status_code == 404
    assert [i["id"] for i in client.get("/history").get_json()["items"]] == [keep["interaction_id"]]


def test_clearing_requires_explicit_confirmation(client):
    generate(client, "What is inheritance in Java?")

    assert client.delete("/history").status_code == 400
    assert client.delete("/history", json={"confirm": "yes"}).status_code == 400
    assert client.get("/history").get_json()["total"] == 1

    response = client.delete("/history", json={"confirm": True})
    assert response.get_json()["deleted"] == 1
    assert client.get("/history").get_json()["total"] == 0


def test_failed_requests_are_not_saved(client):
    assert client.post("/generate", json={"topic": "  "}).status_code == 400
    assert client.get("/history").get_json()["total"] == 0


def test_history_survives_a_new_connection(client):
    """Stored on disk: a fresh module-level read sees earlier saves."""
    data = generate(client, "What is inheritance in Java?")

    import importlib
    reloaded = importlib.reload(history)
    assert reloaded.get(data["interaction_id"])["topic"] == "What is inheritance in Java?"


def test_a_failed_save_does_not_hide_the_answer(client, monkeypatch):
    def broken(_result):
        raise OSError("disk full")

    monkeypatch.setattr(history, "save", broken)
    data = generate(client, "What is inheritance in Java?")

    assert data["status"] == "success"
    assert data["content"]["content"]
    assert data["interaction_id"] is None
    assert "disk full" in data["history_error"]


def test_bad_limit_is_rejected(client):
    assert client.get("/history?limit=abc").status_code == 400
