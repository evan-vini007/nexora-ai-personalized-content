"""Phase 9 of the platform: course certificates. Issued by the server
only for a completed course and a registered learner, once; a PDF with
the name, course, date, id and a QR code; a public verification page
that shows the name, course and date and nothing else.
"""

import copy
import os
import re
import shutil
import uuid

import pytest

import accounts
import achievements
import app as app_module
import certificates
import config
import courses
import identity
import learner_store as store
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
    monkeypatch.setattr(config, "PUBLIC_URL", None)
    courses._sync.pop("key", None)
    courses.ensure_synced()
    accounts._failures.clear()
    yield
    courses._sync.pop("key", None)


def browser():
    return app_module.app.test_client()


def signup(client, username="ada", display_name="Ada Lovelace", **extra):
    reply = client.post("/api/v1/auth/signup", json={"username": username, "password": PASSWORD,
                                                     "display_name": display_name, **extra})
    assert reply.status_code in (200, 201), reply.get_json()
    return client


def learner_of(client):
    me = client.get("/api/v1/auth/me").get_json()
    if me["authenticated"]:
        with accounts.connect() as db:
            row = db.execute("SELECT user_id FROM users WHERE username = ?", (me["user"]["username"],)).fetchone()
        return accounts.learner_of(row[0])
    with client.session_transaction() as s:
        return s["guest"]


def complete_course(learner, course_id=COURSE, final_at="2026-10-11T09:00:00+00:00", final=True):
    """Every lesson completed and every module assessment passed (records, as the engines write them)."""

    progress.enroll(learner, course_id)
    course = courses.get_course(course_id)
    with store.connect() as db:
        for module in course["modules_detail"]:
            for lesson in module["lessons"]:
                db.execute("INSERT OR REPLACE INTO lesson_progress (learner_id, course_id, module_id, lesson_id, "
                           "status, interaction_id, started_at, completed_at) VALUES (?, ?, ?, ?, 'completed', ?, ?, ?)",
                           (learner, course_id, module["id"], lesson["id"], uuid.uuid4().hex,
                            "2026-10-01T09:00:00+00:00", "2026-10-01T09:00:00+00:00"))
    for module in course["modules_detail"]:
        progress.record_attempt(learner, course_id, "module", 6, 6, module_id=module["id"], ref=uuid.uuid4().hex,
                                submitted_at="2026-10-02T09:00:00+00:00")
    if final:
        progress.record_attempt(learner, course_id, "final", 15, 15, ref=uuid.uuid4().hex, submitted_at=final_at)


def url(course_id=COURSE):
    return f"/api/v1/courses/{course_id}/certificate"


# ------------------------------------------------------------
# ELIGIBILITY
# ------------------------------------------------------------

def test_an_unfinished_course_gives_no_certificate():
    a = signup(browser())
    complete_course(learner_of(a), final=False)
    assert a.get(url()).get_json()["state"] == "not_completed"
    reply = a.post(url())
    assert reply.status_code == 409 and reply.get_json()["reason"] == "not_completed"
    with certificates.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM certificates").fetchone()[0] == 0


def test_a_failed_final_assessment_gives_no_certificate():
    a = signup(browser())
    me = learner_of(a)
    complete_course(me, final=False)
    progress.record_attempt(me, COURSE, "final", 3, 15, ref="low")
    assert a.post(url()).status_code == 409


def test_a_guest_who_completed_is_asked_to_sign_up():
    g = browser()
    g.get("/api/v1/auth/me")
    complete_course(learner_of(g))
    state = g.get(url()).get_json()
    assert state["state"] == "needs_account" and "Sign up" in state["reason"]
    reply = g.post(url())
    assert reply.status_code == 403 and reply.get_json()["reason"] == "needs_account"


