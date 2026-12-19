"""A focused answer never fails its quiz: it is widened with its connected
topic and ONE combined 5-8 question quiz covers both.

answer (few facts) -> connected topic (learning path, learner's mastery)
-> its lesson (earlier answer, or written by the model and verified)
-> one blueprint over both -> one quiz -> mastery for both topics
"""

import json
import random

import pytest

import answering
import app as app_module
import config
import connect
import learner_store as store
import learning
import paths
import quiz
from llm import LLMResult
from test_phase18_learning import FactLLM
from test_phase21_learning_paths import JAVA_PATH, LESSONS, answered, by_id

STUDENT = config.LOCAL_STUDENT_ID

# 3 distinct facts: too few for a quiz on its own
NARROW = ("Recursion is a technique where a method calls itself to solve a smaller problem. "
          "Every recursive method needs a base case that stops the calls. "
          "Each recursive call is placed on the call stack until the base case returns.")

TOPIC_LESSONS = {
    "Methods": (
        "A method in Java is a named block of code that performs one task. "
        "A method declares a return type before its name, or void when it returns nothing. "
        "Parameters let a caller pass values into a method when it is called. "
        "A return statement sends a value back to the code that called the method. "
        "Methods let programmers reuse the same code instead of copying it. "
        "Recursion depends on methods because a recursive method calls itself by name."),
    "Arrays": (
        "An array in Java stores a fixed number of values of the same type. "
        "Each element of an array is reached through an index starting at zero. "
        "The length field of an array gives the number of elements it holds. "
        "Arrays are often processed with loops that visit every index in turn. "
        "An array cannot grow after it has been created with its size."),
}


class ConnectLLM(FactLLM):
    """The fake model: the path, lessons for connected topics, quiz questions."""

    def __init__(self, path=JAVA_PATH, lessons=TOPIC_LESSONS, pick=None, **kw):
        super().__init__(**kw)
        self.path, self.lessons, self.pick = path, lessons, pick
        self.lesson_calls, self.pick_calls = [], 0

    def chat(self, messages, temperature=0.3, max_tokens=800, json_schema=None):
        if json_schema is paths.PATH_SCHEMA:
            return LLMResult(text=json.dumps(self.path), model=self.model, latency_ms=5)
        if json_schema is connect.PICK_SCHEMA:
            self.pick_calls += 1
            return LLMResult(text=json.dumps(self.pick or {}), model=self.model, latency_ms=5)
        if json_schema is None and messages[0]["content"] == connect.LESSON_SYSTEM:
            name = messages[-1]["content"].split("\n")[0].replace("TOPIC: ", "")
            self.lesson_calls.append(name)
            return LLMResult(text=self.lessons.get(name, "Short."), model=self.model, latency_ms=5)
        return super().chat(messages, temperature, max_tokens, json_schema)


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LEARNERS_PATH", str(tmp_path / "learners.db"))
    monkeypatch.setattr(config, "HISTORY_PATH", str(tmp_path / "history.db"))
    monkeypatch.setattr(config, "CATALOG_PATH", str(tmp_path / "none.json"))
    # the claim check needs the evidence index and NLI model: a fake here
    monkeypatch.setattr(connect, "verify_lesson", lambda lesson, subject: (lesson, {"claims": 0}))
    store._catalog_cache.update(topics=None, content=None)
    answering.clear_cache()
    yield
    store._catalog_cache.update(topics=None, content=None)


def on_path(question, subject, lesson, llm):
    saved = answered(question, subject, lesson=lesson)
    view = paths.path_for_interaction(saved, STUDENT, llm)
    return saved, view


def make(saved, llm, level="intermediate"):
    connector = connect.make_connector(saved, level, STUDENT, llm)
    return quiz.create(saved, level, llm, connect=connector, rng=random.Random(3))


# ------------------------------------------------------------
# THE CONNECTED TOPIC
# ------------------------------------------------------------

