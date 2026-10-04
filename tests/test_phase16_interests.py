"""Universal interests: cleaning, the prompt rule and the rule-based fallback."""

import pytest

import answering
import history
from app import app
from generator import create_personalized_connection
from personalization import personalize_preferences
from prompts import INTEREST_HINTS, build_answer_messages, interest_guidance

UNDERSTANDING = {"intent": "definition", "subject": "machine learning", "domain": "Computer Science"}


def system_prompt(interests):
    messages = build_answer_messages("What is machine learning?", UNDERSTANDING,
                                     {"level": "beginner", "style": "simple", "interests": interests})
    return messages[0]["content"]


def test_twelve_interests_are_described_for_the_model():
    assert len(INTEREST_HINTS) == 12
    assert {"Sports & Fitness", "Business & Finance", "Psychology", "Arts & Creativity"} <= set(INTEREST_HINTS)


def test_no_interest_means_no_interest_rule():
    assert interest_guidance([]) is None
    assert "interest" not in system_prompt([]).lower().replace("interest-based", "")


def test_general_knowledge_asks_for_everyday_examples():
    rule = interest_guidance(["General Knowledge"])
    assert "everyday situations" in rule and "particular field" in rule


def test_several_interests_one_that_fits_or_none():
    rule = interest_guidance(["Sports & Fitness", "Business & Finance"])
    assert "Sports & Fitness (athletes" in rule and "Business & Finance (companies" in rule
    assert "Pick the ONE" in rule and "do not give an example for each interest" in rule
    assert "strained or misleading" in rule and "everyday example instead" in rule
    # the last instruction of the prompt
    assert system_prompt(["Sports & Fitness", "Business & Finance"]).endswith(rule)
    assert "Pick the ONE" not in interest_guidance(["Psychology"])


def test_general_knowledge_with_others_is_ignored():
    rule = interest_guidance(["General Knowledge", "Psychology"])
    assert "General Knowledge" not in rule and "Psychology (the mind" in rule


def test_an_interest_not_on_the_page_is_passed_by_name():
    assert "Astronomy" in interest_guidance(["Astronomy"])


def test_interest_values_are_cleaned():
    prefs = personalize_preferences({"interests": [
        "  Sports & Fitness ", "sports & fitness", "", "x" * 300,
        *[f"Interest {i}" for i in range(20)]]})
    interests = prefs["interests"]
    assert interests[0] == "Sports & Fitness"
    assert sum(i.lower() == "sports & fitness" for i in interests) == 1
    assert all(len(i) <= 40 for i in interests)
    assert len(interests) == 13


def test_fallback_connections_match_whole_interests():
    # "Current Affairs" contains "ai": it is not the AI interest
    text = create_personalized_connection(["Current Affairs"], "inflation")
    assert "AI concepts" not in text and "current affairs" in text
    assert "training, matches" in create_personalized_connection(["Sports & Fitness"], "recursion")
    assert "everyday life" in create_personalized_connection(["General Knowledge"], "gravity")


@pytest.fixture
def client():
    app.config["TESTING"] = True
    answering.clear_cache()
    history.clear()
    return app.test_client()


def test_interests_reach_the_answer_and_history(client):
    data = client.post("/generate", json={"topic": "Explain recursion in Java", "preferences": {
        "level": "beginner", "style": "practical", "interests": ["Sports & Fitness", "Psychology"]}}).get_json()

    assert data["preferences"]["interests"] == ["Sports & Fitness", "Psychology"]
    for level in ("beginner", "intermediate", "advanced"):
        assert data["variants"][level]["content"]["interests"] == ["Sports & Fitness", "Psychology"]
    assert history.list_interactions()["items"][0]["interests"] == ["Sports & Fitness", "Psychology"]


def user_turn(interests, question="What is machine learning?"):
    return build_answer_messages(question, UNDERSTANDING, {
        "level": "beginner", "style": "simple", "interests": interests})[-1]["content"]


def test_the_question_carries_a_short_interest_reminder():
    assert user_turn([]) == "What is machine learning?"
    assert user_turn(["General Knowledge"]) == "What is machine learning?"
    one = user_turn(["Sports & Fitness"])
    assert one.startswith("What is machine learning?") and "use Sports & Fitness, if it fits" in one
    several = user_turn(["Sports & Fitness", "Psychology"])
    assert "at most ONE of: Sports & Fitness, Psychology" in several
    assert "Do not write a heading or a sentence about personalization" in several


def test_the_level_checklist_points_its_example_to_the_interest():
    assert "one analogy (see Personalization below)" in system_prompt(["Psychology"])
    assert "one everyday analogy" in system_prompt([])
    assert "one everyday analogy" in system_prompt(["General Knowledge"])
