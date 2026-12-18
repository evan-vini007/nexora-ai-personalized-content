"""Stabilisation audit, Phase 5 (courses, progress, accounts, streaks,
badges, certificates): faults found by the audit, each with its test.
"""

import os
import shutil
from datetime import date

import pytest

import achievements as ach
import app as app_module
import config
import courses
import progress

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COURSE = "object-oriented-programming"
TEXT = "A class is a blueprint; an object is an instance of a class with its own state. " * 4


@pytest.fixture()
def fresh(tmp_path, monkeypatch):
    folder = tmp_path / "courses"
    shutil.copytree(os.path.join(ROOT, "data", "courses"), folder)
    monkeypatch.setattr(config, "COURSES_DIR", str(folder))
    monkeypatch.setattr(config, "COURSES_PATH", str(tmp_path / "courses.db"))
    monkeypatch.setattr(config, "LEARNERS_PATH", str(tmp_path / "learners.db"))
    monkeypatch.setattr(config, "HISTORY_PATH", str(tmp_path / "history.db"))
    courses._sync.pop("key", None)
    courses.ensure_synced()
    yield app_module.app.test_client()
    courses._sync.pop("key", None)


def answer(topic):
    return app_module.save_interaction({"status": "success", "topic": topic, "preferences": {"level": "beginner"},
                                        "understanding": {"subject": "oop"},
                                        "content": {"content": TEXT}})["interaction_id"]


# ------------------------------------------------------------
# A LESSON IS LINKED ONLY TO ITS OWN ANSWER
# ------------------------------------------------------------

def test_an_answer_to_another_question_cannot_complete_a_lesson(fresh):
    module = courses.get_course(COURSE)["modules_detail"][0]
    lesson = module["lessons"][0]
    base = f"/api/v1/courses/{COURSE}"
    fresh.post(f"{base}/enroll")
    other = answer("What is 2 + 2?")
    reply = fresh.post(f"{base}/lessons/{module['id']}/{lesson['id']}/start", json={"interaction_id": other})
    assert reply.status_code == 422 and reply.get_json()["reason"] == "other_question"
    assert fresh.post(f"{base}/lessons/{module['id']}/{lesson['id']}/complete").status_code == 409

    # the lesson's own question, spacing and case aside, is accepted
    own = answer("  " + lesson["question"].upper().replace(" ", "  ") + " ")
    assert fresh.post(f"{base}/lessons/{module['id']}/{lesson['id']}/start",
                      json={"interaction_id": own}).status_code == 200
    done = fresh.post(f"{base}/lessons/{module['id']}/{lesson['id']}/complete").get_json()
    assert done["progress"]["lessons_completed"] == 1


# ------------------------------------------------------------
# STREAKS AFTER A TIME-ZONE CHANGE
# ------------------------------------------------------------

def test_a_day_recorded_further_east_counts_as_today():
    # active 14-16 December in Tokyo, then the learner moves to Los Angeles,
    # where it is still the 15th: the streak must not drop to 0
    days = [date(2026, 12, 14), date(2026, 12, 15), date(2026, 12, 16)]
    info = ach.streak(days, date(2026, 12, 15))
    assert info["current"] == 2 and info["active_today"] and not info["at_risk"]
    assert info["longest"] == 3


def test_a_future_day_does_not_hide_a_broken_streak():
    days = [date(2026, 12, 10), date(2026, 12, 16)]
    info = ach.streak(days, date(2026, 12, 15))
    assert info["current"] == 1 and info["longest"] == 1
