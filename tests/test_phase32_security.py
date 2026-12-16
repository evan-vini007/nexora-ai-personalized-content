"""Phase 10 of the platform: security checks across the whole app.

Two accounts in two browsers. Account A owns one of every kind of record
(an answer, a quiz, a course assessment, a learning path, course
progress, a certificate); account B tries to read, change or use each of
them by its id, and must find nothing. Also: scores cannot be reported by
the learner, cross-site requests carrying the session are refused, the
session cookie and the response headers, malformed input, and that
failures never show internal details.
"""

import json
import os
import shutil
import uuid

import pytest

import accounts
import app as app_module
import certificates
import config
import courses
import identity
import learner_store as store
import learning
import paths
import progress

pytestmark = pytest.mark.real_identity

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COURSE = "object-oriented-programming"
PASSWORD = "correct horse battery"


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    folder = tmp_path / "courses"
    shutil.copytree(os.path.join(ROOT, "data", "courses"), folder)
    monkeypatch.setattr(config, "COURSES_DIR", str(folder))
    monkeypatch.setattr(config, "COURSES_PATH", str(tmp_path / "courses.db"))
    monkeypatch.setattr(config, "LEARNERS_PATH", str(tmp_path / "learners.db"))
    monkeypatch.setattr(config, "HISTORY_PATH", str(tmp_path / "history.db"))
    courses._sync.pop("key", None)
    courses.ensure_synced()
    accounts._failures.clear()
    yield
    courses._sync.pop("key", None)


def account(username):
    client = app_module.app.test_client()
    reply = client.post("/api/v1/auth/signup", json={"username": username, "password": PASSWORD,
                                                     "display_name": username.title()})
    assert reply.status_code in (200, 201)
    with accounts.connect() as db:
        user_id = db.execute("SELECT user_id FROM users WHERE username = ?", (username,)).fetchone()[0]
    return client, accounts.learner_of(user_id)


@pytest.fixture
def two():
    """A's records, and B's browser."""

    a, alice = account("alice")
    b, bob = account("bob")
    with identity.acting_as(alice):
        text = "A class is a blueprint; an object is an instance of a class with its own state. " * 4
        iid = app_module.save_interaction({"status": "success", "topic": courses.get_course(COURSE)["modules_detail"][0]["lessons"][0]["question"],
                                           "preferences": {"level": "beginner"},
                                           "understanding": {"subject": "oop"},
                                           "content": {"content": text}})["interaction_id"]
        quiz_id = uuid.uuid4().hex
        learning.save_quiz({"id": quiz_id, "created_at": store.now(), "interaction_id": iid, "level": "beginner",
                            "topic_key": "oop", "topic": "OOP",
                            "questions": [{"id": "q1", "question": "A class is?", "type": "mcq",
                                           "options": ["A blueprint", "A loop", "A file", "A number"],
                                           "answer_index": 0, "difficulty": "easy", "explanation": "",
                                           "concept": "class"}]})
        progress.enroll(alice, COURSE)
        module = courses.get_course(COURSE)["modules_detail"][0]
        progress.start_lesson(alice, COURSE, module["id"], module["lessons"][0]["id"], iid)
        path_id = paths.save_path(alice, {"subject": "OOP", "topics": [
            {"id": "classes", "name": "Classes", "requires": []},
            {"id": "inheritance", "name": "Inheritance", "requires": ["classes"]}]}, "What is a class?", "beginner")
        assessment_id = uuid.uuid4().hex
        with store.connect() as db:
            db.execute("INSERT INTO course_assessments (assessment_id, learner_id, course_id, kind, module_id, status, "
                       "quiz_id, created_at, updated_at, progress, error) VALUES (?, ?, ?, 'module', ?, 'ready', ?, "
                       "?, ?, '{}', NULL)", (assessment_id, alice, COURSE, module["id"], quiz_id,
                                             store.now(), store.now()))
    cert_id = certificates.new_id()
    with certificates.connect() as db:
        db.execute("INSERT INTO certificates VALUES (?, ?, ?, 'Alice', 'OOP', '2026-10-11', ?, ?)",
                   (cert_id, alice, COURSE, store.now(), store.now()))
    return {"a": a, "alice": alice, "b": b, "bob": bob, "iid": iid, "quiz_id": quiz_id, "path_id": path_id,
            "assessment_id": assessment_id, "cert_id": cert_id, "module": module}


