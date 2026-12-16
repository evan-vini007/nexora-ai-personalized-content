"""Phase 3 of the platform: enrollment, lesson progress, modules,
milestones and the final assessment - all from records, never from the page.
"""

import os
import shutil
from datetime import datetime, timedelta, timezone

import pytest

import answering
import app as app_module
import config
import courses
import learner_store as store
import progress

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ME = "local-learner"
COURSE = "object-oriented-programming"


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    folder = tmp_path / "courses"
    shutil.copytree(os.path.join(ROOT, "data", "courses"), folder)
    monkeypatch.setattr(config, "COURSES_DIR", str(folder))
    monkeypatch.setattr(config, "COURSES_PATH", str(tmp_path / "courses.db"))
    monkeypatch.setattr(config, "LEARNERS_PATH", str(tmp_path / "learners.db"))
    monkeypatch.setattr(config, "HISTORY_PATH", str(tmp_path / "history.db"))
    monkeypatch.setattr(config, "LOCAL_STUDENT_ID", ME)
    courses._sync.pop("key", None)
    courses.ensure_synced()
    answering.clear_cache()
    yield
    courses._sync.pop("key", None)


@pytest.fixture
def client():
    return app_module.app.test_client()


def lesson_answer(module_id, lesson_id,
                  text="Encapsulation hides an object's fields behind methods so its state stays valid. " * 5):
    body = {"status": "success", "topic": progress._question(COURSE, module_id, lesson_id), "preferences": {"level": "beginner"},
            "understanding": {"subject": "oop"}, "content": {"content": text}, "levels": ["beginner"],
            "variants": {"beginner": {"status": "ready", "content": {"content": text}}}}
    return app_module.save_interaction(body)["interaction_id"]


def structure():
    c = courses.get_course(COURSE)
    return [(m["id"], [l["id"] for l in m["lessons"]]) for m in c["modules_detail"]]


def study(module_id, lesson_id):
    progress.start_lesson(ME, COURSE, module_id, lesson_id, lesson_answer(module_id, lesson_id))
    view, _ = progress.complete_lesson(ME, COURSE, module_id, lesson_id)
    return view


def finish_module(module_id, percent=100):
    lessons = dict(structure())[module_id]
    for lesson_id in lessons:
        study(module_id, lesson_id)
    progress.record_attempt(ME, COURSE, "module", percent, 100, module_id=module_id, ref=f"{module_id}-{percent}")


def module(view, module_id):
    return next(m for m in view["modules"] if m["id"] == module_id)


# ------------------------------------------------------------
# ENROLLMENT AND UNLOCKING
# ------------------------------------------------------------

def test_before_enrolling_nothing_is_open():
    view = progress.course_view(ME, COURSE)
    assert view["enrolled"] is False and view["next"]["kind"] == "enroll"
    assert all(l["status"] == "locked" for m in view["modules"] for l in m["lessons"])
    assert view["progress"]["percent"] == 0


def test_enrolling_opens_the_first_lesson_only():
    _, created = progress.enroll(ME, COURSE)
    assert created and progress.enroll(ME, COURSE)[1] is False
    view = progress.course_view(ME, COURSE)
    first, second = view["modules"][0], view["modules"][1]
    assert [l["status"] for l in first["lessons"]] == ["available"] + ["locked"] * (len(first["lessons"]) - 1)
    assert second["status"] == "locked" and second["lessons"][0]["status"] == "locked"
    assert view["next"]["kind"] == "lesson" and view["next"]["action"] == "start"
    assert view["current"]["lesson_id"] == first["lessons"][0]["id"]


def test_an_unknown_course_cannot_be_joined():
    with pytest.raises(progress.ProgressError) as error:
        progress.enroll(ME, "basket-weaving")
    assert error.value.status == 404


# ------------------------------------------------------------
# LESSONS: STARTED BY A REAL AI LESSON, COMPLETED AFTER STUDYING
# ------------------------------------------------------------

def test_a_lesson_starts_only_with_a_generated_lesson():
    progress.enroll(ME, COURSE)
    (m1, lessons), *_ = structure()
    with pytest.raises(progress.ProgressError) as error:
        progress.start_lesson(ME, COURSE, m1, lessons[0], "no-such-answer")
    assert error.value.reason == "no_lesson_content"
    view = progress.start_lesson(ME, COURSE, m1, lessons[0], lesson_answer(m1, lessons[0]))
    assert module(view, m1)["lessons"][0]["status"] == "in_progress"
    assert view["next"]["action"] == "continue"


def test_a_locked_lesson_cannot_be_started():
    progress.enroll(ME, COURSE)
    (m1, lessons), (m2, later), *_ = structure()
    for target in [(m1, lessons[1]), (m2, later[0])]:
        with pytest.raises(progress.ProgressError) as error:
            progress.start_lesson(ME, COURSE, *target, lesson_answer(*target))
        assert error.value.status == 409


