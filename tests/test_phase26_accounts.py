"""Phase 4 of the platform: guests, accounts, sessions, owner scoping and
moving data into an account. Every test here uses real identities: each
test client is a separate browser.
"""

import os
import shutil
import threading

import pytest

import accounts
import answering
import app as app_module
import config
import courses
import history
import identity
import learner_store as store
import learning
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
    answering.clear_cache()
    yield
    courses._sync.pop("key", None)


def browser():
    return app_module.app.test_client()


def learner_of(client):
    """The learner id behind a browser (guest, or the account it is logged in to)."""
    me = client.get("/api/v1/auth/me").get_json()
    if me["authenticated"]:
        with accounts.connect() as db:
            row = db.execute("SELECT user_id FROM users WHERE username = ?", (me["user"]["username"],)).fetchone()
        return accounts.learner_of(row[0])
    with client.session_transaction() as s:
        return s["guest"]


def lesson_answer(text="Objects bundle state and behaviour; a class is the blueprint objects are made from. " * 5):
    body = {"status": "success", "topic": progress._question(COURSE, *first_lesson()),
            "preferences": {"level": "beginner"}, "understanding": {"subject": "oop"}, "content": {"content": text}}
    return app_module.save_interaction(body)["interaction_id"]


def first_lesson():
    module = courses.get_course(COURSE)["modules_detail"][0]
    return module["id"], module["lessons"][0]["id"]


def study_as(learner):
    """Enroll and complete the first lesson, as that learner."""
    with identity.acting_as(learner):
        progress.enroll(learner, COURSE)
        module_id, lesson_id = first_lesson()
        progress.start_lesson(learner, COURSE, module_id, lesson_id, lesson_answer())
        progress.complete_lesson(learner, COURSE, module_id, lesson_id)


def signup(client, username="ada", password=PASSWORD, **extra):
    return client.post("/api/v1/auth/signup", json={"username": username, "password": password,
                                                    "display_name": extra.pop("display_name", "Ada"), **extra})


# ------------------------------------------------------------
# GUESTS
# ------------------------------------------------------------

def test_every_browser_is_its_own_guest():
    a, b = browser(), browser()
    assert a.get("/api/v1/auth/me").get_json()["kind"] == "guest"
    assert learner_of(a) != learner_of(b)
    assert learner_of(a) == learner_of(a)          # the same browser stays the same guest


def test_a_guest_can_learn_and_keeps_its_progress():
    a = browser()
    assert a.post(f"/api/v1/courses/{COURSE}/enroll").status_code == 201
    assert a.get("/api/v1/me/courses").get_json()["courses"][0]["course_id"] == COURSE


def test_guests_never_see_each_others_data():
    a, b = browser(), browser()
    study_as(learner_of(a))
    with identity.acting_as(learner_of(a)):
        answer = lesson_answer()
    assert a.get(f"/history/{answer}").status_code == 200
    assert b.get(f"/history/{answer}").status_code == 404
    assert b.delete(f"/history/{answer}").get_json().get("status") != "success"
    assert b.get("/history").get_json()["items"] == []
    assert b.get("/api/v1/me/courses").get_json()["courses"] == []
    assert a.get(f"/history/{answer}").status_code == 200            # B's delete did nothing


def test_pre_account_data_is_never_shown_to_a_guest():
    legacy = lesson_answer()                       # saved outside a request: the local learner
    a = browser()
    assert a.get(f"/history/{legacy}").status_code == 404
    assert a.get("/history").get_json()["items"] == []


def test_background_work_keeps_the_requesters_identity():
    seen = []
    with identity.acting_as("guest-" + "a" * 32):
        identity.start_thread(lambda: seen.append(identity.current())).join()
    assert seen == ["guest-" + "a" * 32]


# ------------------------------------------------------------
# SIGNING UP
# ------------------------------------------------------------

