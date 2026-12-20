"""PS2 + PS4: the v1 API, the validation report, the recommender and the loop.

answer -> verify -> quiz -> assessment -> mastery -> new recommendation
"""

import threading
import time

import pytest

import answering
import app as app_module
import cancellation
import config
import content_index
import history
import ingest
import learner_events
import learner_store as store
import mastery
import recommender
import trust
from cancellation import CancelToken

CATALOG = {
    "topics": [
        {"topic_id": "vars", "name": "Variables", "subject": "Java", "prerequisites": [], "aliases": ["variables"]},
        {"topic_id": "loops", "name": "Loops", "subject": "Java", "prerequisites": ["vars"], "aliases": ["for loop"]},
        {"topic_id": "methods", "name": "Methods", "subject": "Java", "prerequisites": ["loops"],
         "aliases": ["functions"]},
        {"topic_id": "recursion", "name": "Recursion", "subject": "Java", "prerequisites": ["methods"],
         "aliases": ["recursion", "recursive", "base case"]},
        {"topic_id": "photo", "name": "Photosynthesis", "subject": "Biology", "prerequisites": [],
         "aliases": ["photosynthesis", "chloroplast"]},
    ],
    "content": [],
}
for _tid in ("vars", "loops", "methods", "recursion", "photo"):
    for _i, (_fmt, _d, _m) in enumerate([("video", 0.25, 8), ("exercise", 0.55, 20), ("article", 0.8, 15)], 1):
        CATALOG["content"].append({"content_id": f"{_tid}-{_i}", "title": f"{_tid} {_fmt}", "topic_id": _tid,
                                   "difficulty": _d, "level": "x", "format": _fmt, "duration_min": _m,
                                   "prerequisites": []})