def test_clicking_complete_without_studying_does_nothing():
    progress.enroll(ME, COURSE)
    (m1, lessons), *_ = structure()
    with pytest.raises(progress.ProgressError) as error:
        progress.complete_lesson(ME, COURSE, m1, lessons[0])
    assert error.value.reason == "not_studied"
    assert progress.course_view(ME, COURSE)["progress"]["lessons_completed"] == 0


def test_completing_a_lesson_opens_the_next_once():
    progress.enroll(ME, COURSE)
    (m1, lessons), *_ = structure()
    view = study(m1, lessons[0])
    assert [l["status"] for l in module(view, m1)["lessons"][:2]] == ["completed", "available"]
    again, changed = progress.complete_lesson(ME, COURSE, m1, lessons[0])
    assert changed is False and again["progress"]["lessons_completed"] == 1


def test_completion_is_not_mastery():
    progress.enroll(ME, COURSE)
    (m1, lessons), *_ = structure()
    study(m1, lessons[0])
    assert store.assessments(ME) == [] and store.stored_mastery(ME) == {}


# ------------------------------------------------------------
# MODULES: LESSONS + A PASSED MODULE ASSESSMENT
# ------------------------------------------------------------

def test_a_module_needs_its_assessment_passed():
    progress.enroll(ME, COURSE)
    (m1, lessons), (m2, _), *_ = structure()
    for lesson_id in lessons:
        view = study(m1, lesson_id)
    assert module(view, m1)["status"] == "in_progress"
    assert module(view, m1)["assessment"]["status"] == "available"
    assert view["next"]["kind"] == "module_assessment"
    assert module(view, m2)["status"] == "locked"

    assert progress.record_attempt(ME, COURSE, "module", 3, 6, module_id=m1, ref="a1") is False
    view = progress.course_view(ME, COURSE)
    assert module(view, m2)["status"] == "locked" and module(view, m1)["assessment"]["best_percent"] == 50.0

    assert progress.record_attempt(ME, COURSE, "module", 5, 6, module_id=m1, ref="a2") is True
    view = progress.course_view(ME, COURSE)
    assert module(view, m1)["status"] == "completed" and module(view, m1)["completed_at"]
    assert module(view, m2)["lessons"][0]["status"] == "available"


def test_the_same_graded_attempt_counts_once():
    progress.enroll(ME, COURSE)
    (m1, _), *_ = structure()
    for _ in range(3):
        progress.record_attempt(ME, COURSE, "module", 1, 6, module_id=m1, ref="same-quiz")
    assert len(progress.attempts(ME, COURSE, "module")) == 1


def test_overall_progress_counts_every_requirement():
    progress.enroll(ME, COURSE)
    (m1, lessons), *_ = structure()
    finish_module(m1)
    view = progress.course_view(ME, COURSE)
    p = view["progress"]
    assert p["requirements_total"] == p["lessons_total"] + p["modules_total"] + 1
    assert p["requirements_met"] == len(lessons) + 1
    assert p["percent"] == round(100 * p["requirements_met"] / p["requirements_total"])
    assert 0 < p["remaining_minutes"] < courses.get_course(COURSE)["estimated_hours"] * 60


# ------------------------------------------------------------
# MILESTONES AND THE FINAL ASSESSMENT
# ------------------------------------------------------------

def test_milestones_are_achieved_by_their_modules():
    progress.enroll(ME, COURSE)
    foundation = next(s for s in courses.get_course(COURSE)["milestones"] if s["id"] == "foundation")
    for m in foundation["modules"]:
        finish_module(m["id"])
    view = progress.course_view(ME, COURSE)
    states = {s["id"]: s["achieved"] for s in view["milestones"]}
    assert states["foundation"] is True and states["core"] is False and states["completed"] is False
    assert next(s for s in view["milestones"] if s["id"] == "foundation")["achieved_at"]


def all_modules():
    progress.enroll(ME, COURSE)
    for module_id, _ in structure():
        finish_module(module_id)


