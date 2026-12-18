"""Phase 7 of the platform: module and final assessments built from the
curriculum objectives and the lessons the learner studied, graded on the
server; the knowledge graph and the recommendations that follow from it.

The local model is the scripted FactLLM: it writes one question per fact
it is given, and its blind re-answer agrees with the key unless told not to.
"""

import os
import shutil
import time

import pytest

import accounts
import answering
import app as app_module
import config
import course_assessments as ca
import courses
import knowledge_graph as kg
import learner_store as store
import learning
import progress
import quiz
from test_phase18_learning import FactLLM

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ME = "local-learner"
COURSE = "object-oriented-programming"

NOUNS = ["compiler", "runtime", "library", "module", "variable", "record", "buffer", "service", "parser", "engine"]
THINGS = ["state", "contract", "identity", "behaviour", "boundary", "lifetime", "visibility", "ownership"]
ACTS = ["testing", "deployment", "maintenance", "refactoring", "debugging", "review", "packaging", "profiling"]
OPENERS = ["Careful designers", "Large teams", "Experienced reviewers", "Automated checkers", "Library authors",
           "Embedded developers", "Game studios", "Database vendors"]
VERBS = ["protects", "documents", "validates", "isolates", "caches", "measures", "schedules", "encrypts"]


def lesson_text(lesson, salt=0):
    """A lesson answer with one sentence per objective and several other distinct facts."""

    title = lesson["title"]
    sentences = [f"{o} because every {NOUNS[(i + salt) % 10]} relies on it during {ACTS[(i + salt) % 8]}."
                 for i, o in enumerate(lesson["objectives"])]
    for i in range(6):
        sentences.append(f"{OPENERS[(i + salt) % 8]} {VERBS[(i + 2 * salt) % 8]} the {THINGS[(i + salt) % 8]} "
                         f"of each {NOUNS[(i + 3 + salt) % 10]} when {title.lower()} meets "
                         f"{ACTS[(i + 5 + salt) % 8]} on {NOUNS[(i + 7 + salt) % 10]} projects.")
    return " ".join(sentences)


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    folder = tmp_path / "courses"
    shutil.copytree(os.path.join(ROOT, "data", "courses"), folder)
    monkeypatch.setattr(config, "COURSES_DIR", str(folder))
    monkeypatch.setattr(config, "COURSES_PATH", str(tmp_path / "courses.db"))
    monkeypatch.setattr(config, "LEARNERS_PATH", str(tmp_path / "learners.db"))
    monkeypatch.setattr(config, "HISTORY_PATH", str(tmp_path / "history.db"))
    monkeypatch.setattr(config, "CATALOG_PATH", str(tmp_path / "none.json"))
    monkeypatch.setattr(config, "LOCAL_STUDENT_ID", ME)
    store._catalog_cache.update(topics=None, content=None)
    courses._sync.pop("key", None)
    courses.ensure_synced()
    kg._cache.update(key=None, graph=None)
    answering.clear_cache()
    yield
    courses._sync.pop("key", None)
    store._catalog_cache.update(topics=None, content=None)


@pytest.fixture
def llm(monkeypatch):
    model = FactLLM()
    import api_v1
    monkeypatch.setattr(api_v1, "get_backend", lambda: model)
    monkeypatch.setattr(api_v1, "get_nli", lambda: None)
    return model


@pytest.fixture
def client():
    return app_module.app.test_client()


def course():
    return courses.get_course(COURSE)


def study(module_id, lesson, salt=0):
    text = lesson_text(lesson, salt)
    body = {"status": "success", "topic": lesson["question"], "preferences": {"level": "intermediate"},
            "understanding": {"subject": lesson["title"]}, "content": {"content": text},
            "levels": ["intermediate"], "selected_level": "intermediate",
            "variants": {"intermediate": {"status": "ready", "content": {"content": text}}}}
    iid = app_module.save_interaction(body)["interaction_id"]
    progress.start_lesson(ME, COURSE, module_id, lesson["id"], iid)
    progress.complete_lesson(ME, COURSE, module_id, lesson["id"])
    return iid


def study_module(module_id):
    module = next(m for m in course()["modules_detail"] if m["id"] == module_id)
    for lesson in module["lessons"]:
        study(module_id, lesson)
    return module


