"""Learning paths: question -> path topic -> progress -> milestones ->
cumulative assessment -> per-topic mastery -> the next recommendation.

The local model is a scripted fake: it returns a fixed path for the path
prompt and writes quiz questions from the facts it is given.
"""

import json
import random

import pytest

import answering
import app as app_module
import config
import learner_store as store
import learning
import paths
import quiz
from conftest import claim_quiz
from llm import LLMResult
from test_phase18_learning import FactLLM

STUDENT = config.LOCAL_STUDENT_ID


def topic(tid, name, prereqs=(), kind="core", connection=""):
    return {"id": tid, "name": name, "summary": f"About {name.lower()}.", "prerequisites": list(prereqs),
            "kind": kind, "connection": connection or f"{name} builds on what came before."}


JAVA_PATH = {
    "subject": "Java Programming", "asked_topic": "recursion",
    "topics": [
        topic("variables", "Variables and Types"),
        topic("conditions", "Conditional Statements", ["variables"]),
        topic("loops", "Loops", ["conditions"], connection="Loops repeat the decisions made with conditions."),
        topic("methods", "Methods", ["loops"], connection="Methods package loops and logic for reuse."),
        topic("recursion", "Recursion", ["methods"],
              connection="Recursion is a method that calls itself, so it needs methods first."),
        topic("arrays", "Arrays", ["loops"]),
        topic("classes", "Classes and Objects", ["methods"]),
        topic("inheritance", "Inheritance", ["classes"]),
        topic("collections", "Collections Framework", ["arrays", "classes"], kind="enrichment"),
        topic("streams", "Streams API", ["collections"], kind="advanced"),
    ],
}

LESSONS = {
    "Variables and Types": (
        "A variable in Java stores a value of a declared type. "
        "The int type holds whole numbers without a fractional part. "
        "A double holds numbers with a fractional part. "
        "A final variable cannot be assigned a second time."),
    "Conditional Statements": (
        "An if statement runs its block only when its condition is true. "
        "An else block runs when the if condition is false. "
        "A switch statement chooses a branch by comparing one value with constants. "
        "Conditions in Java must evaluate to a boolean value."),
    "Loops": (
        "A for loop repeats a block a counted number of times. "
        "A while loop checks its condition before every pass. "
        "A do-while loop runs its body at least once. "
        "The break statement leaves a loop immediately."),
}


class PathLLM(FactLLM):
    """The fake model: a fixed path for the path prompt, quiz questions otherwise."""

    def __init__(self, path=JAVA_PATH, replies=None, **kw):
        super().__init__(**kw)
        self.path = path
        self.replies = list(replies or [])      # raw texts returned before the path
        self.path_calls = 0

    def chat(self, messages, temperature=0.3, max_tokens=800, json_schema=None):
        if json_schema is paths.PATH_SCHEMA:
            self.path_calls += 1
            text = self.replies.pop(0) if self.replies else json.dumps(self.path)
            return LLMResult(text=text, model=self.model, latency_ms=5)
        return super().chat(messages, temperature, max_tokens, json_schema)


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LEARNERS_PATH", str(tmp_path / "learners.db"))
    monkeypatch.setattr(config, "HISTORY_PATH", str(tmp_path / "history.db"))
    monkeypatch.setattr(config, "CATALOG_PATH", str(tmp_path / "none.json"))
    store._catalog_cache.update(topics=None, content=None)
    answering.clear_cache()
    yield
    store._catalog_cache.update(topics=None, content=None)


def answered(question, subject, lesson="", level="intermediate"):
    lesson = lesson or LESSONS.get(subject, f"{subject} is a topic in Java.")
    body = {
        "status": "success", "topic": question,
        "preferences": {"level": level, "style": "simple", "interests": []},
        "understanding": {"subject": subject, "domain": "Computer Science", "intent": "explanation"},
        "content": {"content": lesson}, "levels": [level],
        "variants": {level: {"status": "ready", "content": {"content": lesson}}},
    }
    saved = app_module.save_interaction(body)
    return {**body, "interaction_id": saved} if isinstance(saved, str) else saved