# ------------------------------------------------------------
# NOTHING OF A IS VISIBLE OR USABLE BY B
# ------------------------------------------------------------

def test_answers_are_private(two):
    b, iid = two["b"], two["iid"]
    assert b.get(f"/history/{iid}").status_code == 404
    assert b.delete(f"/history/{iid}").status_code == 404
    assert iid not in json.dumps(b.get("/history").get_json())
    assert two["a"].get(f"/history/{iid}").status_code == 200              # still there for its owner


def test_quizzes_are_private(two):
    b, quiz_id = two["b"], two["quiz_id"]
    assert b.get(f"/learning/quiz/{quiz_id}").status_code == 404
    assert b.post(f"/learning/quiz/{quiz_id}/submit", json={"answers": {"q1": 0}}).status_code == 404
    with identity.acting_as(two["alice"]):
        assert learning.get_quiz(quiz_id)[1] is None                         # not submitted for A either


def test_course_assessments_are_private(two):
    b, aid = two["b"], two["assessment_id"]
    assert b.get(f"/api/v1/courses/{COURSE}/assessments/{aid}").status_code == 404
    assert b.post(f"/api/v1/courses/{COURSE}/assessments/{aid}/submit", json={"answers": {}}).status_code == 404


def test_learning_paths_are_private(two):
    b, path_id = two["b"], two["path_id"]
    assert b.get(f"/learning/paths/{path_id}").status_code == 404
    assert b.post(f"/learning/paths/{path_id}/assessment", json={"kind": "topic_check"}).status_code == 404
    assert b.get("/learning/paths").get_json()["paths"] == []


def test_another_learners_path_cannot_be_written_to(two):
    b, bob, path_id = two["b"], two["bob"], two["path_id"]
    with identity.acting_as(bob):
        iid = app_module.save_interaction({"status": "success", "topic": "Inheritance",
                                           "preferences": {"level": "beginner"},
                                           "understanding": {"subject": "oop"},
                                           "content": {"content": "Inheritance lets a class reuse another. " * 5}}
                                          )["interaction_id"]
    b.post("/learning/path", json={"interaction_id": iid, "path_id": path_id, "topic_id": "inheritance"})
    assert "inheritance" not in paths.progress_rows(path_id)


def test_someone_elses_answer_cannot_become_my_lesson(two):
    b, bob, module = two["b"], two["bob"], two["module"]
    progress.enroll(bob, COURSE)
    reply = b.post(f"/api/v1/courses/{COURSE}/lessons/{module['id']}/{module['lessons'][0]['id']}/start",
                   json={"interaction_id": two["iid"]})
    assert reply.status_code in (404, 422)
    assert progress.course_view(bob, COURSE)["progress"]["lessons_completed"] == 0


def test_progress_and_achievements_are_per_learner(two):
    b = two["b"]
    assert b.get(f"/api/v1/courses/{COURSE}/progress").get_json()["enrolled"] is False
    assert b.get("/api/v1/me/courses").get_json()["courses"] == []
    profile = b.get("/api/v1/me/profile").get_json()
    assert profile["certificates"] == [] and profile["courses"]["in_progress"] == []


def test_certificates_pdfs_are_private_and_verification_is_minimal(two):
    b, cert_id = two["b"], two["cert_id"]
    assert b.get(f"/api/v1/me/certificates/{cert_id}/pdf").status_code == 404
    public = b.get(f"/api/v1/certificates/{cert_id}").get_json()
    assert set(public) == {"valid", "certificate_id", "name", "course", "completed_on"}


def test_the_student_api_refuses_other_app_learners(two):
    b, alice = two["b"], two["alice"]
    assert b.get(f"/api/v1/students/{alice}/mastery").status_code == 403
    assert b.put(f"/api/v1/students/{alice}", json={"level": "advanced"}).status_code == 403
    assert b.post(f"/api/v1/students/{alice}/engagement", json={"event_type": "view"}).status_code == 403
    assert alice not in json.dumps(b.get("/api/v1/students").get_json())


# ------------------------------------------------------------
# SCORES COME ONLY FROM GRADING ON THE SERVER
# ------------------------------------------------------------

def test_a_learner_cannot_report_its_own_score(two):
    b, bob = two["b"], two["bob"]
    store.ensure_catalog()
    topic = next(iter(store.topics()))
    reply = b.post(f"/api/v1/students/{bob}/assessments", json={"topic_id": topic, "score": 10, "max_score": 10})
    assert reply.status_code == 403
    assert store.assessments(bob) == []