def wait(client, assessment_id, course_id=COURSE, timeout=15):
    deadline = time.time() + timeout
    while time.time() < deadline:
        body = client.get(f"/api/v1/courses/{course_id}/assessments/{assessment_id}").get_json()
        if body["assessment"]["status"] != "preparing":
            return body
        time.sleep(0.05)
    raise AssertionError("the assessment was not prepared in time")


def start(client, kind="module", module_id=None):
    response = client.post(f"/api/v1/courses/{COURSE}/assessments", json={"kind": kind, "module_id": module_id})
    return response


def answer_all(client, body, right=True):
    found, _ = learning.get_quiz(body["quiz"]["id"])
    answers = {q["id"]: q["answer_index"] if right else (q["answer_index"] + 1) % 4 for q in found["questions"]}
    return client.post(f"/api/v1/courses/{COURSE}/assessments/{body['assessment']['assessment_id']}/submit",
                       json={"answers": answers})


FIRST = None


def first_module():
    return course()["modules_detail"][0]


# ------------------------------------------------------------
# BLUEPRINT: ALIGNED WITH THE CURRICULUM
# ------------------------------------------------------------

def test_each_objective_is_matched_to_its_fact_first():
    lesson = first_module()["lessons"][0]
    unit = {"key": "m/l", "title": lesson["title"], "objectives": lesson["objectives"]}
    facts = ca.aligned_facts(unit, [lesson_text(lesson)])
    assert [o for _, o in facts[:len(lesson["objectives"])]] == lesson["objectives"]
    assert all(o.split()[1].lower() in f.lower() for f, o in facts[:len(lesson["objectives"])])


def test_a_module_blueprint_covers_every_lesson_before_any_repeats():
    units = [{"key": f"m/{i}", "module_id": "m", "title": f"L{i}"} for i in range(3)]
    facts = {u["key"]: [(f"fact {u['key']} {n}", None) for n in range(4)] for u in units}
    plan = ca.blueprint("module", units, facts, 8, lambda u: 0.65)
    assert [u["key"] for u, _, _ in plan[:3]] == ["m/0", "m/1", "m/2"] and len(plan) == 8


def test_a_final_blueprint_reaches_every_module_and_weak_lessons_get_more():
    units = [{"key": f"{m}/{i}", "module_id": m, "title": f"{m}{i}"} for m in "abcd" for i in range(2)]
    facts = {u["key"]: [(f"fact {u['key']} {n}", None) for n in range(5)] for u in units}
    weak = {"c/0": 0.2}
    plan = ca.blueprint("final", units, facts, 10, lambda u: weak.get(u["key"], 0.65))
    assert {u["module_id"] for u, _, _ in plan[:4]} == set("abcd")
    assert plan[4][0]["module_id"] == "c"          # the weakest module first in the next round


def test_facts_asked_before_are_used_last():
    units = [{"key": "m/0", "module_id": "m", "title": "L"}]
    facts = {"m/0": [("the parser keeps its state during testing", None), ("the engine owns its buffer", None)]}
    plan = ca.blueprint("module", units, facts, 2, lambda u: 0.65,
                        avoid=[{"source": "the parser keeps its state during testing"}])
    assert plan[0][1] == "the engine owns its buffer"


# ------------------------------------------------------------
# MODULE ASSESSMENT
# ------------------------------------------------------------

def test_the_module_assessment_opens_only_after_its_lessons(client, llm):
    progress.enroll(ME, COURSE)
    response = start(client, "module", first_module()["id"])
    assert response.status_code == 409 and "lessons first" in response.get_json()["error"]


def test_a_module_assessment_is_written_from_the_lessons_and_the_rules(client, llm):
    progress.enroll(ME, COURSE)
    module = study_module(first_module()["id"])
    response = start(client, "module", module["id"])
    assert response.status_code == 202
    body = wait(client, response.get_json()["assessment"]["assessment_id"])
    assert body["assessment"]["status"] == "ready" and body["rules"]["pass_percent"] == 70
    questions = body["quiz"]["questions"]
    assert len(questions) == course()["rules"]["module_assessment"]["questions"]
    assert {q["concept"] for q in questions} <= {l["title"] for l in module["lessons"]}
    assert {q["concept"] for q in questions} == {l["title"] for l in module["lessons"]}   # every lesson asked
    assert all("answer_index" not in q and "source" not in q for q in questions)
    assert body["quiz"]["objectives"]