def learn(question, subject, llm, **explicit):
    return paths.path_for_interaction(answered(question, subject), STUDENT, llm, explicit or None)


def by_id(view):
    return {t["id"]: t for t in view["topics"]}


# ------------------------------------------------------------
# THE MODEL'S PATH IS CHECKED
# ------------------------------------------------------------

def test_a_path_keeps_unique_topics_and_only_earlier_prerequisites():
    data = {"subject": "Java", "asked_topic": "loops", "topics": [
        topic("variables", "Variables"),
        topic("loops", "Loops", ["variables", "methods"]),      # methods comes later: dropped
        topic("loops-again", "loops"),                          # the same topic again: dropped
        topic("methods", "Methods", ["loops", "nowhere"]),
        topic("arrays", "Arrays", ["loops"]),
        topic("classes", "Classes", ["methods"]),
        topic("objects", "Objects", ["classes"]),
    ]}
    path, why = paths.validate_path(data, "Explain Java loops")
    assert why is None
    ids = [t["id"] for t in path["topics"]]
    assert ids == ["variables", "loops", "methods", "arrays", "classes", "objects"]
    assert by_id(path)["loops"]["prerequisites"] == ["variables"]
    assert by_id(path)["methods"]["prerequisites"] == ["loops"]
    assert path["asked_topic"] == "loops"


def test_too_small_a_path_is_rejected():
    path, why = paths.validate_path({"subject": "X", "topics": [topic("a", "Alpha"), topic("b", "Beta")]})
    assert path is None and "2 usable topics" in why


def test_a_broad_question_starts_at_the_first_topic():
    data = dict(JAVA_PATH, asked_topic="streams")       # the model's pick names nothing asked
    path, _ = paths.validate_path(data, "Teach me Java")
    assert path["asked_topic"] == "variables"


def test_a_cut_off_reply_keeps_its_complete_topics():
    text = json.dumps(JAVA_PATH)
    cut = text[:text.index('"id": "streams"') - 2]     # stops inside the last topic
    data = paths._read(cut)
    assert data["subject"] == "Java Programming"
    assert len(data["topics"]) == 9


def test_an_unusable_path_is_asked_for_once_more():
    llm = PathLLM(replies=['{"subject": "Java", "asked_topic": "a", "topics": []}'])
    made = paths.generate_path("Explain Java recursion.", "recursion", "beginner", llm=llm)
    assert llm.path_calls == 2 and len(made["topics"]) == 10


def test_a_path_that_stays_unusable_fails_cleanly():
    llm = PathLLM(replies=["not json", "{}"])
    with pytest.raises(paths.LLMUnavailable):
        paths.generate_path("Explain Java recursion.", "recursion", "beginner", llm=llm)
    assert llm.path_calls == 2


# ------------------------------------------------------------
# EVERY QUESTION JOINS ITS PATH
# ------------------------------------------------------------

def test_a_question_makes_a_path_once_and_later_ones_reuse_it():
    llm = PathLLM()
    first = learn("Explain Java recursion.", "Recursion", llm)
    assert first["subject"] == "Java Programming"
    assert first["current_topic"] == "recursion" and by_id(first)["recursion"]["status"] == "current"
    assert first["progress"] == {"learned": 1, "total": 10, "percent": 10}

    second = learn("How do loops work in Java?", "Loops", llm)
    assert llm.path_calls == 1                       # mapped by its words, no model call
    assert second["path_id"] == first["path_id"]
    assert by_id(second)["loops"]["status"] == "current"
    assert by_id(second)["recursion"]["status"] == "learned"
    assert second["progress"]["learned"] == 2


def test_learn_next_names_the_path_topic_explicitly():
    llm = PathLLM()
    first = learn("Explain Java recursion.", "Recursion", llm)
    nxt = learn("Tell me about this.", "something", llm, path_id=first["path_id"], topic_id="arrays")
    assert nxt["current_topic"] == "arrays" and llm.path_calls == 1


def test_without_the_model_a_new_subject_has_no_path():
    with pytest.raises(paths.PathUnavailable):
        learn("Explain Java recursion.", "Recursion", PathLLM(available=False))


