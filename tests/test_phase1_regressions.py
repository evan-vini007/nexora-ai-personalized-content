"""
Regression tests for the bugs fixed during the Phase 1 audit.
"""

import pytest

from app import app
from generator import detect_question_type, generate_content
from hallucination import _normalize_topic
from personalization import apply_adaptation, personalize_preferences


@pytest.fixture
def client():
    app.config["TESTING"] = True
    return app.test_client()


# ------------------------------------------------------------
# Preferences reach the generator
# ------------------------------------------------------------

def test_generate_uses_preferences_key_sent_by_frontend(client):
    response = client.post("/generate", json={
        "topic": "What is inheritance in Java?",
        "preferences": {
            "level": "advanced",
            "style": "practical",
            "interests": ["Cybersecurity"]
        }
    })

    data = response.get_json()

    assert response.status_code == 200
    assert data["preferences"] == {
        "level": "advanced",
        "style": "practical",
        "interests": ["Cybersecurity"]
    }
    assert data["content"]["level"] == "advanced"
    assert "### Practical View" in data["content"]["content"]


def test_generate_still_accepts_legacy_user_preferences_key(client):
    response = client.post("/generate", json={
        "topic": "What is recursion?",
        "user_preferences": {"level": "intermediate"}
    })

    assert response.get_json()["preferences"]["level"] == "intermediate"


def test_generate_rejects_empty_topic(client):
    response = client.post("/generate", json={"topic": "  "})

    assert response.status_code == 400


def test_generate_rejects_non_json_body(client):
    response = client.post("/generate", data="not json")

    assert response.status_code == 400


# ------------------------------------------------------------
# /adapt contract
# ------------------------------------------------------------

def test_adapt_without_adaptation_regenerates_with_given_preferences(client):
    response = client.post("/adapt", json={
        "topic": "What is polymorphism?",
        "preferences": {"level": "advanced", "style": "visual"}
    })

    data = response.get_json()

    assert response.status_code == 200
    assert data["preferences"]["level"] == "advanced"
    assert data["preferences"]["style"] == "visual"


def test_adapt_rejects_unknown_adaptation(client):
    response = client.post("/adapt", json={
        "topic": "What is polymorphism?",
        "adaptation": "louder"
    })

    assert response.status_code == 400


def test_simpler_adaptation_lowers_level_and_style():
    adapted = apply_adaptation(
        {"level": "advanced", "style": "visual", "interests": []},
        "simpler"
    )

    assert adapted["level"] == "beginner"
    assert adapted["style"] == "simple"


def test_invalid_level_and_style_fall_back_to_defaults():
    preferences = personalize_preferences({
        "level": "wizard",
        "style": "interpretive dance",
        "interests": "AI, , cloud"
    })

    assert preferences == {
        "level": "beginner",
        "style": "simple",
        "interests": ["AI", "cloud"]
    }


# ------------------------------------------------------------
# Whole-word matching
# ------------------------------------------------------------

@pytest.mark.parametrize("topic", [
    "Explain photosynthesis",
    "What is HTML?",
    "Why does the brain need sleep?",
])
def test_short_aliases_do_not_match_inside_words(topic):
    assert _normalize_topic(topic) is None


def test_short_aliases_still_match_as_words():
    assert _normalize_topic("What is AI?") == "artificial intelligence"
    assert _normalize_topic("Basics of ML") == "machine learning"


@pytest.mark.parametrize("question, expected", [
    ("Explain constructors in Java", "explanation"),
    ("Draw on a canvas", "general"),
    ("Recursion vs iteration", "comparison"),
    ("What are the pros and cons of recursion?", "advantages"),
])
def test_question_type_uses_whole_words(question, expected):
    assert detect_question_type(question) == expected


# ------------------------------------------------------------
# No score for content that was never verified
# ------------------------------------------------------------

def test_unknown_topic_is_reported_as_unverified(client):
    response = client.post("/generate", json={
        "topic": "What is photosynthesis?"
    })

    data = response.get_json()

    assert data["content"]["knowledge_available"] is False
    assert data["reliability_score"] is None
    assert data["risk_level"] == "UNVERIFIED"


def test_known_topic_still_receives_a_score(client):
    response = client.post("/generate", json={
        "topic": "What is inheritance in Java?"
    })

    data = response.get_json()

    assert data["content"]["knowledge_available"] is True
    assert isinstance(data["reliability_score"], int)


# ------------------------------------------------------------
# Code examples
# ------------------------------------------------------------

def test_recursion_example_handles_zero():
    content = generate_content(
        "Write code for recursion",
        {"level": "beginner"}
    )["content"]

    assert "n <= 1" in content
    assert "```java" in content


def test_ml_example_is_self_contained_python():
    content = generate_content(
        "Give an example of machine learning",
        {"level": "beginner"}
    )["content"]

    assert "```python" in content
    assert "X_train = [[1]" in content