def test_an_unfinished_assessment_is_reopened_not_rerolled(client, llm):
    progress.enroll(ME, COURSE)
    study_module(first_module()["id"])
    first = wait(client, start(client, "module", first_module()["id"]).get_json()["assessment"]["assessment_id"])
    again = start(client, "module", first_module()["id"]).get_json()
    assert again["assessment"]["assessment_id"] == first["assessment"]["assessment_id"]
    assert again["quiz"]["id"] == first["quiz"]["id"]


def test_passing_is_graded_on_the_server_and_completes_the_module(client, llm):
    progress.enroll(ME, COURSE)
    module = study_module(first_module()["id"])
    body = wait(client, start(client, "module", module["id"]).get_json()["assessment"]["assessment_id"])
    result = answer_all(client, body).get_json()["result"]
    assert result["passed"] and result["accuracy"] == 100 and not result["revise"]
    view = progress.course_view(ME, COURSE)
    assert view["modules"][0]["status"] == "completed" and view["modules"][0]["assessment"]["status"] == "passed"
    rows = store.stored_mastery(ME)
    tested = [ca.lesson_topic_id(COURSE, module["id"], l["id"]) for l in module["lessons"]]
    assert all(rows[t]["evidence"] >= 1 for t in tested)
    # submitting again counts nothing twice
    answer_all(client, body)
    assert len(progress.attempts(ME, COURSE, "module")) == 1


def test_failing_names_the_lessons_to_revise_and_the_next_attempt_asks_other_facts(client, llm):
    progress.enroll(ME, COURSE)
    module = study_module(first_module()["id"])
    first = wait(client, start(client, "module", module["id"]).get_json()["assessment"]["assessment_id"])
    result = answer_all(client, first, right=False).get_json()["result"]
    assert not result["passed"] and {r["title"] for r in result["revise"]} == {l["title"] for l in module["lessons"]}
    assert all(r["href"].startswith("#/lesson?c=") for r in result["revise"])
    second = wait(client, start(client, "module", module["id"]).get_json()["assessment"]["assessment_id"])
    assert second["assessment"]["assessment_id"] != first["assessment"]["assessment_id"]
    old = {q["source"] for q in learning.get_quiz(first["quiz"]["id"])[0]["questions"]}
    new = {q["source"] for q in learning.get_quiz(second["quiz"]["id"])[0]["questions"]}
    assert len(old & new) < len(new)


def test_no_model_no_assessment_and_a_plain_reason(client, llm):
    llm.available = False
    progress.enroll(ME, COURSE)
    study_module(first_module()["id"])
    body = wait(client, start(client, "module", first_module()["id"]).get_json()["assessment"]["assessment_id"])
    assert body["assessment"]["status"] == "failed" and "local AI model" in body["assessment"]["error"]
    assert body["quiz"] is None


def test_too_few_verified_questions_is_not_a_shorter_assessment(client, llm):
    llm.disagree = ("",)            # the blind re-answer never agrees
    progress.enroll(ME, COURSE)
    study_module(first_module()["id"])
    body = wait(client, start(client, "module", first_module()["id"]).get_json()["assessment"]["assessment_id"])
    assert body["assessment"]["status"] == "failed" and body["assessment"]["error"] == ca.FAILED_MESSAGE
    assert "validation" not in body["assessment"]["error"].lower()
    # failed: a new one can be prepared
    llm.disagree = ()
    again = wait(client, start(client, "module", first_module()["id"]).get_json()["assessment"]["assessment_id"])
    assert again["assessment"]["status"] == "ready"


def test_the_quiz_route_cannot_bypass_the_attempt_record(client, llm):
    progress.enroll(ME, COURSE)
    module = study_module(first_module()["id"])
    body = wait(client, start(client, "module", module["id"]).get_json()["assessment"]["assessment_id"])
    found, _ = learning.get_quiz(body["quiz"]["id"])
    answers = {q["id"]: q["answer_index"] for q in found["questions"]}
    client.post(f"/learning/quiz/{found['id']}/submit", json={"answers": answers})
    assert progress.course_view(ME, COURSE)["modules"][0]["assessment"]["status"] == "passed"


# ------------------------------------------------------------
# FINAL ASSESSMENT
# ------------------------------------------------------------

