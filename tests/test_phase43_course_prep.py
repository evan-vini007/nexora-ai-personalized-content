"""Courses prepared before publication (backend/course_prep.py): every lesson
written by the answer pipeline, checked for publication, given slides when a
picture helps and a quiz, BEFORE students can open the course; opening a
prepared lesson reads it (no model call). Slides (backend/slides.py) are cut
from the verified lesson and must be gone through before completion.
"""

import json
import os
import random
import shutil

import pytest

import app as app_module
import answering
import cancellation
import config
import course_prep
import courses
import identity
import priority
import progress
import quiz
import quiz_prep
import slides
import visuals
from test_phase18_learning import FactLLM

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COURSE = "java-programming"
LEARNER = config.LOCAL_STUDENT_ID

pytestmark = pytest.mark.prepared_courses

LESSON = """Inheritance lets one class reuse the fields and methods of another class.

## How inheritance works
1. A subclass is declared with the extends keyword after its name.
2. The subclass receives every public and protected member of its superclass.
3. The subclass can override a method to change what it does.

## Code example
```java
class Animal { void speak() { System.out.println("..."); } }
class Dog extends Animal { void speak() { System.out.println("Woof"); } }
```
The Dog class overrides the speak method of the Animal class.

## Single and multiple inheritance
| Kind | Allowed in Java |
| --- | --- |
| Single inheritance of classes | Yes |
| Multiple inheritance of classes | No |

## Real-world uses
- Frameworks define base classes that applications extend with their own behaviour.
- Shared validation logic lives in a superclass used by many entity classes.

## Key takeaways
- A Java class extends exactly one superclass at most.
- Constructors are not inherited, but a subclass calls one with super.
- The Object class is the root of every class hierarchy in Java.
"""

HIERARCHY = {"available": True, "kind": "hierarchy", "title": "Inheritance", "method": "model",
             "reason": "a class and its subclasses", "visual": {"parent": {"name": "Animal", "members": ["speak"]},
                                                                "children": [{"name": "Dog", "members": ["speak"]}]},
             "grounding": {"checked": 3, "supported": 3, "removed": []}, "notes": [], "error": None}
KEY_IDEAS = {"available": True, "kind": "key_ideas", "title": "Ideas", "method": "rules", "reason": "",
             "visual": {"center": "x", "ideas": []}, "grounding": {}, "notes": [], "error": None}


def variant(text=LESSON, backend="ollama", verdict="partially_reliable", counts=None):
    return {"status": "ready", "content": {"content": text},
            "generator": {"backend": backend, "model": "qwen2.5:3b"},
            "verification": {"available": True, "counts": counts or {"SUPPORTED": 6, "UNCERTAIN": 2}},
            "reliability": {"validation": {"verdict": verdict}}, "reliability_score": 0.81,
            "correction": {"applied": True, "edits": [{"before": "x", "after": "y"}]}}


class FakeGenerator:
    """app._process_generation stand-in: all three levels, as the pipeline returns them."""

    def __init__(self, verdict="partially_reliable", backend="ollama", fail=None):
        self.calls = []
        self.verdict, self.backend, self.fail = verdict, backend, fail

    def __call__(self, question, preferences):
        self.calls.append(question)
        if self.fail:
            raise self.fail
        variants = {lv: variant(backend=self.backend, verdict=self.verdict)
                    for lv in ("beginner", "intermediate", "advanced")}
        return {"content": variants[preferences["level"]]["content"], "understanding": {"subject": "Inheritance"},
                "levels": list(variants), "variants": variants, "variants_complete": True,
                "selected_level": preferences["level"]}


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    folder = tmp_path / "courses"
    shutil.copytree(os.path.join(ROOT, "data", "courses"), folder)
    monkeypatch.setattr(config, "COURSES_DIR", str(folder))
    monkeypatch.setattr(config, "COURSES_PATH", str(tmp_path / "courses.db"))
    monkeypatch.setattr(config, "LEARNERS_PATH", str(tmp_path / "learners.db"))
    monkeypatch.setattr(config, "HISTORY_PATH", str(tmp_path / "history.db"))
    monkeypatch.setattr(course_prep, "IDLE_S", 0)
    monkeypatch.setattr(course_prep, "_pending", set())
    courses._sync.pop("key", None)
    courses.ensure_synced()
    answering.clear_cache()
    yield folder
    courses._sync.pop("key", None)


