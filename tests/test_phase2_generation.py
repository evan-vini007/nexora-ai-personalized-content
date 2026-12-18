"""
Phase 2: question understanding, personalized prompts, and the
model-backed answer pipeline (with a scripted fake model).
"""

import json

import pytest

import answering
from llm import LLMResult, LLMUnavailable
from prompts import build_answer_messages
from understanding import rule_based_analysis, understand_question


class FakeLLM:
    """Scripted stand-in for a local model."""

    name = "fake"
    model = "fake-model"

    def __init__(self, available=True, classification=None, answer="Answer.",
                 fail_answer=False):
        self.available = available
        self.classification = classification or {
            "domain": "Computer Science",
            "subdomain": "Networking",
            "subject": "TCP vs UDP",
            "difficulty": "basic",
            "intent": "comparison"
        }
        self.answer = answer
        self.fail_answer = fail_answer
        self.calls = []

    def is_available(self):
        return self.available

    def chat(self, messages, temperature=0.3, max_tokens=800, json_schema=None):
        self.calls.append({"messages": messages, "json_schema": json_schema})

        if json_schema is not None:
            text = json.dumps(self.classification)
        elif self.fail_answer:
            raise LLMUnavailable("boom")
        else:
            text = self.answer

        return LLMResult(text=text, model=self.model, latency_ms=5,
                         output_tokens=10, metadata={"done_reason": "stop"})


@pytest.fixture(autouse=True)
def empty_cache():
    answering.clear_cache()
    yield
    answering.clear_cache()


# ------------------------------------------------------------
# Rule-based understanding
# ------------------------------------------------------------

@pytest.mark.parametrize("question, intent", [
    ("What is polymorphism in Java?", "definition"),
    ("Why does recursion sometimes consume more memory than iteration?", "why"),
    ("Explain photosynthesis in simple terms.", "explanation"),
    ("What are the advantages and disadvantages of cloud computing?",
        "advantages_disadvantages"),
    ("Compare TCP and UDP.", "comparison"),
    ("Write a Python program to implement binary search.", "coding"),
    ("How does a neural network learn?", "how"),
    ("Explain the difference between supervised and unsupervised learning.",
        "comparison"),
    ("Calculate 15% of 240.", "mathematics"),
    ("Solve 2x + 3 = 11", "mathematics"),
    ("How to set up a Python virtual environment?", "procedure"),
    ("Why do I get a NullPointerException in Java?", "troubleshooting"),
    ("Java recursion is always faster than iteration.", "claim_assessment"),
    ("Machine learning is 100% accurate.", "claim_assessment"),
    # A topic without a verb is not a statement (end-to-end evaluation)
    ("Stack vs Queue", "comparison"),
    ("TCP guarantees ordered delivery.", "claim_assessment"),
    ("Photosynthesis in green plants", None),
])
def test_rule_based_intent(question, intent):
    assert rule_based_analysis(question)["intent"] == intent


def test_flags_for_code_question():
    flags = rule_based_analysis("Write binary search in Java")

    assert flags["requires_code"]
    assert not flags["requires_calculation"]


def test_percent_claim_is_not_a_calculation():
    flags = rule_based_analysis("Machine learning is 100% accurate.")

    assert not flags["requires_calculation"]


@pytest.mark.parametrize("question", [
    "How do computers compute things?",
    "How to solve a conflict at work?",
    "Why do bridges fail?",
])
def test_no_false_math_or_troubleshooting(question):
    analysis = rule_based_analysis(question)

    assert not analysis["requires_calculation"]
    assert analysis["intent"] != "troubleshooting"


def test_understanding_without_model_marks_fields_as_not_assessed():
    result = understand_question("What is photosynthesis?", None)

    assert result["intent"] == "definition"
    assert result["domain"] == "Unclassified"
    assert result["difficulty"] == "not assessed"
    assert result["sources"]["domain"] == "fallback"