def test_1_a_narrow_answer_gets_one_combined_quiz():
    llm = ConnectLLM()
    saved, _ = on_path("Explain Java recursion.", "Recursion", NARROW, llm)
    made = make(saved, llm)
    assert quiz.MIN_QUESTIONS <= len(made["questions"]) <= quiz.MAX_QUESTIONS
    combined = made["combined"]
    # Recursion builds on Methods, not studied yet: the missing prerequisite first
    assert combined["connected"]["name"] == "Methods"
    assert "Recursion builds on Methods" in combined["connected"]["reason"]
    assert combined["current"]["name"] == "Recursion"
    assert set(made["topic_of"].values()) == {"current", "connected"}
    assert {q["concept"] for q in made["questions"]} == {"Recursion", "Methods"}
    # one blueprint: the current answer's questions first
    roles = [made["topic_of"][q["id"]] for q in made["questions"]]
    assert roles == sorted(roles, key=lambda r: r != "current")


def test_every_question_has_its_own_fact():
    llm = ConnectLLM()
    saved, _ = on_path("Explain Java recursion.", "Recursion", NARROW, llm)
    made = make(saved, llm)
    sources = [q["source"] for q in made["questions"]]
    assert len(sources) == len(set(sources))


def test_the_relation_between_the_topics_is_asked_first_from_the_connected_lesson():
    current = quiz.knowledge_targets(NARROW)
    connected = quiz.knowledge_targets(TOPIC_LESSONS["Methods"])
    chosen, spares = quiz.combined_blueprint(current, connected, [], quiz._words("Recursion"))
    assert chosen[:3] == current
    assert "recursive method calls itself" in chosen[3]
    assert len(chosen) == quiz.COMBINED_PLAN


def test_a_mastered_topic_is_not_chosen():
    llm = ConnectLLM()
    saved, view = on_path("Explain Java recursion.", "Recursion", NARROW, llm)
    paths.record_assessment(view["path_id"], STUDENT, {"methods": (5, 5)}, "m1")
    paths.record_assessment(view["path_id"], STUDENT, {"methods": (5, 5)}, "m2")
    made = make(saved, llm)
    assert made["combined"]["connected"]["name"] != "Methods"
    assert "Methods" not in llm.lesson_calls


def test_a_topic_the_learner_studied_reuses_their_answer():
    llm = ConnectLLM()
    on_path("Explain Java methods.", "Methods", TOPIC_LESSONS["Methods"], llm)
    saved, _ = on_path("Explain Java recursion.", "Recursion", NARROW, llm)
    made = make(saved, llm)
    connected = made["combined"]["connected"]
    assert connected["name"] == "Methods" and connected["source"] == "your earlier answer"
    assert llm.lesson_calls == []                   # no model call for the lesson


def test_a_thin_connected_lesson_moves_on_to_the_next_topic():
    llm = ConnectLLM(lessons={"Methods": "Methods are useful.", "Arrays": TOPIC_LESSONS["Arrays"]})
    saved, _ = on_path("Explain Java recursion.", "Recursion", NARROW, llm)
    made = make(saved, llm)
    assert llm.lesson_calls[0] == "Methods"
    assert made["combined"]["connected"]["name"] != "Methods"
    assert len(llm.lesson_calls) <= connect.MAX_TRIES


def test_contradicted_sentences_are_removed_from_a_written_lesson(monkeypatch):
    false = "A return statement sends a value back to the code that called the method."
    monkeypatch.setattr(connect, "verify_lesson", lambda lesson, subject: (
        " ".join(s for s in quiz.lesson_sentences(lesson) if s != false), {"claims": 6, "removed": 1}))
    llm = ConnectLLM()
    saved, _ = on_path("Explain Java recursion.", "Recursion", NARROW, llm)
    made = make(saved, llm)
    assert false not in made["combined"]["connected"]["lesson"]
    assert all(q["source"] != false for q in made["questions"])
    assert made["combined"]["connected"]["verification"]["removed"] == 1