@pytest.fixture()
def model(monkeypatch):
    """The generator, the quiz writer and the visual: fakes, counted."""
    generator = FakeGenerator()
    writer = FactLLM()
    monkeypatch.setitem(course_prep._providers, "generate", generator)
    monkeypatch.setitem(course_prep._providers, "llm", lambda: writer)
    monkeypatch.setitem(course_prep._providers, "nli", lambda: None)
    monkeypatch.setattr(visuals, "build_visual", lambda *a, **k: dict(HIERARCHY))
    monkeypatch.setattr(app_module, "get_backend", lambda: writer)
    monkeypatch.setattr(app_module, "get_nli", lambda: None)
    return {"generator": generator, "writer": writer}


def client():
    return app_module.app.test_client()


def first_lessons(n=1, course=COURSE):
    found = course_prep.lessons_of(courses.get_course(course))
    return [(m, lesson["id"]) for m, lesson, _ in found[:n]]


def prepare_java():
    course_prep.request(COURSE)
    course_prep.run_inline_retries()


# ------------------------------------------------------------
# NOT OPEN BEFORE IT IS PREPARED
# ------------------------------------------------------------

def test_an_unprepared_course_is_listed_as_preparing_and_cannot_be_opened(model):
    listed = client().get("/api/v1/courses").get_json()["courses"]
    java = next(c for c in listed if c["id"] == COURSE)
    assert java["preparation"] == {"state": "NOT_STARTED", "published": False, "lessons_ready": 0, "event_ready": False, "status": "PREPARING",
                                   "lessons_total": 29}
    reply = client().post(f"/api/v1/courses/{COURSE}/enroll")
    assert reply.status_code == 409 and reply.get_json()["reason"] == "preparing"
    assert model["generator"].calls == []


def test_a_partly_prepared_course_stays_unpublished(model, monkeypatch):
    real = course_prep.prepare
    done = []

    def only_three(*key):
        if len(done) < 3:
            done.append(key)
            return real(*key)
        return None
    monkeypatch.setattr(course_prep, "prepare", only_three)
    course_prep.request(COURSE)
    state = course_prep.course_state(COURSE)
    assert state["lessons_ready"] == 3 and not state["published"] and state["state"] == "PREPARING"
    assert client().post(f"/api/v1/courses/{COURSE}/enroll").status_code == 409


# ------------------------------------------------------------
# PREPARED, THEN OPENED WITHOUT THE MODEL
# ------------------------------------------------------------

def test_a_prepared_course_is_published_with_every_lesson_ready(model):
    prepare_java()
    state = course_prep.course_state(COURSE)
    assert state["published"] and state["lessons_ready"] == state["lessons_total"] == 29
    assert len(model["generator"].calls) == 29                       # one generation per lesson
    row = course_prep.prepared_lesson(COURSE, *first_lessons()[0])
    assert row["checks"]["beginner"]["corrected"] == 1 and row["checks"]["beginner"]["supported"] == 6
    assert row["quiz"]["questions"] and row["slides"]["count"] >= slides.MIN_SLIDES


def test_opening_a_prepared_lesson_makes_no_model_call(model, monkeypatch):
    prepare_java()
    # a quiz for another level than the course's is prepared in the background:
    # queued here, not run, so every model call would be the lesson's own
    import queue as queue_module
    monkeypatch.setattr(quiz_prep, "INLINE", False)
    monkeypatch.setattr(quiz_prep, "_queue", queue_module.Queue())
    monkeypatch.setattr(quiz_prep, "_pending", set())
    monkeypatch.setattr(quiz_prep, "_start_worker", lambda: None)
    generated, written = len(model["generator"].calls), len(model["writer"].calls)
    web = client()
    assert web.post(f"/api/v1/courses/{COURSE}/enroll").status_code == 201
    module_id, lesson_id = first_lessons()[0]
    opened = web.post(f"/api/v1/courses/{COURSE}/lessons/{module_id}/{lesson_id}/open",
                      json={"preferences": {"level": "advanced"}}).get_json()
    assert opened["status"] == "ready" and opened["source"] == "prepared"
    assert opened["interaction"]["selected_level"] == "advanced"         # the learner's level
    assert opened["interaction"]["prepared_lesson"]["lesson_id"] == lesson_id
    assert opened["slides"]["count"] >= slides.MIN_SLIDES
    assert len(model["generator"].calls) == generated and len(model["writer"].calls) == written
    assert quiz_prep._queue.qsize() == 1                                  # the advanced quiz, in the background
    # reopening gives the same copy, still without the model
    again = web.post(f"/api/v1/courses/{COURSE}/lessons/{module_id}/{lesson_id}/open", json={}).get_json()
    assert again["source"] == "yours" and again["interaction"]["interaction_id"] == opened["interaction"]["interaction_id"]


