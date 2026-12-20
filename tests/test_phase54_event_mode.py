"""
Event mode (config.EVENT_MODE, curated.py): a course that is not fully
prepared can be studied in the lessons that have content, curated lessons
open without any model call, lessons without content are "coming soon",
and a lesson is completed only after its slides and learning activity.
"""

import glob
import json
import os
import shutil

import pytest

import app as app_module
import config
import course_prep
import courses
import curated
import progress

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = "python-programming"

pytestmark = [pytest.mark.prepared_courses, pytest.mark.event_mode]


class NoModel:
    """Any model call fails the test: curated lessons must not need one."""

    def __getattr__(self, name):
        raise AssertionError(f"the model was called ({name})")


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    folder = tmp_path / "courses"
    shutil.copytree(os.path.join(ROOT, "data", "courses"), folder)
    monkeypatch.setattr(config, "COURSES_DIR", str(folder))
    monkeypatch.setattr(config, "COURSES_PATH", str(tmp_path / "courses.db"))
    monkeypatch.setattr(config, "LEARNERS_PATH", str(tmp_path / "learners.db"))
    monkeypatch.setattr(config, "HISTORY_PATH", str(tmp_path / "history.db"))
    monkeypatch.setattr(course_prep, "_pending", set())
    courses._sync.pop("key", None)
    monkeypatch.setattr(app_module, "get_backend", lambda: NoModel())
    monkeypatch.setattr(app_module, "get_nli", lambda: NoModel())
    yield


def client():
    return app_module.app.test_client()


def curated_lessons(course=PY):
    data = json.load(open(os.path.join(curated.CURATED_DIR, f"{course}.json"), encoding="utf-8"))
    return [(l["module_id"], l["lesson_id"]) for l in data["lessons"] if l.get("explanation")]


def url(m, l, what, course=PY):
    return f"/api/v1/courses/{course}/lessons/{m}/{l}/{what}"


def test_every_curated_file_is_well_formed_and_matches_the_catalogue():
    courses.ensure_synced()
    files = glob.glob(os.path.join(curated.CURATED_DIR, "*.json"))
    assert files
    for path in files:
        data = json.load(open(path, encoding="utf-8"))
        course = courses.get_course(data["course_id"])
        assert course, path
        known = {(m["id"], l["id"]) for m in course["modules_detail"] for l in m["lessons"]}
        for item in data["lessons"]:
            assert (item["module_id"], item["lesson_id"]) in known, (path, item["lesson_id"])
            a = item.get("activity")
            if item.get("explanation"):
                # the lesson page shows the course's title and objectives above the content
                official = next(l for m in course["modules_detail"] for l in m["lessons"]
                                if (m["id"], l["id"]) == (item["module_id"], item["lesson_id"]))
                assert item["title"] == official["title"], item["lesson_id"]
                assert item["objectives"] == official["objectives"], item["lesson_id"]
                for field in ("title", "intro", "objectives", "key_points", "summary"):
                    assert item.get(field), (path, item["lesson_id"], field)
                assert a, (path, item["lesson_id"], "activity")
            if a:
                assert len(a["options"]) >= 3 and 0 <= a["answer_index"] < len(a["options"]), item["lesson_id"]
                assert a["explanation"]
            for slide in item.get("slides", []):
                assert slide["kind"] in ("title", "objectives", "concept", "diagram", "example", "steps",
                                         "comparison", "revision"), slide
                if slide["kind"] == "diagram":
                    assert slide["visual"]["kind"] in ("hierarchy", "pipeline", "layers", "cycle", "journey",
                                                       "comparison", "memory", "key_ideas", "timeline")


def test_a_course_with_curated_lessons_is_event_ready_never_fully_prepared():
    listed = client().get("/api/v1/courses").get_json()["courses"]
    py = next(c for c in listed if c["id"] == PY)["preparation"]
    assert py["event_ready"] and py["status"] == "EVENT_READY" and not py["published"]
    assert py["lessons_available"] == len(curated_lessons()) and py["lessons_curated"] == py["lessons_available"]


