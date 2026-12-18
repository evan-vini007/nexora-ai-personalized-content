"""Phase 8 of the platform: learning streaks (local days, qualifying
activity only, recalculated from records) and badges awarded from
verified records, once, with the date their requirement was met.
"""

import json
import os
import shutil
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest

import accounts
import achievements as ach
import app as app_module
import config
import courses
import learner_store as store
import learning
import progress

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ME = "local-learner"
COURSE = "object-oriented-programming"
NOW = datetime(2026, 10, 11, 9, 0, tzinfo=timezone.utc)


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
    yield
    courses._sync.pop("key", None)


def stamp(days_ago, hour=10):
    return (NOW - timedelta(days=days_ago)).replace(hour=hour).isoformat(timespec="seconds")


def lessons():
    return [(m["id"], l["id"]) for m in courses.get_course(COURSE)["modules_detail"] for l in m["lessons"]]


def complete_lesson(index, when):
    module_id, lesson_id = lessons()[index]
    with store.connect() as db:
        db.execute("INSERT OR REPLACE INTO lesson_progress (learner_id, course_id, module_id, lesson_id, status, "
                   "interaction_id, started_at, completed_at) VALUES (?, ?, ?, ?, 'completed', ?, ?, ?)",
                   (ME, COURSE, module_id, lesson_id, uuid.uuid4().hex, when, when))


def submit_quiz(when, correct=4, total=5, extra=None):
    quiz = {"id": uuid.uuid4().hex, "created_at": when, "interaction_id": None, "level": "beginner",
            "topic_key": "java", "topic": "Java", "questions": [], **(extra or {})}
    learning.save_quiz(quiz)
    learning.save_attempt(quiz, {"submitted_at": when, "correct": correct, "total": total})
    return quiz["id"]


def events():
    return ach.sync(ME, "UTC")


# ------------------------------------------------------------
# STREAK RULES
# ------------------------------------------------------------

def d(days_ago):
    return NOW.date() - timedelta(days=days_ago)


def test_a_streak_counts_consecutive_days_up_to_today():
    info = ach.streak([d(0), d(1), d(2), d(5), d(6)], NOW.date())
    assert info["current"] == 3 and info["longest"] == 3 and info["active_today"] and not info["at_risk"]


def test_yesterday_keeps_the_streak_alive_until_today_ends():
    info = ach.streak([d(1), d(2)], NOW.date())
    assert info["current"] == 2 and info["at_risk"] and not info["active_today"]


def test_a_missed_day_breaks_the_streak_but_not_the_longest():
    info = ach.streak([d(2), d(3), d(4), d(5)], NOW.date())
    assert info["current"] == 0 and info["longest"] == 4


def test_several_activities_on_one_day_count_once():
    assert ach.streak([d(0), d(0), d(0)], NOW.date())["current"] == 1


# ------------------------------------------------------------
# LOCAL DAYS AND TIME ZONES
# ------------------------------------------------------------

def test_the_local_date_follows_the_time_zone():
    late = "2026-10-10T20:00:00+00:00"
    assert ach.local_date(late, "UTC") == "2026-10-10"
    assert ach.local_date(late, "Asia/Kolkata") == "2026-10-11"          # 01:30 the next day
    assert ach.local_date(late, "America/Los_Angeles") == "2026-10-10"


def test_a_later_time_zone_change_does_not_move_old_days():
    complete_lesson(0, "2026-10-10T20:00:00+00:00")
    first = ach.sync(ME, "Asia/Kolkata")
    again = ach.sync(ME, "America/Los_Angeles")
    assert first[0]["local_date"] == again[0]["local_date"] == "2026-10-11"


def test_the_browser_time_zone_is_kept_and_an_invalid_one_ignored():
    assert ach.timezone_of(ME, "Europe/Berlin") == "Europe/Berlin"
    assert ach.timezone_of(ME, None) == "Europe/Berlin"
    assert ach.timezone_of(ME, "Mars/Olympus") == "Europe/Berlin"
    assert ach.timezone_of("guest-" + "1" * 32, None) == "UTC"


# ------------------------------------------------------------
# QUALIFYING ACTIVITY, COUNTED ONCE, FROM THE RECORDS
# ------------------------------------------------------------

def test_asking_questions_does_not_count():
    body = {"status": "success", "topic": "What is Java?", "preferences": {"level": "beginner"},
            "content": {"content": "Java is a language."}}
    app_module.save_interaction(body)
    assert events() == []


def test_lessons_quizzes_and_assessments_count_and_once_each():
    complete_lesson(0, stamp(0))
    submit_quiz(stamp(0, 11))
    progress.enroll(ME, COURSE)
    progress.record_attempt(ME, COURSE, "module", 5, 6, module_id=lessons()[0][0], ref="r1", submitted_at=stamp(0, 12))
    first = events()
    assert sorted(e["kind"] for e in first) == ["assessment", "lesson", "practice"]
    assert len(events()) == 3                                   # synced again: nothing doubled


def test_a_course_assessment_quiz_is_not_also_counted_as_practice():
    submit_quiz(stamp(0), extra={"course_id": COURSE, "assessment_kind": "module"})
    assert events() == []


def test_deleted_and_restored_records_are_recalculated():
    submit_quiz(stamp(1))
    assert len(events()) == 1
    learning.reset()
    assert events() == []
    submit_quiz(stamp(1))
    assert len(events()) == 1