def test_the_lesson_quiz_prepared_with_the_course_opens_at_once(model, monkeypatch):
    prepare_java()
    import queue as queue_module
    monkeypatch.setattr(quiz_prep, "INLINE", False)                 # the next quiz: queued, not written here
    monkeypatch.setattr(quiz_prep, "_queue", queue_module.Queue())
    monkeypatch.setattr(quiz_prep, "_pending", set())
    monkeypatch.setattr(quiz_prep, "_start_worker", lambda: None)
    web = client()
    web.post(f"/api/v1/courses/{COURSE}/enroll")
    module_id, lesson_id = first_lessons()[0]
    opened = web.post(f"/api/v1/courses/{COURSE}/lessons/{module_id}/{lesson_id}/open",
                      json={"preferences": {"level": "beginner"}}).get_json()        # the course's level
    iid = opened["interaction"]["interaction_id"]
    written = len(model["writer"].calls)
    prep = web.get(f"/learning/quiz/status?interaction_id={iid}&level=beginner").get_json()["prep"]
    assert prep["state"] == "READY"
    made = web.post("/learning/quiz", json={"interaction_id": iid, "level": "beginner"})
    assert made.status_code == 201 and len(model["writer"].calls) == written
    assert made.get_json()["quiz"]["id"] != course_prep.prepared_lesson(COURSE, module_id, lesson_id)["quiz"]["id"]


def test_a_prepared_lesson_survives_a_restart(model):
    prepare_java()
    courses._sync.pop("key", None)
    course_prep._ready_paths.clear()                                   # a new process
    assert course_prep.course_state(COURSE)["published"]
    assert course_prep.prepared_lesson(COURSE, *first_lessons()[0])["result"]["topic"]


# ------------------------------------------------------------
# THE PUBLICATION CHECK
# ------------------------------------------------------------

def test_a_lesson_the_verifier_found_misleading_is_never_published(model):
    model["generator"].verdict = "misleading"
    prepare_java()
    module_id, lesson_id = first_lessons()[0]
    row = course_prep.lesson_states(COURSE)[(module_id, lesson_id)]
    assert row["state"] == "FAILED" and row["attempts"] == course_prep.MAX_ATTEMPTS
    assert "misleading" in row["error"]
    assert not course_prep.course_state(COURSE)["published"]
    assert course_prep.prepared_lesson(COURSE, module_id, lesson_id) is None


def test_an_offline_fallback_is_never_published():
    body = FakeGenerator(backend="rules")("q", {"level": "beginner"})
    ok, why = course_prep.publishable({"topic": "q", **body}, "q")
    assert not ok and "offline fallback" in why


def test_an_unverified_or_incomplete_lesson_is_never_published():
    body = FakeGenerator()("q", {"level": "beginner"})
    body["variants"]["advanced"]["verification"]["available"] = False
    assert course_prep.publishable({"topic": "q", **body}, "q") == (False, "the advanced level could not be verified")
    body = FakeGenerator()("q", {"level": "beginner"})
    body["variants"]["intermediate"]["status"] = "failed"
    assert course_prep.publishable({"topic": "q", **body}, "q")[1] == "levels not written: intermediate"


def test_the_checks_kept_with_a_lesson_are_the_real_counts():
    counts = {"SUPPORTED": 4, "LIKELY_SUPPORTED": 1, "UNCERTAIN": 3, "CONTRADICTED": 0, "NOT_VERIFIED": 1}
    body = FakeGenerator()("q", {"level": "beginner"})
    for v in body["variants"].values():
        v["verification"]["counts"] = counts
    ok, checks = course_prep.publishable({"topic": "q", **body}, "q")
    assert ok and checks["beginner"] == {"verdict": "partially_reliable", "reliability_score": 0.81, "supported": 5,
                                         "contradicted": 0, "insufficient_evidence": 4, "claims": 9, "corrected": 1,
                                         "publication": None, "held_back": 0, "sections_repaired": 0}