def test_understanding_with_model_records_sources():
    result = understand_question("Compare TCP and UDP.", FakeLLM())

    assert result["domain"] == "Computer Science"
    assert result["subdomain"] == "Networking"
    assert result["difficulty"] == "basic"
    assert result["answer_type"] == "comparison_table"
    assert result["sources"] == {
        "intent": "rules",
        "domain": "model",
        "subject": "model",
        "difficulty": "model"
    }


def test_model_intent_used_only_when_rules_have_none():
    llm = FakeLLM(classification={
        "domain": "Biology", "subdomain": "Botany", "subject": "leaves",
        "difficulty": "basic", "intent": "explanation"
    })

    result = understand_question("Leaves and sunlight?", llm)

    assert result["intent"] == "explanation"
    assert result["sources"]["intent"] == "model"


def test_invalid_model_difficulty_is_not_trusted():
    llm = FakeLLM(classification={
        "domain": "Biology", "subdomain": "", "subject": "x",
        "difficulty": "super hard", "intent": "why"
    })

    assert understand_question("Why x?", llm)["difficulty"] == "not assessed"


# ------------------------------------------------------------
# Prompts: personalization changes presentation, not accuracy rules
# ------------------------------------------------------------

def system_prompt(question, understanding, preferences):
    return build_answer_messages(question, understanding, preferences)[0]["content"]


def test_accuracy_rules_identical_across_levels_and_styles():
    understanding = understand_question("What is TCP?", None)

    prompts = [
        system_prompt("What is TCP?", understanding,
                      {"level": level, "style": style, "interests": ["AI"]})
        for level in ("beginner", "intermediate", "advanced")
        for style in ("story-based", "practical", "visual", "simple")
    ]

    accuracy_block = prompts[0].split("Accuracy rules")[1].split("\n\n")[0]

    assert all(accuracy_block in prompt for prompt in prompts)
    assert len(set(prompts)) == len(prompts)


def test_comparison_and_code_format_rules_are_added():
    understanding = understand_question(
        "Compare TCP and UDP with code in Python", None)

    prompt = system_prompt("q", understanding, {"level": "beginner"})

    assert "comparison table" in prompt
    assert "runnable code" in prompt


def test_claim_statement_asks_for_verdict():
    understanding = understand_question(
        "Java recursion is always faster than iteration.", None)

    prompt = system_prompt("q", understanding, {"level": "beginner"})

    assert "**Verdict: Inaccurate.**" in prompt


# ------------------------------------------------------------
# Answer pipeline
# ------------------------------------------------------------

def test_model_answer_is_not_marked_verified_without_a_verifier():
    result = answering.answer_question(
        "Compare TCP and UDP.", {"level": "beginner", "style": "simple",
                                 "interests": []},
        llm=FakeLLM(answer="TCP is connection-oriented."))

    assert result["content"] == "TCP is connection-oriented."
    assert result["generator"]["backend"] == "fake"
    # Verification is off in unit tests, so nothing is marked as checked.
    assert result["verification"]["available"] is False
    assert result["question_type"] == "comparison"


def test_unavailable_model_falls_back_to_rules():
    result = answering.answer_question(
        "What is inheritance in Java?", {"level": "beginner"},
        llm=FakeLLM(available=False))

    assert result["generator"]["backend"] == "rules"
    assert "not available" in result["generator"]["fallback_reason"]
    assert "Inheritance" in result["content"]


def test_model_failure_mid_answer_falls_back_to_rules():
    result = answering.answer_question(
        "What is inheritance in Java?", {"level": "beginner"},
        llm=FakeLLM(fail_answer=True))

    assert result["generator"]["backend"] == "rules"
    assert result["generator"]["fallback_reason"] == "boom"


def test_repeated_question_is_served_from_cache():
    llm = FakeLLM()
    preferences = {"level": "beginner", "style": "simple", "interests": []}

    first = answering.answer_question("What is TCP?", preferences, llm=llm)
    second = answering.answer_question("  what is  TCP? ", preferences, llm=llm)

    assert first["cached"] is False
    assert second["cached"] is True
    # classification + answer + one length retry (the fake answer is
    # one word); nothing more for the cached second request
    assert len(llm.calls) == 3