def complete_course_modules():
    for module in course()["modules_detail"]:
        study_module(module["id"])
        progress.record_attempt(ME, COURSE, "module", 6, 6, module_id=module["id"], ref=f"pass-{module['id']}")


def test_the_final_is_locked_until_every_module_is_complete(client, llm):
    progress.enroll(ME, COURSE)
    response = start(client, "final")
    assert response.status_code == 409 and "every module" in response.get_json()["error"]


def test_the_final_covers_every_module_and_follows_the_retry_rules(client, llm):
    progress.enroll(ME, COURSE)
    complete_course_modules()
    body = wait(client, start(client, "final").get_json()["assessment"]["assessment_id"], timeout=30)
    assert body["assessment"]["status"] == "ready"
    fa = course()["rules"]["final_assessment"]
    assert len(body["quiz"]["questions"]) == fa["questions"]
    found, _ = learning.get_quiz(body["quiz"]["id"])
    modules = {key.split("/")[0] for key in found["topic_of"].values()}
    assert modules == {m["id"] for m in course()["modules_detail"]}
    result = answer_all(client, body, right=False).get_json()["result"]
    assert not result["passed"]
    view = progress.course_view(ME, COURSE)
    assert view["final_assessment"]["status"] == "waiting" and view["final_assessment"]["attempts_left"] == fa["max_attempts"] - 1
    refused = start(client, "final")
    assert refused.status_code == 409 and "next attempt" in refused.get_json()["error"]


# ------------------------------------------------------------
# LESSON QUIZZES COUNT FOR THE LESSON
# ------------------------------------------------------------

def test_a_lesson_quiz_is_evidence_on_its_lesson(client, monkeypatch):
    progress.enroll(ME, COURSE)
    lesson = first_module()["lessons"][0]
    iid = study(first_module()["id"], lesson)
    model = FactLLM()
    monkeypatch.setattr(app_module, "get_backend", lambda: model)
    monkeypatch.setattr(app_module, "get_nli", lambda: None)
    made = client.post("/learning/quiz", json={"interaction_id": iid, "level": "intermediate"}).get_json()
    found, _ = learning.get_quiz(made["quiz"]["id"])
    answers = {q["id"]: q["answer_index"] for q in found["questions"]}
    client.post(f"/learning/quiz/{found['id']}/submit", json={"answers": answers})
    row = store.stored_mastery(ME)[ca.lesson_topic_id(COURSE, first_module()["id"], lesson["id"])]
    assert row["evidence"] == 1 and row["mastery"] > 0.65


# ------------------------------------------------------------
# KNOWLEDGE GRAPH
# ------------------------------------------------------------

def test_the_graph_is_built_from_every_curriculum():
    graph = kg.build()
    types = {}
    for node in graph["nodes"].values():
        types[node["type"]] = types.get(node["type"], 0) + 1
    assert types["course"] == 9 and types["lesson"] == sum(c["lessons"] for c in courses.list_courses())
    kinds = {e["kind"] for e in graph["edges"]}
    assert {"contains", "prerequisite", "covers", "assesses", "applies", "related"} <= kinds
    for edge in graph["edges"]:
        if edge["kind"] == "related":
            assert graph["nodes"][edge["from"]]["course_id"] != graph["nodes"][edge["to"]]["course_id"]
    assert {n["difficulty"] for n in graph["nodes"].values() if n["type"] == "lesson"} == set(kg.LEVELS)


def test_recursion_lessons_of_different_courses_are_related():
    graph = kg.build()
    recursion = [n for n in graph["nodes"].values() if n["type"] == "lesson" and "recursion" in n["concepts"]]
    assert len({n["course_id"] for n in recursion}) >= 2
    ids = {n["id"] for n in recursion}
    assert any(e["kind"] == "related" and e["from"] in ids and e["to"] in ids for e in graph["edges"])


def test_a_course_graph_carries_the_learners_state(client):
    progress.enroll(ME, COURSE)
    body = client.get(f"/api/v1/graph?course={COURSE}").get_json()
    first = next(n for n in body["nodes"] if n["id"] == lesson_id(0, 0))
    assert first["status"] == "available" and first["mastery"] is None
    assert {n["status"] for n in body["nodes"] if n["type"] == "lesson" and n["course_id"] == COURSE} == {"available", "locked"}
    assert client.get("/api/v1/graph?course=nope").status_code == 404