def test_the_final_assessment_opens_after_every_module_and_follows_its_rules():
    progress.enroll(ME, COURSE)
    for module_id, _ in structure()[:-1]:
        finish_module(module_id)
    assert progress.course_view(ME, COURSE)["final_assessment"]["status"] == "locked"
    finish_module(structure()[-1][0])
    view = progress.course_view(ME, COURSE)
    final = view["final_assessment"]
    assert final["status"] == "available" and view["next"]["kind"] == "final_assessment"
    assert next(s for s in view["milestones"] if s["id"] == "final-unlocked")["achieved"]

    progress.record_attempt(ME, COURSE, "final", 6, 15, ref="f1")
    view = progress.course_view(ME, COURSE)
    assert view["final_assessment"]["status"] == "waiting" and view["final_assessment"]["attempts_left"] == 2
    later = datetime.now(timezone.utc) + timedelta(hours=25)
    assert progress.course_view(ME, COURSE, at=later)["final_assessment"]["status"] == "available"

    progress.record_attempt(ME, COURSE, "final", 7, 15, ref="f2")
    progress.record_attempt(ME, COURSE, "final", 8, 15, ref="f3")
    view = progress.course_view(ME, COURSE, at=later + timedelta(days=3))
    assert view["final_assessment"]["status"] == "no_attempts_left"
    assert view["completed"] is False and view["next"]["kind"] == "no_attempts_left"


def test_passing_the_final_assessment_completes_the_course():
    all_modules()
    progress.record_attempt(ME, COURSE, "final", 12, 15, ref="pass")
    view = progress.course_view(ME, COURSE)
    assert view["completed"] and view["completed_at"] and view["progress"]["percent"] == 100
    assert all(s["achieved"] for s in view["milestones"])
    assert view["next"]["kind"] == "completed"
    assert progress.enrollment(ME, COURSE)["completed_at"] == view["completed_at"]


# ------------------------------------------------------------
# MY COURSES AND OTHER LEARNERS
# ------------------------------------------------------------

def test_my_courses_lists_enrollments_with_their_next_step():
    progress.enroll(ME, "dbms")
    progress.enroll(ME, COURSE)
    (m1, lessons), *_ = structure()
    study(m1, lessons[0])
    mine = progress.my_courses(ME)
    assert [c["course_id"] for c in mine] == [COURSE, "dbms"]        # most recently active first
    assert mine[0]["progress"]["lessons_completed"] == 1 and mine[0]["next"]["kind"] == "lesson"


def test_progress_belongs_to_one_learner():
    progress.enroll(ME, COURSE)
    (m1, lessons), *_ = structure()
    study(m1, lessons[0])
    other = progress.course_view("someone-else", COURSE)
    assert other["enrolled"] is False and other["progress"]["lessons_completed"] == 0


# ------------------------------------------------------------
# THE API
# ------------------------------------------------------------

def test_the_api_follows_the_same_rules(client):
    (m1, lessons), (m2, later), *_ = structure()
    base = f"/api/v1/courses/{COURSE}"
    assert client.get(f"{base}/progress").get_json()["enrolled"] is False
    assert client.post(f"{base}/enroll").status_code == 201
    assert client.post(f"{base}/enroll").status_code == 200

    locked = client.post(f"{base}/lessons/{m2}/{later[0]}/start", json={"interaction_id": lesson_answer(m2, later[0])})
    assert locked.status_code == 409 and locked.get_json()["reason"] == "locked"
    unstudied = client.post(f"{base}/lessons/{m1}/{lessons[0]}/complete")
    assert unstudied.status_code == 409 and unstudied.get_json()["reason"] == "not_studied"
    missing = client.post(f"{base}/lessons/{m1}/{lessons[0]}/start", json={"interaction_id": "nope"})
    assert missing.status_code == 422

    started = client.post(f"{base}/lessons/{m1}/{lessons[0]}/start",
                          json={"interaction_id": lesson_answer(m1, lessons[0])})
    assert started.status_code == 200
    done = client.post(f"{base}/lessons/{m1}/{lessons[0]}/complete").get_json()
    assert done["changed"] is True and done["progress"]["lessons_completed"] == 1
    assert client.get("/api/v1/me/courses").get_json()["courses"][0]["course_id"] == COURSE
    assert client.post(f"{base}/lessons/{m1}/nope/start", json={"interaction_id": "x"}).status_code == 404


def test_every_lesson_has_the_question_the_tutor_is_asked():
    c = courses.get_course("java-programming")
    lesson = c["modules_detail"][3]["lessons"][2]
    assert lesson["question"].startswith("Teach me the lesson “Recursion” (Java Programming, Methods and Recursion)")
    assert "identify the base case" in lesson["question"]


def test_a_no_explanation_fallback_is_not_a_lesson():
    progress.enroll(ME, COURSE)
    (m1, lessons), *_ = structure()
    body = {"status": "success", "topic": "A lesson", "preferences": {"level": "beginner"},
            "content": {"content": "The rule-based fallback generator has no built-in explanation for this topic.",
                        "knowledge_available": False}}
    fallback = app_module.save_interaction(body)["interaction_id"]
    with pytest.raises(progress.ProgressError) as error:
        progress.start_lesson(ME, COURSE, m1, lessons[0], fallback)
    assert error.value.reason == "no_lesson_content"
