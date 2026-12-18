"""Phase 2 of the platform: the course catalogue.

Courses are authored as JSON files (data/courses/), validated, synced into
the course database and served by GET /api/v1/courses and
/api/v1/courses/<id>.
"""

import copy
import json
import os
import shutil

import pytest

import app as app_module
import config
import courses

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REAL_DIR = os.path.join(ROOT, "data", "courses")
INITIAL = ["java-programming", "python-programming", "c-programming", "cpp-programming",
           "full-stack-development", "ui-ux-design", "dbms", "operating-systems", "object-oriented-programming"]


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    folder = tmp_path / "courses"
    shutil.copytree(REAL_DIR, folder)
    monkeypatch.setattr(config, "COURSES_DIR", str(folder))
    monkeypatch.setattr(config, "COURSES_PATH", str(tmp_path / "courses.db"))
    courses._sync.pop("key", None)
    yield folder
    courses._sync.pop("key", None)


@pytest.fixture
def client():
    return app_module.app.test_client()


def raw(course_id):
    with open(os.path.join(REAL_DIR, f"{course_id}.json"), encoding="utf-8") as handle:
        return json.load(handle)


# ------------------------------------------------------------
# THE NINE INITIAL COURSES
# ------------------------------------------------------------

def test_every_initial_course_file_is_valid():
    for course_id in INITIAL:
        course, errors = courses.validate(raw(course_id))
        assert errors == [], (course_id, errors)
        assert course["modules"] and all(m["lessons"] for m in course["modules"])


def test_all_nine_courses_are_in_the_catalogue_in_order(client):
    data = client.get("/api/v1/courses").get_json()
    assert [c["id"] for c in data["courses"]] == INITIAL
    assert data["total"] == 9
    for c in data["courses"]:
        assert c["modules"] >= 8 and c["lessons"] >= 15
        assert c["estimated_hours"] > c["lesson_minutes"] / 60      # quizzes and assessments add time
        assert c["estimate_basis"]


def test_each_course_has_a_working_detail_page(client):
    for course_id in INITIAL:
        c = client.get(f"/api/v1/courses/{course_id}").get_json()
        assert c["id"] == course_id and c["description"] and c["objectives"]
        assert sum(len(m["lessons"]) for m in c["modules_detail"]) == c["lessons"]
        assert all(l["objectives"] for m in c["modules_detail"] for l in m["lessons"])
        kinds = [s["kind"] for s in c["milestones"]]
        assert kinds[-2:] == ["all_modules", "final_passed"] and "modules" in kinds
        assert c["rules"]["final_assessment"]["pass_percent"] > 0


def test_an_unknown_course_is_404(client):
    assert client.get("/api/v1/courses/basket-weaving").status_code == 404


def test_course_prerequisites_point_to_catalogue_courses(client):
    c = client.get("/api/v1/courses/cpp-programming").get_json()
    assert c["prerequisite_courses"] == [{"id": "c-programming", "title": "C Programming"}]


# ------------------------------------------------------------
# SEARCH AND FILTERS
# ------------------------------------------------------------

def test_search_finds_courses_by_the_lessons_inside_them(client):
    found = client.get("/api/v1/courses?q=recursion").get_json()["courses"]
    ids = [c["id"] for c in found]
    assert {"java-programming", "python-programming", "c-programming"} <= set(ids)
    java = next(c for c in found if c["id"] == "java-programming")
    assert [m["title"] for m in java["matches"]] == ["Recursion"]


def test_search_needs_every_word():
    courses.ensure_synced()
    assert [c["id"] for c in courses.list_courses("sql joins")] == ["dbms"]
    assert courses.list_courses("quantum chromodynamics") == []


def test_filters_by_category_and_level(client):
    data = client.get("/api/v1/courses?category=Programming%20Languages&level=beginner").get_json()
    assert [c["id"] for c in data["courses"]] == ["java-programming", "python-programming", "c-programming"]
    names = {c["name"]: c["courses"] for c in data["categories"]}
    assert names["Programming Languages"] == 4 and sum(names.values()) == 9