def test_a_completed_course_is_certified_once():
    a = signup(browser())
    complete_course(learner_of(a))
    state = a.get(url()).get_json()
    assert state["state"] == "ready" and state["name"] == "Ada Lovelace" and state["completed_on"] == "2026-10-11"
    first = a.post(url())
    assert first.status_code == 201
    cert = first.get_json()["certificate"]
    assert re.fullmatch(r"NXC-[0-9A-Z]{4}-[0-9A-Z]{4}-[0-9A-Z]{4}", cert["certificate_id"])
    again = a.post(url())
    assert again.status_code == 200 and again.get_json()["certificate"]["certificate_id"] == cert["certificate_id"]
    assert a.get(url()).get_json()["state"] == "issued"
    with certificates.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM certificates").fetchone()[0] == 1


def test_a_course_without_a_certificate_offers_none(monkeypatch):
    real = courses.get_course

    def no_certificate(course_id):
        course = copy.deepcopy(real(course_id))
        if course:
            course["rules"]["certificate"]["available"] = False
        return course

    monkeypatch.setattr(courses, "get_course", no_certificate)
    a = signup(browser())
    complete_course(learner_of(a))
    assert a.get(url()).get_json()["state"] == "not_offered"
    assert a.post(url()).status_code == 409


def test_an_unknown_course_is_404():
    a = signup(browser())
    assert a.get(url("no-such-course")).status_code == 404
    assert a.post(url("no-such-course")).status_code == 404


# ------------------------------------------------------------
# WHAT THE CERTIFICATE SAYS
# ------------------------------------------------------------

def test_the_date_is_the_completion_day_in_the_learners_time_zone():
    a = signup(browser(), timezone="Asia/Kolkata")
    complete_course(learner_of(a), final_at="2026-10-10T20:00:00+00:00")       # 01:30 on the 11th in India
    assert a.post(url()).get_json()["certificate"]["completed_on"] == "2026-10-11"


def test_the_name_is_frozen_when_issued():
    a = signup(browser())
    complete_course(learner_of(a))
    cert_id = a.post(url()).get_json()["certificate"]["certificate_id"]
    assert a.put("/api/v1/auth/profile", json={"display_name": "Augusta Ada King"}).status_code == 200
    assert browser().get(f"/api/v1/certificates/{cert_id}").get_json()["name"] == "Ada Lovelace"


def test_the_pdf_is_for_its_owner_only():
    a = signup(browser())
    complete_course(learner_of(a))
    cert = a.post(url()).get_json()["certificate"]
    reply = a.get(cert["pdf_url"])
    assert reply.status_code == 200 and reply.mimetype == "application/pdf" and reply.data.startswith(b"%PDF")
    assert cert["certificate_id"] in reply.headers["Content-Disposition"]
    assert signup(browser(), "bob", "Bob").get(cert["pdf_url"]).status_code == 404
    assert browser().get(cert["pdf_url"]).status_code == 404                      # a guest


def test_the_pdf_carries_the_verification_address(monkeypatch):
    cert = {"certificate_id": "NXC-7K2D-9QFM-3XHT", "learner_name": "Ada", "course_title": "Java Programming",
            "completed_on": "2026-10-11"}
    assert certificates.verify_url(cert["certificate_id"], "http://localhost:5000/") == \
        "http://localhost:5000/verify/NXC-7K2D-9QFM-3XHT"
    monkeypatch.setattr(config, "PUBLIC_URL", "https://learn.example.org/")
    assert certificates.verify_url(cert["certificate_id"], "http://localhost:5000/") == \
        "https://learn.example.org/verify/NXC-7K2D-9QFM-3XHT"
    assert certificates.pdf(cert, "http://localhost:5000/").startswith(b"%PDF")


def test_names_in_other_scripts_get_a_font_that_has_their_letters():
    regular, bold = certificates.fonts()
    if bold == "Helvetica-Bold":
        pytest.skip("no Unicode font on this computer")
    assert certificates.name_font("Zoë Ångström", bold) == bold
    chosen = certificates.name_font("李小龍", bold)
    assert certificates._covered(chosen, "李小龍") >= certificates._covered(bold, "李小龍")