def test_a_quiz_counts_once_however_often_it_is_submitted(two):
    a, quiz_id = two["a"], two["quiz_id"]
    first = a.post(f"/learning/quiz/{quiz_id}/submit", json={"answers": {"q1": 0}})
    again = a.post(f"/learning/quiz/{quiz_id}/submit", json={"answers": {"q1": 1}})
    assert first.status_code == 200 and again.status_code in (200, 409)
    with learning._connect() as db:
        assert db.execute("SELECT COUNT(*) FROM quiz_attempts WHERE quiz_id = ?", (quiz_id,)).fetchone()[0] == 1
    with identity.acting_as(two["alice"]):
        assert learning.get_quiz(quiz_id)[1]["correct"] == 1                 # the first answer stands


def test_completion_cannot_be_claimed_without_studying(two):
    b, bob, module = two["b"], two["bob"], two["module"]
    progress.enroll(bob, COURSE)
    lesson = module["lessons"][0]["id"]
    assert b.post(f"/api/v1/courses/{COURSE}/lessons/{module['id']}/{lesson}/complete").status_code == 409
    assert b.post(f"/api/v1/courses/{COURSE}/certificate").status_code in (403, 409)


# ------------------------------------------------------------
# SESSIONS, OTHER SITES, HEADERS, INPUT
# ------------------------------------------------------------

def test_the_session_cookie_is_http_only_and_same_site():
    client = app_module.app.test_client()
    reply = client.post("/api/v1/auth/signup", json={"username": "carol", "password": PASSWORD,
                                                     "display_name": "Carol"})
    cookie = "; ".join(reply.headers.getlist("Set-Cookie")).lower()
    assert "nexora_session=" in cookie and "httponly" in cookie and "samesite=lax" in cookie


def test_requests_from_other_sites_with_the_session_are_refused(two):
    a = two["a"]
    reply = a.post(f"/api/v1/courses/{COURSE}/enroll", headers={"Origin": "https://evil.example"})
    assert reply.status_code == 403
    assert a.post(f"/api/v1/courses/{COURSE}/enroll", headers={"Origin": "http://localhost"}).status_code in (200, 201)


def test_security_headers():
    client = app_module.app.test_client()
    for path in ("/", "/api/v1/courses", "/verify"):
        headers = client.get(path).headers
        assert headers["X-Content-Type-Options"] == "nosniff"
        assert headers["X-Frame-Options"] == "DENY"
        assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]


@pytest.mark.parametrize("path", [
    "/api/v1/courses/' OR 1=1 --", "/api/v1/courses/..%2F..%2Fsecret.key", "/learning/paths/' OR '1'='1",
    "/history/%00", "/api/v1/certificates/<script>", "/verify/' OR 1=1",
])
def test_odd_ids_are_simply_not_found(path):
    reply = app_module.app.test_client().get(path)
    assert reply.status_code in (404, 400)


@pytest.mark.parametrize("payload", [b"{", b"[]", b"null", b'"text"', b'{"answers": "x"}'])
def test_malformed_bodies_get_a_clear_400_or_404(payload, two):
    a = two["a"]
    for url in (f"/learning/quiz/{two['quiz_id']}/submit", "/api/v1/verify",
                f"/api/v1/courses/{COURSE}/assessments"):
        reply = a.post(url, data=payload, content_type="application/json")
        assert 400 <= reply.status_code < 500, (url, payload, reply.status_code)


def test_failures_never_show_internal_details(two, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("sqlite3.OperationalError: database is locked at C:\\secret\\path")

    import quiz as quiz_engine
    monkeypatch.setattr(quiz_engine, "submit", broken)
    reply = two["a"].post(f"/learning/quiz/{two['quiz_id']}/submit", json={"answers": {"q1": 0}})
    body = reply.get_json()
    assert reply.status_code == 500 and "sqlite" not in body["message"] and "secret" not in body["message"]
    assert "try again" in body["message"].lower()


def test_secret_key_and_databases_are_not_served():
    client = app_module.app.test_client()
    for path in ("/data/secret.key", "/static/../data/secret.key", "/static/../../data/learners.db",
                 "/static/%2e%2e/%2e%2e/data/history.db"):
        assert client.get(path).status_code == 404