def test_a_failed_lesson_is_tried_a_bounded_number_of_times(model):
    model["generator"].fail = RuntimeError("model crashed")
    course_prep.request(COURSE)
    course_prep.run_inline_retries()
    assert len(model["generator"].calls) == 29 * course_prep.MAX_ATTEMPTS
    assert course_prep.course_state(COURSE)["state"] == "FAILED"
    # an administrator asks again: a fresh set of attempts
    model["generator"].fail = None
    assert course_prep.request(COURSE) == 29
    course_prep.run_inline_retries()
    assert course_prep.course_state(COURSE)["published"]


# ------------------------------------------------------------
# PRIORITY: A LEARNER'S QUESTION STOPS IT
# ------------------------------------------------------------

def test_a_stopped_job_is_queued_again_without_counting_an_attempt(model):
    model["generator"].fail = cancellation.GenerationCancelled()
    module_id, lesson_id = first_lessons()[0]
    course_prep._write(COURSE, module_id, lesson_id, position=0, question="q",
                       version=course_prep.version_of(courses.get_course(COURSE),
                                                      courses.get_course(COURSE)["modules_detail"][0]["lessons"][0]),
                       state=course_prep.QUEUED, attempts=0)
    course_prep.prepare(COURSE, module_id, lesson_id)
    row = course_prep.lesson_states(COURSE)[(module_id, lesson_id)]
    assert row["state"] == "QUEUED" and row["attempts"] == 0


def test_a_course_job_runs_at_the_lowest_priority(model):
    seen = {}

    def generate(question, preferences):
        seen["tier"] = priority.tier_of(cancellation.current())
        seen["blocked_by_quiz"] = None
        return FakeGenerator()(question, preferences)
    course_prep._providers["generate"] = generate
    course_prep.request(COURSE)
    assert seen["tier"] == priority.P4


def test_a_course_job_waits_for_a_learner(model, monkeypatch):
    monkeypatch.setattr(course_prep, "INLINE", False)
    monkeypatch.setattr(course_prep, "IDLE_S", 0.2)
    started = []
    monkeypatch.setitem(course_prep._providers, "generate",
                        lambda q, p: started.append(q) or FakeGenerator()(q, p))
    module_id, lesson_id = first_lessons()[0]
    import threading
    import time
    with priority.lesson():                                   # a learner's answer is being written
        course_prep._write(COURSE, module_id, lesson_id, position=0, question="q",
                           version="v", state=course_prep.QUEUED, attempts=0)
        job = threading.Thread(target=course_prep.prepare, args=(COURSE, module_id, lesson_id))
        job.start()
        time.sleep(0.6)
        assert started == []                                   # not started while the learner waits
    job.join(10)
    assert len(started) == 1


# ------------------------------------------------------------
# VERSIONS: STALE, COMPARE-AND-SET, NO DUPLICATES, RESUME
# ------------------------------------------------------------

def test_a_changed_lesson_definition_makes_it_stale_and_unpublishes_the_course(model, fresh):
    prepare_java()
    path = fresh / "java-programming.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["modules"][0]["lessons"][0]["objectives"].append("Name three places Java runs today")
    path.write_text(json.dumps(data), encoding="utf-8")
    courses._sync.pop("key", None)
    courses.ensure_synced()
    module_id, lesson_id = first_lessons()[0]
    assert course_prep.lesson_states(COURSE)[(module_id, lesson_id)]["state"] == "STALE"
    assert course_prep.prepared_lesson(COURSE, module_id, lesson_id) is None       # never served
    assert course_prep.course_state(COURSE)["state"] == "STALE"
    assert course_prep.request(COURSE) == 1                                        # only that lesson again
    assert course_prep.course_state(COURSE)["published"]


def test_an_older_job_never_overwrites_a_newer_definition(model):
    module_id, lesson_id = first_lessons()[0]
    course = courses.get_course(COURSE)
    lesson = course["modules_detail"][0]["lessons"][0]

    def overtaken(question, preferences):
        # while it writes, the lesson is queued again for a new definition
        course_prep._write(COURSE, module_id, lesson_id, version="newer", state=course_prep.QUEUED, job_id=None)
        return FakeGenerator()(question, preferences)
    course_prep._providers["generate"] = overtaken
    course_prep._write(COURSE, module_id, lesson_id, position=0, question=lesson["question"],
                       version=course_prep.version_of(course, lesson), state=course_prep.QUEUED, attempts=0)
    assert not course_prep.prepare(COURSE, module_id, lesson_id)
    with course_prep.connect() as db:
        row = course_prep._row(db, COURSE, module_id, lesson_id)
    assert row["state"] == "QUEUED" and row["version"] == "newer" and row["result"] is None