@pytest.mark.parametrize("username, password, field", [
    ("ab", PASSWORD, "username"),
    ("bad name!", PASSWORD, "username"),
    ("ada", "short", "password"),
    ("ada", "password123", "password"),
    ("ada", "aaaaaaaaaaaa", "password"),
    ("adalovelace", "adalovelace", "password"),
])
def test_sign_up_rules(username, password, field):
    reply = signup(browser(), username, password)
    assert reply.status_code == 400 and reply.get_json()["field"] == field


def test_sign_up_logs_in_and_returns_recovery_codes_once():
    a = browser()
    reply = signup(a)
    assert reply.status_code == 201
    body = reply.get_json()
    assert body["authenticated"] and body["user"]["display_name"] == "Ada"
    assert len(body["recovery_codes"]) == accounts.RECOVERY_CODES
    assert "recovery_codes" not in a.get("/api/v1/auth/me").get_json()


def test_usernames_are_unique_ignoring_case():
    signup(browser(), "Ada")
    assert signup(browser(), "ada").status_code == 409


def test_passwords_and_tokens_are_never_stored_in_plain_text():
    a = browser()
    codes = signup(a).get_json()["recovery_codes"]
    with accounts.connect() as db:
        user = db.execute("SELECT * FROM users").fetchone()
        tokens = [r[0] for r in db.execute("SELECT token_hash FROM auth_sessions")]
        stored_codes = [r[0] for r in db.execute("SELECT code_hash FROM recovery_codes")]
    assert PASSWORD not in user["password_hash"] and user["password_hash"].startswith("scrypt:")
    with a.session_transaction() as s:
        assert s["auth"] not in tokens and accounts._hash_token(s["auth"]) in tokens
    assert not set(codes) & set(stored_codes)


# ------------------------------------------------------------
# LOGGING IN AND OUT
# ------------------------------------------------------------

def test_log_in_and_resume_on_another_browser():
    a = browser()
    signup(a)
    a.post(f"/api/v1/courses/{COURSE}/enroll")
    b = browser()
    assert b.post("/api/v1/auth/login", json={"username": "ADA", "password": PASSWORD}).status_code == 200
    assert b.get("/api/v1/me/courses").get_json()["courses"][0]["course_id"] == COURSE


