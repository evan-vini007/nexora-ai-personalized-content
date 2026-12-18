"""
Regression tests for the bugs fixed during the Phase 1 audit.
"""

import pytest

from app import app
from generator import detect_question_type, generate_content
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

def test_without_a_model_a_topic_outside_the_notes_is_answered_from_evidence(client):
    # rules mode (no model): photosynthesis has no rule-based template,
    # but strong reference passages, so the answer quotes them
    data = client.post("/generate", json={"topic": "What is photosynthesis?"}).get_json()

    assert data["generator"]["backend"] == "evidence"
    assert "no built-in explanation" not in data["content"]["content"]
    assert "reference sources" in data["content"]["content"]
    assert data["reliability_score"] is None          # nothing verified without the NLI model
    assert data["risk_level"] == "UNVERIFIED"


def test_without_a_model_or_evidence_the_answer_is_a_clear_status(client):
    response = client.post("/generate", json={"topic": "Explain the tuning of a medieval Byzantine lute"})
    data = response.get_json()

    assert response.status_code == 500 and data["status"] == "error"
    assert "without its local AI model" in data["message"]
    assert "no built-in explanation" not in data["message"]


def test_known_topic_is_scored_only_once_verified(client):
    # With verification turned off (as in unit tests) nothing is
    # checked, so no score is shown instead of an invented one.
    data = client.post("/generate", json={
        "topic": "What is inheritance in Java?"
    }).get_json()

    assert data["content"]["knowledge_available"] is True
    assert data["reliability_score"] is None
    assert data["risk_level"] == "UNVERIFIED"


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