def test_off_a_path_the_model_picks_the_connected_topic():
    pick = {"topic": "Cellular Respiration", "reason": "It uses the glucose that photosynthesis makes.",
            "lesson": " ".join([
                "Cellular respiration breaks down glucose to release energy for the cell.",
                "It takes place mainly in the mitochondria of plant and animal cells.",
                "Respiration uses oxygen and produces carbon dioxide and water.",
                "The energy released is stored in molecules of ATP.",
                "Plants use the glucose made in photosynthesis as the fuel for respiration."])}
    llm = ConnectLLM(pick=pick)
    lesson = ("Photosynthesis is how green plants make glucose from light energy. "
              "It takes place in the chloroplasts of leaf cells. "
              "Chlorophyll absorbs mostly red and blue light.")
    saved = answered("Explain photosynthesis.", "Photosynthesis", lesson=lesson)
    made = make(saved, llm)
    assert llm.pick_calls == 1
    assert made["combined"]["connected"]["name"] == "Cellular Respiration"
    assert made["combined"]["path_id"] is None
    assert quiz.MIN_QUESTIONS <= len(made["questions"]) <= quiz.MAX_QUESTIONS


def test_an_answer_with_enough_facts_is_quizzed_alone():
    llm = ConnectLLM()
    lesson = TOPIC_LESSONS["Methods"] + " " + LESSONS["Loops"]
    saved, _ = on_path("Explain Java methods.", "Methods", lesson, llm)
    made = make(saved, llm)
    assert "combined" not in made and llm.lesson_calls == []


def test_a_solo_quiz_that_falls_short_is_widened():
    # the blind check disagrees with every question on a fact about loops
    # (and on the return statement and return type: facts, since prose
    # naming a keyword is no longer taken for code); Loops (Methods'
    # missing prerequisite) is the connected topic
    llm = ConnectLLM(disagree=("while loop", "for loop", "break", "do-while", "return statement", "return type"),
                     lessons={"Loops": TOPIC_LESSONS["Arrays"]})
    lesson = TOPIC_LESSONS["Methods"] + " " + LESSONS["Loops"]
    saved, _ = on_path("Explain Java methods.", "Methods", lesson, llm)
    made = make(saved, llm)
    assert made["combined"]["connected"]["name"] == "Loops"
    assert len(made["questions"]) >= quiz.MIN_QUESTIONS
    roles = set(made["topic_of"].values())
    assert roles == {"current", "connected"}        # the questions kept from the first round stay


def test_when_nothing_connects_the_learner_sees_no_counts():
    llm = ConnectLLM(lessons={})                    # every lesson too thin, no pick
    saved, _ = on_path("Explain Java recursion.", "Recursion", NARROW, llm)
    with pytest.raises(quiz.QuizError) as error:
        make(saved, llm)
    assert error.value.kind == "too_few" and str(error.value) == quiz.KEEP_LEARNING
    assert len(llm.lesson_calls) <= connect.MAX_TRIES


# ------------------------------------------------------------
# THE ROUTES
# ------------------------------------------------------------

@pytest.fixture
def client(monkeypatch):
    llm = ConnectLLM()
    monkeypatch.setattr(app_module, "get_backend", lambda: llm)
    monkeypatch.setattr(app_module, "get_nli", lambda: None)
    return app_module.app.test_client()


def test_the_route_returns_the_combined_quiz_and_its_connection(client):
    saved = answered("Explain Java recursion.", "Recursion", lesson=NARROW)
    client.post("/learning/path", json={"interaction_id": saved["interaction_id"]})
    # a combined quiz only when asked for (phase 41: never automatically)
    reply = client.post("/learning/quiz", json={"interaction_id": saved["interaction_id"],
                                                "level": "intermediate", "widen": True})
    assert reply.status_code == 201
    public = reply.get_json()["quiz"]
    assert public["combined"]["connected"]["name"] == "Methods"
    assert public["combined"]["connected"]["lesson"]          # the learner reads it first
    assert all("answer_index" not in q and "source" not in q for q in public["questions"])


