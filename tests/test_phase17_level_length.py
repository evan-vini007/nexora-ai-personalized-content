"""Each learning level is long enough, and the advanced answer goes deeper
than the lower levels of the same question."""

import pytest

import answering
import app as app_module
from app import deeper_than, process_generation
from prompts import MIN_WORDS, minimum_words, required_parts, too_short_message, unmet_requirements
from test_phase2_generation import SequenceLLM, answer_calls

DEFINITION = {"intent": "definition", "subject": "polymorphism"}
MATHS = {"intent": "mathematics", "subject": "percent"}
CLASSIFICATION = {"domain": "Computer Science", "subdomain": "OOP", "subject": "polymorphism",
                  "difficulty": "basic", "intent": "definition"}


def words(n):
    return " ".join(["polymorphism"] * n)


@pytest.fixture(autouse=True)
def empty_cache():
    answering.clear_cache()
    yield
    answering.clear_cache()


# ------------------------------------------------------------
# MINIMUMS
# ------------------------------------------------------------

def test_advanced_must_reach_400_words():
    assert MIN_WORDS == {"beginner": 150, "intermediate": 250, "advanced": 400}
    # 328 words passed before (the threshold was 270)
    assert unmet_requirements(words(328), DEFINITION, {"level": "advanced"})
    assert not unmet_requirements(words(420), DEFINITION, {"level": "advanced"})


def test_a_lower_level_raises_the_minimum_up_to_the_target():
    advanced = {"level": "advanced"}
    assert minimum_words(DEFINITION, advanced) == 400
    assert minimum_words(DEFINITION, advanced, floor=532) == 532
    assert minimum_words(DEFINITION, advanced, floor=900) == 700        # never above the target
    assert unmet_requirements(words(480), DEFINITION, advanced, floor=532)


def test_calculations_have_no_minimum():
    assert minimum_words(MATHS, {"level": "advanced"}, floor=500) == 0


def test_the_retry_says_what_to_deepen():
    assert required_parts("advanced")[1] == "edge cases and limitations"
    message = too_short_message(328, {"level": "advanced"}, 532)
    assert "only 328 words" in message and "an advanced learner" in message
    assert "532-700 words" in message
    assert "underlying mechanism" in message and "trade-offs" in message


# ------------------------------------------------------------
# THE REVISION
# ------------------------------------------------------------

def test_a_short_advanced_answer_is_revised():
    llm = SequenceLLM([words(328), words(520)], classification=CLASSIFICATION)
    result = answering.answer_question("What is polymorphism in Java?", {"level": "advanced"}, llm=llm)
    assert len(result["content"].split()) == 520
    assert result["generator"]["revised_for_requirements"] is True


def test_a_revision_that_comes_back_shorter_is_not_used():
    llm = SequenceLLM([words(330), words(180)], classification=CLASSIFICATION)
    result = answering.answer_question("What is polymorphism in Java?", {"level": "advanced"}, llm=llm)
    assert len(result["content"].split()) == 330
    assert len(answer_calls(llm)) == 2


def test_the_floor_from_a_lower_level_is_used():
    llm = SequenceLLM([words(450), words(600)], classification=CLASSIFICATION)
    result = answering.answer_question("What is polymorphism in Java?", {"level": "advanced"},
                                       llm=llm, min_words=530)
    assert len(result["content"].split()) == 600
    assert "530-700 words" in answer_calls(llm)[1]["messages"][-1]["content"]


# ------------------------------------------------------------
# ACROSS LEVELS
# ------------------------------------------------------------

def test_deeper_than_the_longest_lower_level():
    generated = {"beginner": {"content": words(300)}, "intermediate": {"content": words(480)}}
    assert deeper_than("advanced", generated) == 481
    assert deeper_than("intermediate", generated) == 301
    assert deeper_than("beginner", generated) == 0
    assert deeper_than("advanced", {}) == 0


def test_each_level_is_asked_to_outgrow_the_ones_before(monkeypatch):
    seen = {}
    real = app_module.answer_question

    def recording(question, preferences, **kwargs):
        seen[preferences["level"]] = kwargs.get("min_words")
        return real(question, preferences, **kwargs)

    monkeypatch.setattr(app_module, "answer_question", recording)
    body = process_generation("Explain recursion in Java", {"level": "beginner", "style": "practical",
                                                            "interests": []})
    lengths = {lv: len(body["variants"][lv]["content"]["content"].split()) for lv in seen}

    assert seen["beginner"] == 0
    assert seen["intermediate"] == lengths["beginner"] + 1
    assert seen["advanced"] == max(lengths["beginner"], lengths["intermediate"]) + 1