# ------------------------------------------------------------
# BADGES
# ------------------------------------------------------------

def badge(board, badge_id):
    return next(b for b in board["badges"] if b["id"] == badge_id)


def test_first_steps_is_awarded_once_with_the_date_of_the_lesson():
    complete_lesson(0, stamp(3))
    board = ach.dashboard(ME, "UTC", at=NOW)
    first = badge(board, "first-steps")
    assert first["earned"] and first["awarded_at"] == stamp(3)
    ach.dashboard(ME, "UTC", at=NOW)
    with ach.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM badges_awarded WHERE badge_id = 'first-steps'").fetchone()[0] == 1


def test_locked_badges_say_how_far_along_the_learner_is():
    complete_lesson(0, stamp(0))
    complete_lesson(1, stamp(0))
    explorer = badge(ach.dashboard(ME, "UTC", at=NOW), "learning-explorer")
    assert not explorer["earned"] and explorer["progress"] == {"have": 2, "need": 10}
    assert "10 lessons" in explorer["description"]


def test_a_perfect_quiz_earns_perfect_score_and_an_imperfect_one_does_not():
    submit_quiz(stamp(0), correct=4, total=5)
    assert not badge(ach.dashboard(ME, "UTC", at=NOW), "perfect-score")["earned"]
    submit_quiz(stamp(0, 11), correct=5, total=5)
    assert badge(ach.dashboard(ME, "UTC", at=NOW), "perfect-score")["earned"]


def test_streak_badges_follow_consecutive_days_and_carry_the_day_reached():
    for days_ago in (4, 3, 2):
        complete_lesson(4 - days_ago, stamp(days_ago))
    board = ach.dashboard(ME, "UTC", at=NOW)
    assert board["streak"]["current"] == 0 and board["streak"]["longest"] == 3      # yesterday was missed
    streak3 = badge(board, "streak-3")
    assert streak3["earned"] and streak3["awarded_at"] == stamp(2)
    assert not badge(board, "streak-7")["earned"]
    assert [m["reached"] for m in board["milestones"]] == [True, False, False, False, False]


def test_module_master_needs_a_passed_module_assessment():
    progress.enroll(ME, COURSE)
    progress.record_attempt(ME, COURSE, "module", 2, 6, module_id=lessons()[0][0], ref="fail", submitted_at=stamp(1))
    assert not badge(ach.dashboard(ME, "UTC", at=NOW), "module-master")["earned"]
    progress.record_attempt(ME, COURSE, "module", 6, 6, module_id=lessons()[0][0], ref="pass", submitted_at=stamp(0))
    board = ach.dashboard(ME, "UTC", at=NOW)
    assert badge(board, "module-master")["earned"] and badge(board, "perfect-score")["earned"]


def test_badge_rules_are_checked():
    data = json.load(open(ach.RULES_PATH, encoding="utf-8"))
    assert {b["rule"]["metric"] for b in data["badges"]} <= set(ach.METRICS)
    assert len({b["id"] for b in data["badges"]}) == len(data["badges"])


# ------------------------------------------------------------
# THE DASHBOARD AND THE API
# ------------------------------------------------------------

def test_the_dashboard_calendar_goal_and_feedback():
    complete_lesson(0, stamp(1))
    board = ach.dashboard(ME, "UTC", at=NOW)
    assert board["calendar"][-1]["date"] == NOW.date().isoformat()
    assert date.fromisoformat(board["calendar"][0]["date"]).weekday() == 0
    assert next(c for c in board["calendar"] if c["date"] == d(1).isoformat())["count"] == 1
    assert board["goal"]["met"] is False and board["streak"]["at_risk"]
    assert "continues if you complete" in board["streak"]["feedback"]
    complete_lesson(1, stamp(0))
    board = ach.dashboard(ME, "UTC", at=NOW)
    assert board["goal"]["met"] and board["streak"]["current"] == 2 and "Today counts" in board["streak"]["feedback"]


def test_streak_and_achievement_routes():
    client = app_module.app.test_client()
    body = client.get("/api/v1/me/streak?tz=Asia/Kolkata").get_json()
    assert body["timezone"] == "Asia/Kolkata" and body["current"] == 0
    board = client.get("/api/v1/me/achievements").get_json()
    assert board["timezone"] == "Asia/Kolkata" and len(board["badges"]) == len(ach.rules()["badges"])
    assert "does not count" in board["rules"]["not_counted"]
    profile = client.get("/api/v1/me/profile").get_json()
    assert profile["achievements"]["badges"] == [] and profile["achievements"]["streak"]["current"] == 0


def test_a_merge_keeps_the_earlier_award():
    complete_lesson(0, stamp(5))
    ach.dashboard(ME, "UTC", at=NOW)
    with ach.connect() as db:
        db.execute("INSERT INTO badges_awarded VALUES ('user-7', 'first-steps', ?, 'x')", (stamp(1),))
    accounts.merge(ME, "user-7")
    with ach.connect() as db:
        row = db.execute("SELECT awarded_at FROM badges_awarded WHERE learner_id = 'user-7' "
                         "AND badge_id = 'first-steps'").fetchone()
        assert row[0] == stamp(5)
        assert db.execute("SELECT COUNT(*) FROM badges_awarded WHERE learner_id = ?", (ME,)).fetchone()[0] == 0