def test_asking_twice_queues_each_lesson_once(model, monkeypatch):
    monkeypatch.setattr(course_prep, "INLINE", False)
    monkeypatch.setattr(course_prep, "_start_worker", lambda: None)
    import queue as queue_module
    monkeypatch.setattr(course_prep, "_queue", queue_module.Queue())
    assert course_prep.request(COURSE) == 29
    course_prep.request(COURSE)
    assert course_prep._queue.qsize() == 29


def test_a_restart_queues_the_interrupted_lessons_again(model, monkeypatch):
    monkeypatch.setattr(course_prep, "_enqueue", lambda key: None)
    course_prep.request(COURSE)
    module_id, lesson_id = first_lessons()[0]
    course_prep._write(COURSE, module_id, lesson_id, state=course_prep.GENERATING, job_id="lost")
    queued = []
    monkeypatch.setattr(course_prep, "_enqueue", queued.append)
    assert course_prep.resume() == 29
    assert course_prep.lesson_states(COURSE)[(module_id, lesson_id)]["state"] == "QUEUED"
    assert len(queued) == 29


# ------------------------------------------------------------
# SLIDES
# ------------------------------------------------------------

def test_a_deck_is_cut_from_the_verified_lesson_only(monkeypatch):
    monkeypatch.setattr(visuals, "build_visual", lambda *a, **k: dict(HIERARCHY))
    deck = slides.build_deck(LESSON, "Inheritance", ["Explain extends"], "q", "Inheritance", course_title="Java")
    kinds = [s["kind"] for s in deck["slides"]]
    assert kinds[:2] == ["title", "objectives"] and "diagram" in kinds and "revision" in kinds
    assert {"steps", "example", "comparison", "application"} <= set(kinds)
    assert slides.unsupported_text(deck, LESSON) == []                 # no text the lesson does not have
    assert deck["version"] == slides.text_hash(LESSON)
    example = next(s for s in deck["slides"] if s["kind"] == "example")
    assert "class Dog extends Animal" in example["code"]


def test_only_lessons_a_structured_picture_helps_get_slides(monkeypatch):
    monkeypatch.setattr(visuals, "build_visual", lambda *a, **k: dict(KEY_IDEAS))
    assert slides.build_deck(LESSON, "Inheritance", [], "q", "Inheritance") is None
    monkeypatch.setattr(visuals, "build_visual", lambda *a, **k: dict(HIERARCHY))
    assert slides.build_deck("Java is a language used in many places. It runs on the JVM.", "x", [], "q", "x") is None


def test_slides_must_be_gone_through_before_the_lesson_is_complete(model):
    prepare_java()
    web = client()
    web.post(f"/api/v1/courses/{COURSE}/enroll")
    module_id, lesson_id = first_lessons()[0]
    base = f"/api/v1/courses/{COURSE}/lessons/{module_id}/{lesson_id}"
    deck = web.post(f"{base}/open", json={}).get_json()["slides"]
    assert deck["progress"] == {"seen": [], "total": deck["count"], "completed": False, "completed_at": None}
    refused = web.post(f"{base}/complete")
    assert refused.status_code == 409 and refused.get_json()["reason"] == "slides_not_seen"
    for number in range(1, deck["count"]):
        web.post(f"{base}/slides", json={"slide": number})
    assert web.post(f"{base}/complete").status_code == 409             # one still unseen
    last = web.post(f"{base}/slides", json={"slide": deck["count"]}).get_json()["progress"]
    assert last["completed"] and last["completed_at"]
    assert web.post(f"{base}/complete").status_code == 200
    # the progress is stored: reopening shows it
    assert web.post(f"{base}/open", json={}).get_json()["slides"]["progress"]["completed"]


def test_a_slide_outside_the_deck_is_refused(model):
    prepare_java()
    web = client()
    web.post(f"/api/v1/courses/{COURSE}/enroll")
    module_id, lesson_id = first_lessons()[0]
    base = f"/api/v1/courses/{COURSE}/lessons/{module_id}/{lesson_id}"
    count = web.post(f"{base}/open", json={}).get_json()["slides"]["count"]
    assert web.post(f"{base}/slides", json={"slide": count + 1}).status_code == 400
    assert web.post(f"{base}/slides", json={"slide": "2"}).status_code == 400