def test_submitting_updates_both_topics_and_the_path(client):
    saved = answered("Explain Java recursion.", "Recursion", lesson=NARROW)
    client.post("/learning/path", json={"interaction_id": saved["interaction_id"]})
    made = client.post("/learning/quiz", json={"interaction_id": saved["interaction_id"],
                                               "level": "intermediate", "widen": True}).get_json()["quiz"]
    stored, _ = learning.get_quiz(made["id"])
    answers = {q["id"]: q["answer_index"] if stored["topic_of"][q["id"]] == "current"
               else (q["answer_index"] + 1) % 4 for q in stored["questions"]}
    result = client.post(f"/learning/quiz/{made['id']}/submit", json={"answers": answers}).get_json()["result"]
    view = result["path"]
    topics = by_id(view)
    assert view["current_topic"] == "methods" and topics["methods"]["learned"]
    assert topics["methods"]["weak"] and topics["recursion"]["mastery"] > topics["methods"]["mastery"]
    # the connected lesson counts as studied material for later assessments
    assert "methods" in app_module._lessons(view)


def test_a_failed_quiz_says_why_without_an_error(client, monkeypatch):
    def failing(*args, **kwargs):
        raise quiz.QuizError("NEXORA could verify only 4 of the questions", "unverified")
    monkeypatch.setattr(quiz, "create", failing)
    saved = answered("Explain Java recursion.", "Recursion", lesson=NARROW)
    body = client.post("/learning/quiz", json={"interaction_id": saved["interaction_id"],
                                               "level": "intermediate"}).get_json()
    # phase 41: the actual reason, not a generic "keep learning", and no HTTP error
    assert body["status"] == "too_few" and body["reason"] == "unverified"
    assert "verify only 4" in body["message"]


# ------------------------------------------------------------
# FOUND ON THE REAL MODEL: MAPPING AND THIN LESSONS
# ------------------------------------------------------------

def test_a_topic_the_question_names_is_chosen_even_when_the_module_has_its_name():
    data = {"subject": "Java Recursion", "asked_topic": "functions-basics", "topics": [
        {"id": "functions-basics", "name": "Functions Basics", "prerequisites": []},
        {"id": "recursion-basics", "name": "Recursion Basics", "prerequisites": ["functions-basics"]},
        {"id": "arrays", "name": "Java Arrays", "prerequisites": []},
        {"id": "practice", "name": "Recursion Practice", "prerequisites": ["recursion-basics"]},
        {"id": "strings", "name": "Java Strings", "prerequisites": []},
        {"id": "examples", "name": "Java Recursion Examples", "prerequisites": ["practice"]}]}
    path, _ = paths.validate_path(data, "Explain Java recursion. Recursion in Java")
    assert path["asked_topic"] == "recursion-basics"


def test_a_question_on_another_subject_is_not_put_on_a_path_sharing_a_word():
    llm = ConnectLLM()
    on_path("Explain Java recursion.", "Recursion", NARROW, llm)
    path, topic_id, _ = paths.find_topic(STUDENT, "Python functions Explain Python functions.")
    assert path is None
    path, topic_id, _ = paths.find_topic(STUDENT, "Loops How do loops work in Java?")
    assert path is not None and topic_id == "loops"


def test_a_thin_connected_lesson_brings_in_a_second_connected_topic():
    thin = ("A method in Java is a named block of code that performs one task. "
            "Parameters let a caller pass values into a method when it is called. "
            "Methods let programmers reuse the same code instead of copying it.")
    llm = ConnectLLM(lessons={"Methods": thin, "Arrays": TOPIC_LESSONS["Arrays"],
                              "Classes and Objects": TOPIC_LESSONS["Arrays"]},
                     disagree=("named block", "pass values"))
    saved, _ = on_path("Explain Java recursion.", "Recursion", NARROW, llm)
    made = make(saved, llm)
    combined = made["combined"]
    assert combined["connected"]["name"] == "Methods" and combined["second"]["name"]
    assert len(made["questions"]) >= quiz.MIN_QUESTIONS
    assert "second" in made["topic_of"].values()


def test_sentences_about_the_learner_are_not_lesson_facts():
    text = connect._clean_lesson("## Lambdas\nLambda functions are small anonymous functions in Python. "
                                 "They are a natural next step for students who have learned functions. "
                                 "Map applies a function to every item of a list.")
    assert "students" not in text and "Lambda functions are small" in text and "Map applies" in text