def test_different_preferences_are_not_shared_in_cache():
    llm = FakeLLM()

    answering.answer_question("What is TCP?", {"level": "beginner"}, llm=llm)
    result = answering.answer_question("What is TCP?", {"level": "advanced"},
                                       llm=llm)

    assert result["cached"] is False


def test_fallbacks_are_not_cached():
    answering.answer_question("What is TCP?", {}, llm=FakeLLM(available=False))
    result = answering.answer_question("What is TCP?", {}, llm=FakeLLM())

    assert result["generator"]["backend"] == "fake"


# ------------------------------------------------------------
# Level depth is enforced
# ------------------------------------------------------------

class SequenceLLM(FakeLLM):
    """Returns the given answers in order."""

    def __init__(self, answers, **kwargs):
        super().__init__(**kwargs)
        self.answers = list(answers)

    def chat(self, messages, temperature=0.3, max_tokens=800, json_schema=None):
        if json_schema is None and not self.fail_answer:
            self.answer = self.answers.pop(0) if self.answers else self.answer
        return super().chat(messages, temperature, max_tokens, json_schema)


def answer_calls(llm):
    return [c for c in llm.calls if c["json_schema"] is None]


def test_advanced_prompt_requires_depth_not_just_length():
    understanding = understand_question("What is polymorphism in Java?", None)

    prompt = system_prompt("q", understanding,
                           {"level": "advanced", "style": "simple"})

    assert "underlying mechanism" in prompt
    assert "edge cases and limitations" in prompt
    assert "Length: 450-700 words" in prompt
    assert "still cover everything the audience level requires" in prompt


def test_too_short_answer_is_regenerated_once():
    long_answer = "Polymorphism detail. " * 200
    llm = SequenceLLM(["Too short.", long_answer], classification={
        "domain": "Computer Science", "subdomain": "OOP",
        "subject": "polymorphism", "difficulty": "basic", "intent": "definition"})

    result = answering.answer_question(
        "What is polymorphism in Java?", {"level": "advanced"}, llm=llm)

    assert result["content"] == long_answer
    assert result["generator"]["revised_for_requirements"] is True
    retry_prompt = answer_calls(llm)[1]["messages"][-1]["content"]
    assert "only 2 words" in retry_prompt and "advanced" in retry_prompt


def test_retry_happens_at_most_once():
    llm = SequenceLLM(["Short.", "Still short."])

    result = answering.answer_question(
        "What is polymorphism in Java?", {"level": "advanced"}, llm=llm)

    assert result["content"] == "Still short."
    assert len(answer_calls(llm)) == 2


def test_calculations_are_not_padded():
    llm = SequenceLLM(["15% of 240 is **36**."])

    result = answering.answer_question(
        "Calculate 15% of 240.", {"level": "advanced"}, llm=llm)

    assert result["generator"]["revised_for_requirements"] is False
    assert len(answer_calls(llm)) == 1



def test_comparison_without_table_is_revised_once():
    table = "Stacks and queues differ.\n\n| Feature | Stack | Queue |\n|---|---|---|\n| Order | LIFO | FIFO |\n" + "word " * 200
    llm = SequenceLLM(["Stacks are LIFO and queues are FIFO. " * 40, table], classification={
        "domain": "Computer Science", "subdomain": "Data structures",
        "subject": "stack vs queue", "difficulty": "basic", "intent": "comparison"})

    result = answering.answer_question("Stack vs Queue", {"level": "beginner"}, llm=llm)

    assert result["content"] == table
    assert result["generator"]["revised_for_requirements"] is True
    assert "comparison table" in answer_calls(llm)[1]["messages"][-1]["content"]


def test_answer_meeting_requirements_is_not_revised():
    table = "Intro.\n\n| Feature | Stack | Queue |\n|---|---|---|\n| Order | LIFO | FIFO |\n" + "word " * 200
    llm = SequenceLLM([table])

    answering.answer_question("Stack vs Queue", {"level": "beginner"}, llm=llm)

    assert len(answer_calls(llm)) == 1