# ------------------------------------------------------------
# RECOMMENDATIONS, WITH THE REASON
# ------------------------------------------------------------

def test_c_a_missing_prerequisite_comes_first():
    view = learn("Explain Java recursion.", "Recursion", PathLLM())
    rec = view["recommendation"]
    assert rec["action"] == "prerequisite" and rec["topic"] == "Methods"
    assert "Recursion builds on Methods" in rec["reason"]


def test_a_the_next_topic_builds_on_the_one_just_learned():
    llm = PathLLM()
    for subject in ("Variables and Types", "Conditional Statements"):
        view = learn(f"Explain {subject} in Java.", subject, llm)
    rec = view["recommendation"]
    assert rec["topic"] == "Loops" and rec["action"] == "next"
    assert rec["reason"].startswith("You've learned Conditional Statements.")
    assert "Loops repeat the decisions" in rec["reason"]


def test_e_a_weak_topic_is_reviewed_before_moving_on():
    llm = PathLLM()
    for subject in ("Variables and Types", "Conditional Statements", "Loops"):
        view = learn(f"Explain {subject} in Java.", subject, llm)
    paths.record_assessment(view["path_id"], STUDENT, {"loops": (1, 4), "conditions": (4, 4)}, "t1")
    view = paths.view(paths.get_path(view["path_id"]), STUDENT)
    assert by_id(view)["loops"]["weak"] and not by_id(view)["conditions"]["weak"]
    rec = view["recommendation"]
    assert rec["action"] == "review" and rec["topic"] == "Loops"
    assert "25%" in rec["reason"] and "Methods" in rec["reason"]


def test_mastered_topics_are_not_recommended_again():
    llm = PathLLM()
    for subject in ("Variables and Types", "Conditional Statements"):
        view = learn(f"Explain {subject} in Java.", subject, llm)
    paths.record_assessment(view["path_id"], STUDENT, {"variables": (4, 4), "conditions": (4, 4)}, "t1")
    view = paths.view(paths.get_path(view["path_id"]), STUDENT)
    assert view["recommendation"]["topic"] == "Loops"


# ------------------------------------------------------------
# PROGRESS AND MILESTONES
# ------------------------------------------------------------

def test_milestones_unlock_with_learned_topics():
    llm = PathLLM()
    view = learn("Explain Java variables.", "Variables and Types", llm)
    unlocked = {m["key"]: m["unlocked"] for m in view["milestones"]}
    assert unlocked == {"topic_check": False, "module": False, "challenge": False, "final": False}
    assert view["next_milestone"]["key"] == "topic_check" and view["next_milestone"]["topics_needed"] == 1

    view = learn("Explain Java conditions.", "Conditional Statements", llm)
    assert view["progress"]["percent"] == 20
    assert [m["key"] for m in view["milestones"] if m["unlocked"]] == ["topic_check"]

    for tid in ("loops", "methods", "recursion"):
        paths.mark_learned(view["path_id"], tid)
    view = paths.view(paths.get_path(view["path_id"]), STUDENT)
    assert view["progress"]["percent"] == 50
    assert view["next_milestone"]["key"] == "challenge" and view["next_milestone"]["topics_needed"] == 3


def test_f_a_complete_path_unlocks_the_final_assessment():
    view = learn("Explain Java variables.", "Variables and Types", PathLLM())
    for t in JAVA_PATH["topics"]:
        paths.mark_learned(view["path_id"], t["id"])
    view = paths.view(paths.get_path(view["path_id"]), STUDENT)
    assert view["complete"] and view["progress"]["percent"] == 100
    assert all(m["unlocked"] for m in view["milestones"]) and view["next_milestone"] is None
    assert view["recommendation"]["action"] == "complete"
    assert "Final Assessment is unlocked" in view["recommendation"]["reason"]


# ------------------------------------------------------------
# CUMULATIVE ASSESSMENTS
# ------------------------------------------------------------

def three_topics_learned(llm):
    for subject in ("Variables and Types", "Conditional Statements", "Loops"):
        view = learn(f"Explain {subject} in Java.", subject, llm)
    return view