# ------------------------------------------------------------
# RECOMMENDATIONS
# ------------------------------------------------------------

def lesson_id(module_index, lesson_index):
    module = course()["modules_detail"][module_index]
    return kg.lesson_node_id(COURSE, module["id"], module["lessons"][lesson_index]["id"])


def score_lesson(node_id, correct, total, ref):
    store.upsert_student(ME)
    store.ensure_topic(node_id, node_id, "x")
    store.add_assessment(ME, node_id, correct, total, kind="course_module", ref=ref)
    import mastery
    mastery.refresh(ME)


def test_a_new_learner_is_offered_courses_that_need_nothing_first():
    items = kg.recommend(ME)
    assert items and all(i["kind"] == "start_course" for i in items)
    graph = kg.build()
    for item in items:
        assert not kg.neighbours(graph, item["key"].split(":", 1)[1], "prerequisite", "in")
        assert item["reason"]


def test_a_weak_lesson_comes_before_what_builds_on_it():
    progress.enroll(ME, COURSE)
    module = first_module()
    study(module["id"], module["lessons"][0])
    score_lesson(lesson_id(0, 0), 0, 3, "weak")
    items = kg.recommend(ME)
    assert items[0]["kind"] == "revise" and items[0]["title"] == module["lessons"][0]["title"]
    assert "revise it first" in items[0]["reason"] and "%" in items[0]["reason"]


def test_a_ready_module_assessment_is_recommended_with_its_rules():
    progress.enroll(ME, COURSE)
    study_module(first_module()["id"])
    item = next(i for i in kg.recommend(ME) if i["kind"] == "assessment")
    assert "pass mark 70%" in item["reason"] and item["href"].startswith("#/assessment?c=")


def test_a_mastered_lesson_leads_to_a_related_lesson_elsewhere_and_is_never_recommended_itself():
    graph = kg.build()
    edge = next(e for e in graph["edges"] if e["kind"] == "related" and e["from"].startswith(f"lesson:{COURSE}/")
                and graph["nodes"][e["to"]]["difficulty"] != "advanced")
    progress.enroll(ME, COURSE)
    score_lesson(edge["from"], 3, 3, "a")
    score_lesson(edge["from"], 3, 3, "b")
    items = kg.recommend(ME, limit=20)
    explore = [i for i in items if i["kind"] == "explore"]
    assert any(i["key"] == f"explore:{edge['to']}" for i in explore)
    assert "You mastered" in next(i for i in explore if i["key"] == f"explore:{edge['to']}")["reason"]
    # mastered: never offered to revise or explore
    assert not any(i["key"] in (f"revise:{edge['from']}", f"explore:{edge['from']}") for i in items)


def test_a_recommendation_shown_often_without_action_moves_down():
    progress.enroll(ME, COURSE)
    module = first_module()
    study(module["id"], module["lessons"][0])
    score_lesson(lesson_id(0, 0), 0, 3, "weak")
    first = kg.recommend(ME)[0]
    for _ in range(8):
        kg.recommend(ME, log=True)
    again = next(i for i in kg.recommend(ME, limit=20) if i["key"] == first["key"])
    assert again["score"] < first["score"] and again["shown_before"] >= 8


def test_recommendations_api(client):
    body = client.get("/api/v1/me/recommendations?limit=3&log=1").get_json()
    assert len(body["recommendations"]) <= 3 and all(r["reason"] and r["href"] for r in body["recommendations"])


# ------------------------------------------------------------
# ACCOUNTS
# ------------------------------------------------------------

def test_a_merge_moves_assessments_and_recommendation_history(client, llm):
    progress.enroll(ME, COURSE)
    study_module(first_module()["id"])
    body = wait(client, start(client, "module", first_module()["id"]).get_json()["assessment"]["assessment_id"])
    kg.recommend(ME, log=True)
    accounts.merge(ME, "user-9")
    with store.connect() as db:
        assert db.execute("SELECT learner_id FROM course_assessments WHERE assessment_id = ?",
                          (body["assessment"]["assessment_id"],)).fetchone()[0] == "user-9"
        assert db.execute("SELECT COUNT(*) FROM recommendations_shown WHERE learner_id = ?", (ME,)).fetchone()[0] == 0