def test_ids_are_random_and_typed_ids_are_understood():
    ids = {certificates.new_id() for _ in range(2000)}
    assert len(ids) == 2000 and all(certificates.ID_PATTERN.match(i) for i in ids)
    assert certificates.normalise_id(" nxc 7k2d-9qfm 3xht ") == "NXC-7K2D-9QFM-3XHT"
    assert certificates.normalise_id("NXC-7K2D-9QFM-3XHO") == "NXC-7K2D-9QFM-3XH0"        # O read as zero
    assert certificates.normalise_id("NXC-1234") is None and certificates.normalise_id("") is None


# ------------------------------------------------------------
# PUBLIC VERIFICATION
# ------------------------------------------------------------

def issued(display_name="Ada Lovelace"):
    a = signup(browser(), "countess_l1", display_name=display_name)
    complete_course(learner_of(a))
    return a.post(url()).get_json()["certificate"]


def test_verification_shows_only_name_course_and_date():
    cert = issued()
    body = browser().get(f"/api/v1/certificates/{cert['certificate_id'].lower()}").get_json()
    assert body == {"valid": True, "certificate_id": cert["certificate_id"], "name": "Ada Lovelace",
                    "course": courses.get_course(COURSE)["title"], "completed_on": "2026-10-11"}
    missing = browser().get("/api/v1/certificates/NXC-0000-0000-0000")
    assert missing.status_code == 404 and missing.get_json()["valid"] is False


def test_the_verification_page():
    cert = issued()
    page = browser().get(cert["verify_path"])
    html = page.get_data(as_text=True)
    assert page.status_code == 200 and "This certificate is valid" in html
    assert "Ada Lovelace" in html and courses.get_course(COURSE)["title"] in html and "11 October 2026" in html
    assert "countess_l1" not in html and "user-" not in html                      # nothing else of the learner
    lower = browser().get(cert["verify_path"].lower())
    assert lower.status_code == 302 and lower.headers["Location"].endswith(cert["certificate_id"])
    typed = browser().get(f"/verify?id={cert['certificate_id'].replace('-', ' ')}")
    assert typed.status_code == 302 and typed.headers["Location"].endswith(cert["certificate_id"])
    assert browser().get("/verify/NXC-0000-0000-0000").status_code == 404
    assert browser().get("/verify?id=hello").status_code == 404
    assert "Verify a certificate" in browser().get("/verify").get_data(as_text=True)


def test_the_verification_page_escapes_the_name():
    cert = issued(display_name="<script>alert(1)</script>")
    html = browser().get(cert["verify_path"]).get_data(as_text=True)
    assert "<script>alert(1)</script>" not in html and "&lt;script&gt;" in html


# ------------------------------------------------------------
# THE LEARNER'S CERTIFICATES
# ------------------------------------------------------------

def test_my_certificates_and_the_profile():
    a = signup(browser())
    me = learner_of(a)
    complete_course(me)
    listing = a.get("/api/v1/me/certificates").get_json()
    assert listing["certificates"] == [] and listing["ready"][0]["course_id"] == COURSE and listing["can_receive"]
    cert = a.post(url()).get_json()["certificate"]
    listing = a.get("/api/v1/me/certificates").get_json()
    assert [c["certificate_id"] for c in listing["certificates"]] == [cert["certificate_id"]] and listing["ready"] == []
    profile = a.get("/api/v1/me/profile").get_json()
    assert profile["certificates"][0]["certificate_id"] == cert["certificate_id"]
    assert signup(browser(), "bob", "Bob").get("/api/v1/me/profile").get_json()["certificates"] == []


def test_a_guest_who_signs_up_brings_the_completion_and_gets_the_certificate():
    g = browser()
    g.get("/api/v1/auth/me")
    guest = learner_of(g)
    complete_course(guest)
    assert g.get(url()).get_json()["state"] == "needs_account"
    signup(g)
    me = learner_of(g)
    accounts.merge(guest, me)
    with identity.acting_as(me):
        assert g.get(url()).get_json()["state"] == "ready"
    assert g.post(url()).status_code == 201


def test_issuing_counts_nothing_toward_the_streak():
    a = signup(browser())
    me = learner_of(a)
    complete_course(me)
    before = len(achievements.sync(me, "UTC"))
    a.post(url())
    assert len(achievements.sync(me, "UTC")) == before