def test_d_an_assessment_covers_every_studied_topic():
    llm = PathLLM()
    view = three_topics_learned(llm)
    lessons = app_module._lessons(view)
    assert set(lessons) == {"variables", "conditions", "loops"}

    made = quiz.create_assessment(view, "topic_check", lessons, llm, rng=random.Random(2))
    assert quiz.MIN_QUESTIONS <= len(made["questions"]) <= quiz.MAX_QUESTIONS
    assert set(made["topic_of"].values()) == {"variables", "conditions", "loops"}
    assert made["assessment_label"] == "Topic Check" and made["path_id"] == view["path_id"]
    # the blueprint: one question per topic first
    assert [b["topic"] for b in made["blueprint"][:3]] == [
        "Variables and Types", "Conditional Statements", "Loops"]


def test_d_the_result_gives_mastery_per_topic():
    llm = PathLLM()
    view = three_topics_learned(llm)
    made = quiz.create_assessment(view, "topic_check", app_module._lessons(view), llm, rng=random.Random(2))
    answers = {}
    for q in made["questions"]:
        wrong = made["topic_of"][q["id"]] == "loops"
        answers[q["id"]] = (q["answer_index"] + 1) % 4 if wrong else q["answer_index"]
    result = quiz.grade(made, answers)
    scores = quiz.per_topic_scores(made, result)
    assert scores["loops"][0] == 0 and scores["variables"][0] == scores["variables"][1]
    paths.record_assessment(view["path_id"], STUDENT, scores, "quiz:x")
    after = by_id(paths.view(paths.get_path(view["path_id"]), STUDENT))
    assert after["loops"]["weak"] and after["variables"]["mastery"] > after["loops"]["mastery"]


def test_one_studied_topic_is_not_enough_for_an_assessment():
    llm = PathLLM()
    view = learn("Explain Java variables.", "Variables and Types", llm)
    with pytest.raises(quiz.QuizError) as error:
        quiz.create_assessment(view, "topic_check", app_module._lessons(view), llm)
    assert error.value.kind == "too_few"


# ------------------------------------------------------------
# THE ROUTES
# ------------------------------------------------------------

@pytest.fixture
def client(monkeypatch):
    llm = PathLLM()
    monkeypatch.setattr(app_module, "get_backend", lambda: llm)
    monkeypatch.setattr(app_module, "get_nli", lambda: None)
    return app_module.app.test_client()


def test_the_path_route_maps_an_answer_and_returns_it_again(client):
    saved = answered("Explain Java recursion.", "Recursion")
    first = client.post("/learning/path", json={"interaction_id": saved["interaction_id"]}).get_json()
    again = client.post("/learning/path", json={"interaction_id": saved["interaction_id"]}).get_json()
    assert first["status"] == "success" and first["path"]["current_topic"] == "recursion"
    assert again["path"]["path_id"] == first["path"]["path_id"]
    listed = client.get("/learning/paths").get_json()["paths"]
    assert [p["path_id"] for p in listed] == [first["path"]["path_id"]]


def test_an_unknown_answer_has_no_path(client):
    assert client.post("/learning/path", json={"interaction_id": "nope"}).status_code == 404


def test_a_locked_assessment_says_what_unlocks_it(client):
    saved = answered("Explain Java variables.", "Variables and Types")
    view = client.post("/learning/path", json={"interaction_id": saved["interaction_id"]}).get_json()["path"]
    reply = client.post(f"/learning/paths/{view['path_id']}/assessment", json={"kind": "module"})
    assert reply.status_code == 409
    body = reply.get_json()
    assert body["status"] == "locked" and body["milestone"]["topics_needed"] == 4