def test_wrong_credentials_give_one_answer_and_are_limited():
    signup(browser())
    b = browser()
    wrong = b.post("/api/v1/auth/login", json={"username": "ada", "password": "not the password"})
    unknown = b.post("/api/v1/auth/login", json={"username": "nobody", "password": "not the password"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.get_json()["error"] == unknown.get_json()["error"]
    for _ in range(accounts.MAX_FAILURES_PER_NAME):
        b.post("/api/v1/auth/login", json={"username": "ada", "password": "still wrong!!"})
    limited = b.post("/api/v1/auth/login", json={"username": "ada", "password": PASSWORD})
    assert limited.status_code == 429


def test_log_out_ends_the_session():
    a = browser()
    signup(a)
    with a.session_transaction() as s:
        token = s["auth"]
    assert a.post("/api/v1/auth/logout").status_code == 200
    assert a.get("/api/v1/auth/me").get_json()["authenticated"] is False
    with accounts.connect() as db:
        assert db.execute("SELECT 1 FROM auth_sessions WHERE token_hash = ?",
                          (accounts._hash_token(token),)).fetchone() is None
    with a.session_transaction() as s:              # a stolen cookie no longer works
        s["auth"] = token
    assert a.get("/api/v1/auth/me").get_json()["authenticated"] is False


def test_changing_the_password_ends_other_sessions():
    a, b = browser(), browser()
    signup(a)
    b.post("/api/v1/auth/login", json={"username": "ada", "password": PASSWORD})
    assert a.post("/api/v1/auth/password", json={"current_password": "wrong", "new_password": "x" * 12}).status_code == 401
    assert a.post("/api/v1/auth/password", json={"current_password": PASSWORD,
                                                 "new_password": "a new long passphrase"}).status_code == 200
    assert a.get("/api/v1/auth/me").get_json()["authenticated"] is True
    assert b.get("/api/v1/auth/me").get_json()["authenticated"] is False


def test_a_recovery_code_resets_the_password_once():
    codes = signup(browser()).get_json()["recovery_codes"]
    b = browser()
    bad = b.post("/api/v1/auth/recover", json={"username": "ada", "recovery_code": "0000-0000-0000",
                                               "new_password": "a brand new phrase"})
    assert bad.status_code == 401
    good = b.post("/api/v1/auth/recover", json={"username": "ada", "recovery_code": codes[0],
                                                "new_password": "a brand new phrase"})
    assert good.status_code == 200 and good.get_json()["recovery_codes_left"] == accounts.RECOVERY_CODES - 1
    again = browser().post("/api/v1/auth/recover", json={"username": "ada", "recovery_code": codes[0],
                                                         "new_password": "another new phrase"})
    assert again.status_code == 401
    assert browser().post("/api/v1/auth/login", json={"username": "ada",
                                                      "password": "a brand new phrase"}).status_code == 200


# ------------------------------------------------------------
# PROFILE
# ------------------------------------------------------------

def test_the_profile_can_be_edited_within_limits():
    a = browser()
    signup(a)
    ok = a.put("/api/v1/auth/profile", json={"display_name": "  Ada   Lovelace ", "avatar": "sky",
                                             "timezone": "Asia/Kolkata"}).get_json()
    assert ok["user"] == {**ok["user"], "display_name": "Ada Lovelace", "avatar": "sky", "timezone": "Asia/Kolkata"}
    assert a.put("/api/v1/auth/profile", json={"timezone": "Mars/Olympus"}).status_code == 400
    assert a.put("/api/v1/auth/profile", json={"avatar": "<script>"}).status_code == 400
    assert a.put("/api/v1/auth/profile", json={"display_name": ""}).status_code == 400
    assert browser().put("/api/v1/auth/profile", json={"display_name": "Eve"}).status_code == 401


# ------------------------------------------------------------
# MOVING DATA INTO AN ACCOUNT
# ------------------------------------------------------------

def test_a_guest_brings_its_learning_into_a_new_account():
    a = browser()
    guest = learner_of(a)
    study_as(guest)
    me = signup(a).get_json()
    assert me["import"]["guest"]["summary"]["lessons_completed"] == 1
    reply = a.post("/api/v1/auth/import", json={"sources": ["guest"]})
    assert reply.status_code == 200
    view = a.get(f"/api/v1/courses/{COURSE}/progress").get_json()
    assert view["enrolled"] and view["progress"]["lessons_completed"] == 1
    assert accounts.data_summary(guest)["has_data"] is False
    assert "guest" not in a.get("/api/v1/auth/me").get_json()["import"]


def test_nothing_moves_unless_asked():
    a = browser()
    guest = learner_of(a)
    study_as(guest)
    signup(a)
    assert a.get(f"/api/v1/courses/{COURSE}/progress").get_json()["enrolled"] is False
    assert accounts.data_summary(guest)["lessons_completed"] == 1


def test_the_same_course_in_both_needs_confirmation_and_keeps_the_best():
    a = browser()
    study_as(learner_of(a))                          # the guest completed lesson 1
    signup(a)
    a.post(f"/api/v1/courses/{COURSE}/enroll")      # the account is enrolled, nothing completed
    first = a.post("/api/v1/auth/import", json={"sources": ["guest"]})
    assert first.status_code == 409 and first.get_json()["conflicts"] == [COURSE]
    assert a.post("/api/v1/auth/import", json={"sources": ["guest"], "confirm": True}).status_code == 200
    view = a.get(f"/api/v1/courses/{COURSE}/progress").get_json()
    assert view["progress"]["lessons_completed"] == 1
    with store.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM enrollments").fetchone()[0] == 1


def test_the_pre_account_data_is_claimed_once():
    legacy = lesson_answer()                         # saved before accounts: the local learner
    a, b = browser(), browser()
    me = signup(a).get_json()
    assert me["import"]["local"]["summary"]["answers"] == 1
    a.post("/api/v1/auth/import", json={"sources": ["local"]})
    assert a.get(f"/history/{legacy}").status_code == 200
    me_b = signup(b, "grace", display_name="Grace").get_json()
    assert "local" not in me_b["import"]
    assert b.get(f"/history/{legacy}").status_code == 404


def test_imported_quiz_results_rebuild_mastery_from_evidence():
    a = browser()
    guest = learner_of(a)
    store.add_assessment(guest, "path:x:loops", 2, 10, kind="assessment", ref="g1")
    signup(a)
    a.post("/api/v1/auth/import", json={"sources": ["guest"]})
    account = learner_of(a)
    assert [r["student_id"] for r in store.assessments(account)] == [account]
    assert store.assessments(guest) == []


# ------------------------------------------------------------
# AUTHORIZATION AND REQUESTS FROM OTHER SITES
# ------------------------------------------------------------

def test_another_learners_ps4_data_is_refused():
    a, b = browser(), browser()
    signup(a)
    victim = learner_of(a)
    assert b.get(f"/api/v1/students/{victim}/mastery").status_code == 403
    assert b.put(f"/api/v1/students/{victim}", json={"level": "advanced"}).status_code == 403
    assert b.post("/api/v1/recommend", json={"student_id": victim}).status_code == 403
    assert b.get(f"/api/v1/students/{config.LOCAL_STUDENT_ID}/mastery").status_code == 403
    assert a.get(f"/api/v1/students/{victim}/mastery").status_code == 200
    assert b.get("/api/v1/students/demo-weak/mastery").status_code == 200        # demo learners stay open
    listed = [s["student_id"] for s in b.get("/api/v1/students").get_json()["students"]]
    assert victim not in listed


def test_a_cross_site_request_with_the_session_cookie_is_refused():
    a = browser()
    signup(a)
    foreign = a.post("/api/v1/auth/logout", headers={"Origin": "https://evil.example"})
    assert foreign.status_code == 403
    assert a.get("/api/v1/auth/me").get_json()["authenticated"] is True
    same = a.post("/api/v1/auth/logout", headers={"Origin": "http://localhost"})
    assert same.status_code == 200


def test_the_public_api_without_a_cookie_still_works_from_other_sites():
    reply = app_module.app.test_client(use_cookies=False).post(
        "/api/v1/verify", json={"response_text": ""}, headers={"Origin": "https://partner.example"})
    assert reply.status_code == 400                  # validated, not refused as cross-site


def test_the_signing_key_is_generated_once_and_kept(tmp_path, monkeypatch):
    monkeypatch.delenv("NEXORA_SECRET_KEY", raising=False)
    monkeypatch.setenv("NEXORA_SECRET_KEY_FILE", str(tmp_path / "secret.key"))
    first = accounts.secret_key()
    assert len(first) >= 32 and accounts.secret_key() == first


def test_the_profile_shows_only_the_learners_own_records():
    a, b = browser(), browser()
    signup(a)
    study_as(learner_of(a))
    mine = a.get("/api/v1/me/profile").get_json()
    assert mine["user"]["display_name"] == "Ada" and mine["has_learning"]
    assert mine["courses"]["in_progress"][0]["course_id"] == COURSE
    assert mine["activity"][0]["kind"] == "lesson"
    assert mine["next_action"]["kind"] == "course"
    theirs = b.get("/api/v1/me/profile").get_json()
    assert theirs["kind"] == "guest" and theirs["has_learning"] is False
    assert theirs["courses"] == {"in_progress": [], "completed": []} and theirs["activity"] == []


def test_only_the_learner_who_started_a_generation_can_stop_it():
    import cancellation
    with identity.acting_as("guest-" + "a" * 32):
        token = cancellation.CancelToken()
        job = cancellation.register(token)
    with identity.acting_as("guest-" + "b" * 32):
        assert cancellation.cancel(job) is False
    assert not token.cancelled
    with identity.acting_as("guest-" + "a" * 32):
        assert cancellation.cancel(job) is True
    assert token.cancelled
    cancellation.release(job)