def test_a_lesson_without_a_deck_completes_as_before(model, monkeypatch):
    monkeypatch.setattr(visuals, "build_visual", lambda *a, **k: dict(KEY_IDEAS))
    prepare_java()
    web = client()
    web.post(f"/api/v1/courses/{COURSE}/enroll")
    module_id, lesson_id = first_lessons()[0]
    base = f"/api/v1/courses/{COURSE}/lessons/{module_id}/{lesson_id}"
    assert web.post(f"{base}/open", json={}).get_json()["slides"] is None
    assert web.post(f"{base}/complete").status_code == 200


# ------------------------------------------------------------
# ADMINISTRATION AND METRICS
# ------------------------------------------------------------

def test_administration_is_for_this_machine_only(model):
    outside = app_module.app.test_client()
    refused = outside.get("/api/v1/admin/course-prep", environ_base={"REMOTE_ADDR": "10.1.2.3"})
    assert refused.status_code == 403
    assert outside.post(f"/api/v1/admin/course-prep/{COURSE}", environ_base={"REMOTE_ADDR": "10.1.2.3"}).status_code == 403
    assert client().get("/api/v1/admin/course-prep").status_code == 200


def test_an_administrator_token_works_from_elsewhere(model, monkeypatch):
    monkeypatch.setattr(config, "ADMIN_TOKEN", "s3cret-token")
    outside = app_module.app.test_client()
    ok = outside.get("/api/v1/admin/status", headers={"X-Nexora-Admin": "s3cret-token"},
                     environ_base={"REMOTE_ADDR": "10.1.2.3"})
    bad = outside.get("/api/v1/admin/status", headers={"X-Nexora-Admin": "wrong"},
                      environ_base={"REMOTE_ADDR": "10.1.2.3"})
    assert ok.status_code == 200 and bad.status_code == 403


def test_an_administrator_queues_a_course_and_sees_each_lesson(model):
    reply = client().post(f"/api/v1/admin/course-prep/{COURSE}")
    assert reply.status_code == 202 and reply.get_json()["queued"] == 29
    lessons = client().get(f"/api/v1/admin/course-prep/{COURSE}").get_json()["lessons"]
    assert len(lessons) == 29 and all(l["state"] == "READY" and l["has_quiz"] for l in lessons)
    assert lessons[0]["checks"]["beginner"]["supported"] == 6


def test_the_metrics_report_the_scheduler_queues_and_machine(model):
    metrics = client().get("/api/v1/admin/metrics").get_json()
    assert set(metrics["scheduler"]["tiers"]) == {"P0", "P1", "P2", "P3", "P4"}
    assert "course_preparation" in metrics["queues"] and "quiz_preparation" in metrics["queues"]
    assert metrics["machine"]["ram"]["total_gb"] > 0


def test_a_lesson_left_in_the_middle_by_a_stopped_process_is_queued_again_on_request(model, monkeypatch):
    queued = []
    monkeypatch.setattr(course_prep, "_enqueue", queued.append)
    course_prep.request(COURSE)
    module_id, lesson_id = first_lessons()[0]
    course_prep._write(COURSE, module_id, lesson_id, state=course_prep.GENERATING, job_id="gone")
    queued.clear()
    course_prep.request(COURSE)
    assert course_prep.lesson_states(COURSE)[(module_id, lesson_id)]["state"] == "QUEUED"
    assert (COURSE, module_id, lesson_id) in queued


def test_slides_recorded_at_the_same_moment_are_all_kept(model):
    # found by the browser test: two requests read the seen list, each wrote
    # it back with only its own slide added, and one was lost
    import threading
    prepare_java()
    web = client()
    web.post(f"/api/v1/courses/{COURSE}/enroll")
    module_id, lesson_id = first_lessons()[0]
    base = f"/api/v1/courses/{COURSE}/lessons/{module_id}/{lesson_id}"
    count = web.post(f"{base}/open", json={}).get_json()["slides"]["count"]
    threads = [threading.Thread(target=progress.see_slide, args=(LEARNER, COURSE, module_id, lesson_id, n))
               for n in range(1, count + 1)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    deck = web.post(f"{base}/open", json={}).get_json()["slides"]
    assert deck["progress"]["seen"] == list(range(1, count + 1)) and deck["progress"]["completed"]