def test_an_unlocked_assessment_is_made_and_graded_per_topic(client):
    for subject in ("Variables and Types", "Conditional Statements", "Loops"):
        saved = answered(f"Explain {subject} in Java.", subject)
        view = client.post("/learning/path", json={"interaction_id": saved["interaction_id"]}).get_json()["path"]
    made = client.post(f"/learning/paths/{view['path_id']}/assessment", json={"kind": "topic_check"})
    assert made.status_code == 201
    payload = made.get_json()
    quiz_data = payload.get("quiz") or payload
    # reopened, not remade, until it is submitted
    again = client.post(f"/learning/paths/{view['path_id']}/assessment", json={"kind": "topic_check"}).get_json()
    assert (again.get("quiz") or again)["id"] == quiz_data["id"]

    stored, _ = learning.get_quiz(quiz_data["id"])
    answers = {q["id"]: q["answer_index"] for q in stored["questions"]}
    result = client.post(f"/learning/quiz/{quiz_data['id']}/submit", json={"answers": answers}).get_json()
    path = result.get("path") or (result.get("result") or {}).get("path")
    assert path is not None
    assert all(by_id(path)[t]["mastery"] is not None for t in ("variables", "conditions", "loops"))
    attempt = next(m for m in path["milestones"] if m["key"] == "topic_check")["last_attempt"]
    assert attempt["submitted"] and attempt["accuracy"] == 100


def test_c_a_narrow_answer_suggests_the_next_topic_instead_of_an_error(client):
    saved = answered("Explain Java recursion.", "Recursion",
                     lesson="Recursion is a method calling itself. A base case stops it.")
    client.post("/learning/path", json={"interaction_id": saved["interaction_id"]})
    # phase 42: too few facts never qualify, so no quiz is prepared or opened
    reply = claim_quiz(client, saved["interaction_id"], "intermediate")
    assert reply.status_code == 409
    body = reply.get_json()
    assert body["prep"]["state"] == "NOT_ELIGIBLE" and "fewer than five" in body["message"]
    # the path still recommends what comes next
    view = client.post("/learning/path", json={"interaction_id": saved["interaction_id"]}).get_json()["path"]
    assert view["recommendation"]["topic"] == "Methods" and view["recommendation"]["reason"]


def test_an_answer_quiz_is_evidence_on_its_path_topic(client):
    saved = answered("Explain Java loops.", "Loops", lesson=LESSONS["Loops"] + " " + LESSONS[
        "Conditional Statements"])
    client.post("/learning/path", json={"interaction_id": saved["interaction_id"]})
    made = claim_quiz(client, saved["interaction_id"], "intermediate").get_json()
    stored, _ = learning.get_quiz(made["quiz"]["id"])
    answers = {q["id"]: (q["answer_index"] + 1) % 4 for q in stored["questions"]}     # all wrong
    result = client.post(f"/learning/quiz/{stored['id']}/submit", json={"answers": answers}).get_json()
    loops = by_id(result["result"]["path"])["loops"]
    assert loops["weak"] and loops["last_score"] == 0
    # priority 1 still holds: Loops builds on Conditional Statements, not studied yet
    rec = result["result"]["path"]["recommendation"]
    assert rec["action"] == "prerequisite" and rec["topic"] == "Conditional Statements"


def test_a_question_naming_only_the_subject_starts_at_the_first_topic():
    data = {"subject": "Photosynthesis Fundamentals", "asked_topic": "equation", "topics": [
        topic("plants", "Plants and Growth"), topic("co2", "Carbon Dioxide", ["plants"]),
        topic("water", "Water", ["plants"]), topic("light", "Light", ["plants"]),
        topic("chlorophyll", "Chlorophyll", ["light"]),
        topic("equation", "Photosynthesis Equation", ["co2", "water"], kind="enrichment")]}
    path, _ = paths.validate_path(data, "Explain photosynthesis. photosynthesis")
    assert path["asked_topic"] == "plants"
    # a specific question keeps the model's choice
    path, _ = paths.validate_path(data, "What is the photosynthesis equation? photosynthesis equation")
    assert path["asked_topic"] == "equation"


def test_an_assessment_plans_spare_questions():
    llm = PathLLM()
    view = three_topics_learned(llm)
    learned = [t for t in view["topics"] if t["learned"]]
    plan = quiz.assessment_blueprint(learned, app_module._lessons(view), "topic_check")
    assert len(plan) == quiz.MIN_QUESTIONS + quiz.ASSESSMENT_SPARE