def test_an_unknown_level_is_rejected(client):
    assert client.get("/api/v1/courses?level=expert").status_code == 400


# ------------------------------------------------------------
# VALIDATION
# ------------------------------------------------------------

def broken(change):
    data = copy.deepcopy(raw("java-programming"))
    change(data)
    return courses.validate(data)[1]


@pytest.mark.parametrize("change, message", [
    (lambda d: d["modules"].append(copy.deepcopy(d["modules"][0])), "is used twice"),
    (lambda d: d["modules"][1].update(requires=["files"]), "not an earlier module"),
    (lambda d: d["modules"][0]["lessons"].clear(), "has no lessons"),
    (lambda d: d["milestones"][0].update(modules=["nowhere"]), "unknown: nowhere"),
    (lambda d: d.update(level="expert"), "level must be one of"),
    (lambda d: d["final_assessment"].update(pass_percent=150), "pass_percent"),
    (lambda d: d["modules"][0]["lessons"][0].update(minutes=0), "minutes"),
    (lambda d: d["modules"][0]["lessons"][0].update(activities=["quiz"]), "must include 'lesson'"),
    (lambda d: d.update(id="Java Programming"), "id must be lowercase"),
])
def test_invalid_courses_are_rejected_with_the_reason(change, message):
    errors = broken(change)
    assert any(message in e for e in errors), errors


def test_an_invalid_file_is_reported_and_skipped_not_half_loaded(fresh):
    data = raw("dbms")
    data["modules"][0]["lessons"] = []
    (fresh / "dbms.json").write_text(json.dumps(data), encoding="utf-8")
    result = courses.sync()
    assert any(e.startswith("dbms.json") for e in result["errors"])
    assert "dbms" not in [c["id"] for c in courses.list_courses()]
    assert len(courses.list_courses()) == 8


def test_a_missing_prerequisite_course_is_reported(fresh):
    os.remove(fresh / "c-programming.json")
    errors = courses.sync()["errors"]
    assert any("prerequisite course(s) c-programming" in e for e in errors)


# ------------------------------------------------------------
# SYNC
# ------------------------------------------------------------

def test_sync_is_idempotent_and_picks_up_changes(fresh):
    assert courses.sync()["loaded"] == 9
    assert courses.sync() == {"loaded": 0, "unchanged": 9, "inactive": 0, "errors": []}
    data = raw("dbms")
    data["title"] = "Databases"
    (fresh / "dbms.json").write_text(json.dumps(data), encoding="utf-8")
    assert courses.sync()["loaded"] == 1
    assert courses.get_course("dbms")["title"] == "Databases"


def test_a_new_course_file_appears_without_code_changes(fresh, client):
    data = raw("dbms")
    data.update(id="data-science-basics", title="Data Science Basics", category="Data", order=10)
    (fresh / "data-science-basics.json").write_text(json.dumps(data), encoding="utf-8")
    courses._sync.pop("key", None)
    found = client.get("/api/v1/courses").get_json()
    assert found["courses"][-1]["id"] == "data-science-basics"
    assert {"name": "Data", "courses": 1} in found["categories"]


def test_a_removed_course_is_kept_but_hidden(fresh):
    courses.sync()
    os.remove(fresh / "object-oriented-programming.json")
    assert courses.sync()["inactive"] == 1
    assert courses.get_course("object-oriented-programming") is None
    with courses.connect() as db:
        assert db.execute("SELECT active FROM courses WHERE course_id = 'object-oriented-programming'").fetchone()[0] == 0


def test_health_reports_the_catalogue(client):
    component = client.get("/api/v1/health").get_json()["components"]["courses"]
    assert component == {"status": "ok", "courses": 9, "errors": []}
