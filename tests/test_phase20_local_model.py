"""The local model is the primary generator; fallbacks are controlled and honest.

Root cause fixed: a request queued behind another one (or a cold model
load) timed out after 60 s, and that one timeout made every request for
the next 60 s fall back to the rule-based generator, whose placeholder
("no built-in explanation") was shown as the answer.
"""

import json

import pytest

import answering
import app as app_module
import config
from answering import ModelUnavailableError, unavailable_message
from llm import LLMResult, LLMUnavailable

LONG = ("Java is an object-oriented programming language. Its core concepts are classes and objects, "
        "inheritance, polymorphism, encapsulation and abstraction. ") * 30


class Model:
    """A local model that answers, or fails with a given kind."""

    name, model = "ollama", "qwen2.5:3b"

    def __init__(self, answers=(LONG,), fail=None, fail_after=None, state="ready"):
        self.answers = list(answers)
        self.fail = fail
        self.fail_after = fail_after
        self.state = state
        self.calls = 0

    def is_available(self):
        return self.state in ("ready", "busy")

    def health(self, deep=False):
        return {"state": self.state, "detail": f"state {self.state}", "host": config.OLLAMA_HOST,
                "model": self.model, "installed": [], "generation": "not_checked"}

    def chat(self, messages, temperature=0.3, max_tokens=800, json_schema=None, on_token=None):
        if json_schema is not None:
            return LLMResult(text=json.dumps({"domain": "Computer Science", "subdomain": "Java",
                                              "subject": "core concepts of Java", "difficulty": "basic",
                                              "intent": "explanation"}), model=self.model, latency_ms=1)
        self.calls += 1
        if self.fail and (self.fail_after is None or self.calls > self.fail_after):
            raise LLMUnavailable("simulated", self.fail)
        text = self.answers.pop(0) if self.answers else LONG
        return LLMResult(text=text, model=self.model, latency_ms=5, metadata={"done_reason": "stop"})


@pytest.fixture(autouse=True)
def empty_cache():
    answering.clear_cache()
    yield
    answering.clear_cache()


def ask(question, llm, level="beginner"):
    return answering.answer_question(question, {"level": level, "style": "simple", "interests": []}, llm=llm)


def test_any_question_is_answered_by_the_local_model():
    for question in ("Core Concepts of Java", "How does OSPF work?", "Explain the history of jazz harmony"):
        result = ask(question, Model())
        assert result["generator"]["backend"] == "ollama" and result["generator"]["fallback_reason"] is None
        assert "no built-in explanation" not in result["content"]


def test_a_failed_revision_keeps_the_first_answer():
    short = "Java has classes. " * 40           # too short for the level: a revision is asked
    result = ask("Core Concepts of Java", Model(answers=(short,), fail="busy", fail_after=1), level="advanced")
    assert result["generator"]["backend"] == "ollama" and result["content"].strip() == short.strip()


def test_a_busy_model_falls_back_in_order_curated_then_evidence_then_status():
    # curated notes exist for inheritance: offline answer from them
    curated = ask("What is inheritance in Java?", Model(fail="busy"))
    assert curated["generator"]["backend"] == "rules"
    assert curated["generator"]["offline_source"] == "curated notes"

    # strong evidence (the curated photosynthesis note): an answer quoting it
    evidence = ask("What is photosynthesis?", Model(fail="timeout"))
    assert evidence["generator"]["backend"] == "evidence"
    assert "reference sources" in evidence["content"]

    # nothing to stand in: a clear status, never a placeholder answer
    with pytest.raises(ModelUnavailableError) as error:
        ask("Explain the tuning of a medieval Byzantine lute", Model(fail="busy"))
    assert error.value.kind == "busy" and "did not answer in time" in str(error.value)


@pytest.mark.parametrize("state, phrase", [
    ("service_unreachable", "no Ollama server answers at"),
    ("model_missing", "ollama pull"),
])
def test_an_unavailable_model_gives_an_actionable_status(state, phrase):
    with pytest.raises(ModelUnavailableError) as error:
        ask("Explain the tuning of a medieval Byzantine lute", Model(state=state))
    assert phrase in str(error.value) and error.value.kind == state
    assert config.LLM_MODEL in str(error.value) or config.OLLAMA_HOST in str(error.value)


def test_status_messages_name_the_configuration():
    assert config.OLLAMA_HOST in unavailable_message("service_unreachable")
    assert f"ollama pull {config.LLM_MODEL}" in unavailable_message("model_missing")
    assert "NEXORA_LLM_BACKEND=rules" in unavailable_message("rules_mode")


def test_offline_answers_are_not_cached():
    ask("What is photosynthesis?", Model(fail="busy"))
    model = Model()
    again = ask("What is photosynthesis?", model)
    assert again["generator"]["backend"] == "ollama" and model.calls == 1


def test_the_api_reports_the_status_not_a_fake_answer(monkeypatch):
    monkeypatch.setattr(answering, "get_backend", lambda: Model(state="service_unreachable"))
    response = app_module.app.test_client().post(
        "/generate", json={"topic": "Explain the tuning of a medieval Byzantine lute"})
    data = response.get_json()
    assert data["status"] == "error" and "Start Ollama" in data["message"]
    assert "Traceback" not in data["message"]


def test_health_reports_the_model_state(monkeypatch):
    monkeypatch.setattr(app_module, "get_backend", lambda: Model(state="model_missing"))
    llm = app_module.app.test_client().get("/health").get_json()["llm"]
    assert llm["state"] == "model_missing" and llm["available"] is False and llm["detail"]



def test_the_status_names_the_model_and_server_actually_used():
    message = unavailable_message("model_missing", model="other-model:7b", host="http://gpu-box:11434")
    assert "other-model:7b" in message and "ollama pull other-model:7b" in message
    assert "http://gpu-box:11434" in unavailable_message("service_unreachable", host="http://gpu-box:11434")


FRAMED = ("Accuracy rules have been applied. Here's the answer tailored to the context of Sports & Fitness: "
          "Java, in the context of Sports & Fitness, can be thought of as a tool for analyzing performance data. ") * 25


def test_an_answer_framed_around_the_interest_is_revised():
    model = Model(answers=(FRAMED, LONG))
    result = answering.answer_question("Core Concepts of Java", {"level": "beginner", "style": "simple",
                                                                 "interests": ["Sports & Fitness"]}, llm=model)
    assert result["generator"]["revised_for_requirements"] is True
    assert result["content"].strip() == LONG.strip() and model.calls == 2


def test_an_interest_used_for_an_example_is_fine():
    from prompts import framing_problem
    text = ("Java is an object-oriented language. Its core concepts are classes and objects.\n"
            "### Inheritance\nFor example, in a football club app, a Player class can extend Person.")
    assert framing_problem(text, {"interests": ["Sports & Fitness"]}) is None
    assert framing_problem(text, {"interests": []}) is None