def test_the_event_journey_open_activity_complete_and_progress_is_kept():
    assert client().post(f"/api/v1/courses/{PY}/enroll").status_code in (200, 201)
    view = client().get(f"/api/v1/courses/{PY}/progress").get_json()
    statuses = {(m["id"], l["id"]): l["status"] for m in view["modules"] for l in m["lessons"]}
    available = set(curated_lessons())
    assert all(statuses[k] == "available" for k in available)
    assert all(s == "coming_soon" for k, s in statuses.items() if k not in available)
    assert view["event"]["active"] and view["event"]["lessons_available"] == len(available)

    # a later curated lesson opens without the ones before it (free order)
    m, l = "collections", "lists"
    opened = client().post(url(m, l, "open"), json={}).get_json()
    assert opened["status"] == "ready" and opened["source"] == "curated"
    assert opened["interaction"]["curated_lesson"]["verification"] == "not_verified"
    assert "### Explanation" in opened["interaction"]["variants"]["beginner"]["content"]["content"]
    deck = opened["slides"]
    assert deck and deck["source"] == "curated" and deck["count"] == len(deck["slides"])

    # completion: slides first, then the activity
    reply = client().post(url(m, l, "complete"))
    assert reply.status_code == 409 and reply.get_json()["reason"] == "slides_not_seen"
    for n in range(1, deck["count"] + 1):
        assert client().post(url(m, l, "slides"), json={"slide": n}).status_code == 200
    reply = client().post(url(m, l, "complete"))
    assert reply.status_code == 409 and reply.get_json()["reason"] == "activity_not_done"

    activity = client().get(url(m, l, "activity")).get_json()["activity"]
    assert "answer_index" not in activity and not activity["completed"] and activity["required"] is True
    item = curated.lesson(PY, m, l)
    wrong = (item["activity"]["answer_index"] + 1) % len(item["activity"]["options"])
    result = client().post(url(m, l, "activity"), json={"choice": wrong}).get_json()
    assert result["correct"] is False and not result["activity"]["completed"]
    result = client().post(url(m, l, "activity"), json={"choice": item["activity"]["answer_index"]}).get_json()
    assert result["correct"] is True and result["activity"]["completed"] and result["activity"]["attempts"] == 2

    assert client().post(url(m, l, "complete")).status_code == 200
    view = client().get(f"/api/v1/courses/{PY}/progress").get_json()
    lesson = next(x for mod in view["modules"] for x in mod["lessons"] if x["id"] == l)
    assert lesson["status"] == "completed" and view["progress"]["lessons_completed"] == 1


def test_a_curated_lesson_without_slides_needs_only_its_activity():
    client().post(f"/api/v1/courses/{PY}/enroll")
    m, l = "basics", "variables-types"
    opened = client().post(url(m, l, "open"), json={}).get_json()
    assert opened["slides"] is None
    item = curated.lesson(PY, m, l)
    client().post(url(m, l, "activity"), json={"choice": item["activity"]["answer_index"]})
    assert client().post(url(m, l, "complete")).status_code == 200


def test_a_coming_soon_lesson_cannot_be_opened():
    client().post(f"/api/v1/courses/{PY}/enroll")
    reply = client().post(url("oop", "classes", "open"), json={})
    assert reply.status_code == 409 and reply.get_json()["reason"] == "coming_soon"


def test_bad_activity_answers_are_refused():
    client().post(f"/api/v1/courses/{PY}/enroll")
    m, l = "basics", "variables-types"
    assert client().post(url(m, l, "activity"), json={"choice": 0}).status_code == 409    # not opened yet
    client().post(url(m, l, "open"), json={})
    for bad in (-1, 99, "1", True, None):
        assert client().post(url(m, l, "activity"), json={"choice": bad}).status_code == 400


def test_without_event_mode_the_strict_rule_returns(monkeypatch):
    monkeypatch.setattr(config, "EVENT_MODE", False)
    listed = client().get("/api/v1/courses").get_json()["courses"]
    py = next(c for c in listed if c["id"] == PY)["preparation"]
    assert not py["event_ready"] and py["status"] == "PREPARING"
    reply = client().post(f"/api/v1/courses/{PY}/enroll")
    assert reply.status_code == 409 and reply.get_json()["reason"] == "preparing"


def test_a_prepared_lesson_takes_its_activity_from_its_verified_quiz(monkeypatch):
    quiz = {"questions": [{"question": "Which keyword makes a subclass?", "options": ["implements", "extends",
                                                                                      "super", "new"],
                           "answer_index": 1, "explanation": "A subclass extends its superclass."}]}
    found = curated.activity("java-programming", "inheritance", "extends", quiz)
    assert found["source"] == "prepared_quiz" and found["answer_index"] == 1
    assert "answer_index" not in curated.public(found)


def test_outside_event_rules_the_activity_is_offered_but_not_required(monkeypatch):
    # the lesson page shows Complete without the activity when the server does not require it
    assert client().post(f"/api/v1/courses/{PY}/enroll").status_code in (200, 201)
    m, l = "collections", "lists"
    assert client().post(url(m, l, "open"), json={}).status_code == 200
    assert client().get(url(m, l, "activity")).get_json()["activity"]["required"] is True
    monkeypatch.setattr(progress, "event_rules", lambda course_id: False)
    assert client().get(url(m, l, "activity")).get_json()["activity"]["required"] is False