@pytest.fixture(autouse=True)
def fresh_store(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LEARNERS_PATH", str(tmp_path / "learners.db"))
    monkeypatch.setattr(config, "HISTORY_PATH", str(tmp_path / "history.db"))
    monkeypatch.setattr(config, "CATALOG_PATH", str(tmp_path / "none.json"))
    store._catalog_cache.update(topics=None, content=None)
    content_index._index.update(key=None)
    store.load_catalog(CATALOG)
    answering.clear_cache()
    yield
    store._catalog_cache.update(topics=None, content=None)
    content_index._index.update(key=None)


@pytest.fixture
def client():
    return app_module.app.test_client()


def quiz(student, topic, *scores, level=None):
    if level:
        store.upsert_student(student, level=level)
    for score in scores:
        store.add_assessment(student, topic, score, 10)
    mastery.refresh(student)


# ------------------------------------------------------------
# PS2: THE VALIDATION REPORT
# ------------------------------------------------------------

def claim(cid, text, status, support=None, contra=None, **extra):
    return {"id": cid, "text": text, "source_sentence": text, "status": status,
            "support_score": support, "contradiction_score": contra, "reason": f"{status} reason",
            "evidence": {"text": "evidence passage", "title": "Notes", "nli": {"entailment": support or 0,
                                                                                 "contradiction": contra or 0}},
            **extra}


VERIFIED = {"available": True}


def report_for(claims, conflicts=(), text=""):
    from reliability import calculate_reliability
    rel = calculate_reliability(claims, verification=VERIFIED, conflicts=list(conflicts))
    return trust.report(claims, rel, list(conflicts), VERIFIED, text)


def test_supported_claims_are_trustworthy_and_accepted():
    r = report_for([claim("c1", "A is B.", "SUPPORTED", 0.97), claim("c2", "C is D.", "SUPPORTED", 0.95)])
    assert r["verdict"] == "trustworthy" and r["decision"] == "accept"
    assert r["hallucination_probability"] == 0 and r["flagged_spans"] == []
    assert 0.9 <= r["reliability_score"] <= 1 and r["factual_consistency"] == 1


def test_a_contradicted_claim_is_misleading_and_rejected_with_its_span():
    text = "A is B. C is D. E is F."
    r = report_for([claim("c1", "A is B.", "SUPPORTED", 0.97), claim("c2", "C is D.", "SUPPORTED", 0.9),
                    claim("c3", "E is F.", "CONTRADICTED", 0.01, 0.95)], text=text)
    assert r["verdict"] == "misleading" and r["decision"] == "reject"
    assert r["hallucination_probability"] == 0.95
    span = r["flagged_spans"][0]
    assert span["type"] == "contradicted" and span["severity"] == "high"
    assert text[span["start"]:span["end"]] == "E is F." and span["evidence"][0]["text"]


def test_mostly_contradicted_is_fabricated():
    r = report_for([claim("c1", "A.", "CONTRADICTED", 0.0, 0.9), claim("c2", "B.", "CONTRADICTED", 0.0, 0.8),
                    claim("c3", "C.", "SUPPORTED", 0.9)])
    assert r["verdict"] == "fabricated"
    assert r["hallucination_probability"] == pytest.approx(1 - 0.1 * 0.2, abs=1e-3)


def test_unverified_is_not_false():
    r = report_for([claim("c1", "Our lab has 42 computers.", "NOT_VERIFIED"),
                    claim("c2", "It opened in 2015.", "NOT_VERIFIED")])
    assert r["classification"] == "unverifiable" and r["decision"] == "review"
    assert r["hallucination_probability"] == 0
    assert {s["type"] for s in r["flagged_spans"]} == {"unverified"}
    assert all(s["severity"] == "low" for s in r["flagged_spans"])


def test_partly_confirmed_is_partially_reliable():
    r = report_for([claim("c1", "A.", "SUPPORTED", 0.95), claim("c2", "B.", "SUPPORTED", 0.95),
                    claim("c3", "C.", "NOT_VERIFIED")])
    assert r["verdict"] == "partially_reliable" and r["decision"] == "review"


def test_a_self_contradiction_flags_both_sentences():
    claims = [claim("c1", "X extends one class.", "SUPPORTED", 0.9),
              claim("c2", "X extends many classes.", "LIKELY_SUPPORTED", 0.6)]
    r = report_for(claims, [{"a": "c1", "b": "c2", "contradiction": 0.97}])
    assert r["verdict"] == "misleading"
    assert [s["type"] for s in r["flagged_spans"]] == ["self_contradiction"] * 2
    assert r["hallucination_probability"] == 0.97


def test_no_verifier_means_unverifiable_never_a_guess():
    r = trust.report([claim("c1", "A.", "NOT_VERIFIED")], {"reliability_score": None}, [],
                     {"available": False, "error": "Verification is turned off."}, "A.")
    assert r["classification"] == "unverifiable" and r["hallucination_probability"] is None
    assert r["reliability_score"] is None


class ContextNLI:
    """Entails what the premise says word for word; contradicts a planted false fact."""
    model_name, device, loaded = "fake-nli", "cpu", True

    def is_installed(self):
        return True

    def predict(self, pairs):
        rows = []
        for premise, hypothesis in pairs:
            h = hypothesis.rstrip(".").lower()
            pair = (h + " " + premise.lower())
            if "mitochondria" in pair and "chloroplast" in pair:
                rows.append({"entailment": 0.01, "neutral": 0.02, "contradiction": 0.97})
            elif h in premise.lower():
                rows.append({"entailment": 0.98, "neutral": 0.01, "contradiction": 0.01})
            else:
                rows.append({"entailment": 0.05, "neutral": 0.9, "contradiction": 0.05})
        return rows


CONTEXT = ["Photosynthesis takes place in the chloroplasts of plant cells. Oxygen is released as a by-product."]


def test_verify_text_checks_against_the_given_context():
    r = trust.verify_text("Photosynthesis takes place in the mitochondria of plant cells. "
                          "Oxygen is released as a by-product.", CONTEXT, use_knowledge_base=False,
                          nli=ContextNLI())
    assert r["verdict"] in ("misleading", "fabricated")
    flagged = [s for s in r["flagged_spans"] if s["type"] == "contradicted"]
    assert flagged and "mitochondria" in flagged[0]["text"]
    assert flagged[0]["evidence"][0]["source"] == "Provided source context"
    assert r["sources_used"] == {"source_context": 1, "knowledge_base": False}
    assert r["timing_ms"]["total"] >= 0


def test_api_verify_contract(client, monkeypatch):
    monkeypatch.setattr("api_v1.get_nli", lambda: ContextNLI())
    response = client.post("/api/v1/verify", json={
        "response_text": "Photosynthesis takes place in the chloroplasts of plant cells.",
        "source_context": CONTEXT, "use_knowledge_base": False})
    assert response.status_code == 200
    data = response.get_json()
    for key in ("reliability_score", "hallucination_probability", "verdict", "flagged_spans",
                "confidence_score", "factual_consistency", "decision", "claims"):
        assert key in data
    assert data["verdict"] == "trustworthy" and 0 <= data["reliability_score"] <= 1
    assert all({"text", "reason"} <= set(s) for s in data["flagged_spans"])


@pytest.mark.parametrize("payload, status", [
    ({}, 400), ({"response_text": ""}, 400), ({"response_text": "x", "source_context": [1]}, 400),
    ({"response_text": "x" * 20001}, 400),
])
def test_api_verify_rejects_bad_requests(client, payload, status):
    assert client.post("/api/v1/verify", json=payload).status_code == status


def test_api_verify_without_a_verifier_is_503(client, monkeypatch):
    monkeypatch.setattr("api_v1.get_nli", lambda: None)
    assert client.post("/api/v1/verify", json={"response_text": "A is B."}).status_code == 503


def test_api_health(client):
    data = client.get("/api/v1/health").get_json()
    assert data["status"] in ("ok", "degraded")
    assert {"verifier", "generator", "knowledge_base", "learner_store"} <= set(data["components"])
    assert data["components"]["learner_store"]["content"] == 15


# ------------------------------------------------------------
# PS4: MASTERY
# ------------------------------------------------------------

def test_mastery_is_a_recency_weighted_mean_shrunk_to_the_prior():
    assert mastery.topic_mastery([], 0.3) == (0.3, 0)
    value, n = mastery.topic_mastery([0.4, 0.8], 0.3)
    expected = (0.5 * 0.3 + 0.7 * 0.4 + 1.0 * 0.8) / (0.5 + 0.7 + 1.0)
    assert n == 2 and value == pytest.approx(expected, abs=1e-3)
    assert mastery.state_of(0.41, 2) == "gap" and mastery.state_of(0.85, 1) == "mastered"
    assert mastery.state_of(0.3, 0) == "not_assessed"


def test_a_weak_topic_is_detected_as_a_gap():
    quiz("s1", "vars", 9, 10)
    quiz("s1", "recursion", 4, 4)
    data = recommender.student_mastery("s1")
    states = {t["topic_id"]: t for t in data["topics"]}
    assert states["recursion"]["state"] == "gap" and states["recursion"]["mastery"] < 0.6
    assert states["vars"]["state"] == "mastered"
    assert data["gaps"] == ["Recursion"] and data["mastered"] == ["Variables"]


# ------------------------------------------------------------
# PS4: RECOMMENDATIONS
# ------------------------------------------------------------

def test_a_new_learner_gets_ready_starting_points_with_reasons():
    r = recommender.recommend("nobody", 5)
    assert r["cold_start"] is True and len(r["recommendations"]) == 5
    for item in r["recommendations"]:
        assert item["reason"].startswith("Recommended because") and "not been assessed" in item["reason"]
        assert item["topic_id"] in ("vars", "photo", "loops")


def test_a_weak_topic_is_reinforced_with_the_learners_numbers():
    quiz("weak", "vars", 9, 10, level="beginner")
    quiz("weak", "loops", 9)
    quiz("weak", "methods", 8)
    quiz("weak", "recursion", 4)
    r = recommender.recommend("weak", 5, {"current_topic": "recursion"})
    top = r["recommendations"][0]
    assert top["topic_id"] == "recursion" and top["action"] == "reinforce"
    assert "mastery is" in top["reason"] and "last assessment score was 40%" in top["reason"]
    assert [p["step"] for p in r["learning_path"]][-1] == "next"


def test_weak_prerequisites_come_before_the_requested_topic():
    quiz("pre", "vars", 9)
    quiz("pre", "loops", 3)
    r = recommender.recommend("pre", 3, {"current_topic": "recursion"})
    assert r["recommendations"][0]["topic_id"] == "loops"
    assert r["recommendations"][0]["action"] == "prerequisite"
    assert "prerequisite of Recursion" in r["recommendations"][0]["reason"]
    assert not any(i["topic_id"] == "recursion" for i in r["recommendations"])


def test_mastered_topics_skip_easy_material_and_advance():
    for topic in ("vars", "loops", "methods", "recursion"):
        quiz("adv", topic, 10, 10, level="advanced")
    r = recommender.recommend("adv", 10, {"current_topic": "recursion"})
    ids = [i["content_id"] for i in r["recommendations"]]
    assert "recursion-1" not in ids and "vars-1" not in ids
    assert any(i["action"] == "advance" for i in r["recommendations"])


def test_preferences_change_the_ranking():
    store.upsert_student("vid", level="beginner", preferred_format="video", minutes_per_day=10)
    store.upsert_student("ex", level="beginner", preferred_format="exercise", minutes_per_day=60)
    v = recommender.recommend("vid", 3, {"current_topic": "variables"})["recommendations"][0]
    e = recommender.recommend("ex", 3, {"current_topic": "variables"})["recommendations"][0]
    assert v["format"] == "video" and "your preferred format" in v["reason"]
    assert e["format"] == "exercise"


def test_completed_content_is_not_recommended_again_and_topics_stay_diverse():
    store.upsert_student("done")
    store.add_engagement("done", "complete", content_id="photo-1")
    r = recommender.recommend("done", 10)
    ids = [i["content_id"] for i in r["recommendations"]]
    assert "photo-1" not in ids
    per_topic = {}
    for item in r["recommendations"]:
        per_topic[item["topic_id"]] = per_topic.get(item["topic_id"], 0) + 1
    assert max(per_topic.values()) <= recommender.MAX_PER_TOPIC


def test_api_recommend_contract_and_mastery(client):
    quiz("api", "vars", 9)
    response = client.post("/api/v1/recommend", json={"student_id": "api", "top_k": 3,
                                                      "context": {"current_topic": "loops"}})
    data = response.get_json()
    assert response.status_code == 200 and data["student_id"] == "api" and data["generated_at"]
    assert len(data["recommendations"]) == 3
    for item in data["recommendations"]:
        assert {"content_id", "title", "score", "reason"} <= set(item)
        assert item["reason"]
    m = client.get("/api/v1/students/api/mastery").get_json()
    assert any(t["topic_id"] == "vars" and t["evidence"] == 1 for t in m["topics"])
    for bad in ({}, {"student_id": "x", "top_k": 0}, {"student_id": "x", "top_k": "a"},
                {"student_id": "x", "context": []}):
        assert client.post("/api/v1/recommend", json=bad).status_code == 400


def test_api_assessment_updates_mastery_and_recommendations(client):
    quiz("live", "vars", 9, 9)
    quiz("live", "loops", 9)
    quiz("live", "methods", 8)
    before = client.post("/api/v1/recommend", json={"student_id": "live", "top_k": 3,
                                                    "context": {"current_topic": "recursion"}}).get_json()
    low = client.post("/api/v1/students/live/assessments", json={"topic_id": "recursion", "score": 3,
                                                                  "max_score": 10})
    assert low.status_code == 201 and low.get_json()["state"] == "gap"
    after = client.post("/api/v1/recommend", json={"student_id": "live", "top_k": 3,
                                                   "context": {"current_topic": "recursion"}}).get_json()
    assert after["recommendations"][0]["action"] == "reinforce"
    assert "30%" in after["recommendations"][0]["reason"]
    assert before["recommendations"][0]["reason"] != after["recommendations"][0]["reason"]
    for _ in range(3):
        client.post("/api/v1/students/live/assessments", json={"topic_id": "recursion", "score": 10,
                                                             "max_score": 10})
    mastered = client.get("/api/v1/students/live/mastery").get_json()
    assert "Recursion" in mastered["mastered"]
    assert client.post("/api/v1/students/live/assessments", json={"topic_id": "nope", "score": 1,
                                                                   "max_score": 2}).status_code == 404


def test_recommendation_latency_is_well_under_a_second():
    quiz("fast", "vars", 9)
    times = []
    for _ in range(20):
        started = time.perf_counter()
        recommender.recommend("fast", 5, log=False)
        times.append(time.perf_counter() - started)
    assert sorted(times)[18] < 1.0


# ------------------------------------------------------------
# INGESTION
# ------------------------------------------------------------

def test_ingestion_preprocesses_and_reports_dropped_rows(tmp_path):
    (tmp_path / "s.csv").write_text("Learner_ID,cohort,level\nA1,2026,beginner\n,x,y\n", encoding="utf-8")
    (tmp_path / "a.csv").write_text(
        "student_id,content_id,obtained,max_marks,timestamp\n"
        "A1,recursion-2,12,10,2026-09-01 10:00\n"
        "A1,recursion-2,12,10,2026-09-01 10:00\n"
        "A1,nope-1,5,10,2026-09-01\n"
        "A1,vars-1,5,0,2026-09-01\n"
        "A1,vars-1,5,10,not a date\n", encoding="utf-8")
    (tmp_path / "e.csv").write_text("student_id,content_id,event_type,time_spent,timestamp\n"
                                    "A1,vars-1,complete,300,1756720000\nA1,vars-1,teleport,1,2026-09-01\n",
                                    encoding="utf-8")
    report = ingest.ingest(students=str(tmp_path / "s.csv"), assessments=str(tmp_path / "a.csv"),
                           engagement=str(tmp_path / "e.csv"), source="test")
    assert report["loaded"] == {"students": 1, "assessments": 1, "engagement": 1}
    assert report["dropped"] == {
        "student: missing student_id": 1, "assessment: duplicate row": 1, "assessment: unknown topic": 1,
        "assessment: missing or invalid score / max_score": 1,
        "assessment: missing or unreadable timestamp": 1,
        "engagement: missing student_id or unknown event_type": 1}
    rows = store.assessments("A1")
    assert rows[0]["topic_id"] == "recursion" and rows[0]["score"] == 10
    assert store.get_student("A1")["source"] == "test"


# ------------------------------------------------------------
# THE LOOP IN THE APP: question -> quiz -> mastery -> recommendation
# ------------------------------------------------------------

def test_app_question_and_quiz_feed_the_learner_store():
    body = {"interaction_id": "i1", "topic": "Explain recursion in Java",
            "preferences": {"level": "intermediate", "style": "visual", "interests": ["Sports"]},
            "understanding": {"subject": "Recursion", "domain": "Computer Science"}}
    assert learner_events.record_question(body) == "recursion"
    assert learner_events.record_question(body) == "recursion"
    student = store.get_student(config.LOCAL_STUDENT_ID)
    assert student["level"] == "intermediate" and student["learning_style"] == "visual"
    assert len([e for e in store.engagement(config.LOCAL_STUDENT_ID) if e["event_type"] == "question"]) == 1

    quiz_row = {"id": "q1", "topic": "Recursion", "question_text": "Explain recursion in Java"}
    update = learner_events.record_quiz(quiz_row, {"correct": 2, "total": 5, "submitted_at": store.now()})
    assert update["topic_id"] == "recursion" and update["catalog_topic"] and update["state"] == "gap"
    learner_events.record_quiz(quiz_row, {"correct": 2, "total": 5})
    assert len(store.assessments(config.LOCAL_STUDENT_ID)) == 1
    rec = recommender.recommend(config.LOCAL_STUDENT_ID, 3)["recommendations"]
    assert rec[0]["topic_id"] == "recursion" and "40%" in rec[0]["reason"]


def test_an_unknown_topic_gets_its_own_app_topic():
    update = learner_events.record_quiz({"id": "q2", "topic": "Medieval castle architecture"},
                                        {"correct": 4, "total": 5})
    assert update["topic_id"].startswith("app-") and update["catalog_topic"] is False
    assert update["topic_id"] in store.topics()


# ------------------------------------------------------------
# BACKGROUND LEVELS NEVER BLOCK A NEW QUESTION
# ------------------------------------------------------------

def test_a_new_question_stops_the_background_levels_of_the_previous_one(monkeypatch):
    history.clear()
    real = app_module.answer_question
    entered = threading.Event()

    def slow_background(question, preferences, progress=None, **kwargs):
        if kwargs.get("shared") is not None and question.startswith("First"):
            entered.set()
            for _ in range(200):
                cancellation.check()
                time.sleep(0.1)
        return real(question, preferences, progress=progress, **kwargs)

    monkeypatch.setattr(app_module, "answer_question", slow_background)
    outcome = {}

    def first():
        cancellation.bind(CancelToken())
        try:
            outcome["first"] = app_module.process_generation(
                "First: explain recursion", {"level": "beginner", "style": "simple", "interests": []})
        finally:
            cancellation.bind(None)

    thread = threading.Thread(target=first)
    thread.start()
    assert entered.wait(30)
    started = time.monotonic()
    second = app_module.process_generation("What is photosynthesis?",
                                           {"level": "beginner", "style": "simple", "interests": []})
    waited = time.monotonic() - started
    thread.join(10)
    assert waited < 10
    assert second["variants"]["beginner"]["status"] == "ready"
    assert outcome["first"]["variants"]["beginner"]["status"] == "ready"
    assert outcome["first"]["variants"]["intermediate"]["status"] == "cancelled"


def test_unassessed_prerequisites_are_not_assumed_weak_once_the_topic_was_assessed():
    quiz("only", "recursion", 4)
    r = recommender.recommend("only", 3, {"current_topic": "recursion"})
    assert r["recommendations"][0]["topic_id"] == "recursion"
    assert r["recommendations"][0]["action"] == "reinforce"
    steps = {p["topic_id"]: p["step"] for p in r["learning_path"]}
    assert steps["vars"] == "unassessed" and steps["recursion"] == "next"
    # with nothing assessed, the foundations still come first
    fresh = recommender.recommend("blank", 3, {"current_topic": "recursion"})
    assert fresh["recommendations"][0]["action"] == "prerequisite"


def test_a_named_goal_keeps_unrelated_topics_out_of_the_top():
    quiz("goal", "recursion", 2)
    r = recommender.recommend("goal", 5, {"current_topic": "recursion"})
    related = [i for i in r["recommendations"] if i["features"]["relevance"] > 0]
    assert r["recommendations"][:len(related)] == related and related
    assert r["recommendations"][0]["topic_id"] == "recursion"
