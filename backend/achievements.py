# ============================================================
# NEXORA - LEARNING STREAKS AND ACHIEVEMENTS
# ============================================================
#
# QUALIFYING ACTIVITY (and nothing else: opening pages, clicking, asking
# questions or generating answers never counts)
#
#   lesson       a course lesson completed (after its AI lesson was
#                generated and studied: progress.complete_lesson)
#   practice     a quiz submitted with every question answered (an answer's
#                quiz, a lesson quiz, a combined quiz, a path assessment)
#   assessment   a module or final course assessment submitted
#
# Every activity comes from a stored record, so the activity log is
# rebuilt from those records (sync): a record counted twice is impossible
# (one event per record, keyed by the record), a restored or merged record
# reappears, a deleted one disappears.
#
# LOCAL DAYS. Each event keeps the local calendar date it had when it was
# first seen, in the learner's time zone of that moment (an account's own
# time zone, otherwise the browser's, otherwise UTC). Changing time zone
# later does not move old days. A day counts once however many activities
# it has.
#
# STREAKS. The current streak is the run of consecutive active days that
# ends today, or yesterday while today is still open; a missed day breaks
# it (there is no streak freeze). The longest is the longest such run ever.
#
# BADGES (data/achievements.json): each has one rule, "metric at least N",
# over verified records only. A badge is awarded once (stored with the date
# its requirement was met) and kept.

import json
import os
import threading
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import config
import courses
import identity
import learner_store as store
import learning

RULES_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "achievements.json")
CALENDAR_WEEKS = 26
RECENT = 12

SCHEMA = """
CREATE TABLE IF NOT EXISTS activity_events (
    learner_id TEXT NOT NULL, ref TEXT NOT NULL, kind TEXT NOT NULL, title TEXT,
    occurred_at TEXT NOT NULL, local_date TEXT NOT NULL, timezone TEXT NOT NULL,
    PRIMARY KEY (learner_id, ref)
);
CREATE INDEX IF NOT EXISTS activity_events_day ON activity_events (learner_id, local_date);
CREATE TABLE IF NOT EXISTS badges_awarded (
    learner_id TEXT NOT NULL, badge_id TEXT NOT NULL, awarded_at TEXT NOT NULL, evidence TEXT,
    PRIMARY KEY (learner_id, badge_id)
);
CREATE TABLE IF NOT EXISTS learner_settings (
    learner_id TEXT PRIMARY KEY, timezone TEXT, updated_at TEXT NOT NULL
);
"""

_ready, _ready_lock = set(), threading.Lock()
_rules = {"mtime": None, "data": None}


@contextmanager
def connect():
    """A learner-store connection with the activity and badge tables in place."""

    with store.connect() as db:
        if config.LEARNERS_PATH not in _ready:
            with _ready_lock:
                db.executescript(SCHEMA)
                _ready.add(config.LEARNERS_PATH)
        yield db


def rules():
    """The configured goal, milestones and badges (reloaded when the file changes)."""

    mtime = os.path.getmtime(RULES_PATH)
    if _rules["mtime"] != mtime:
        with open(RULES_PATH, encoding="utf-8") as handle:
            data = json.load(handle)
        for badge in data["badges"]:
            if badge["rule"]["metric"] not in METRICS or int(badge["rule"]["at_least"]) < 1:
                raise ValueError(f"badge {badge['id']}: unknown metric or threshold")
        _rules.update(mtime=mtime, data=data)
    return _rules["data"]


# ------------------------------------------------------------
# TIME ZONE
# ------------------------------------------------------------

def valid_timezone(name):
    try:
        ZoneInfo(str(name))
        return str(name)
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        return None


def timezone_of(learner, browser=None):
    """The learner's IANA time zone: the account's, else the one saved from the browser, else UTC."""

    browser = valid_timezone(browser) if browser else None
    if learner.startswith("user-"):
        with store.connect() as db:
            try:
                row = db.execute("SELECT timezone FROM users WHERE user_id = ?", (learner[5:],)).fetchone()
            except Exception:  # noqa: BLE001 - no account tables yet
                row = None
        if row and valid_timezone(row["timezone"]):
            return row["timezone"]
    with connect() as db:
        row = db.execute("SELECT timezone FROM learner_settings WHERE learner_id = ?", (learner,)).fetchone()
        saved = row["timezone"] if row and valid_timezone(row["timezone"]) else None
        if browser and browser != saved:
            db.execute("INSERT INTO learner_settings (learner_id, timezone, updated_at) VALUES (?, ?, ?) "
                       "ON CONFLICT (learner_id) DO UPDATE SET timezone = excluded.timezone, "
                       "updated_at = excluded.updated_at", (learner, browser, store.now()))
            saved = browser
    return saved or "UTC"


def _parse(stamp):
    moment = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def local_date(stamp, zone):
    return _parse(stamp).astimezone(ZoneInfo(zone)).date().isoformat()


def today(zone, at=None):
    return (at or datetime.now(timezone.utc)).astimezone(ZoneInfo(zone)).date()


# ------------------------------------------------------------
# ACTIVITY (from the records)
# ------------------------------------------------------------

def _titles():
    titles = {}
    for summary in courses.list_courses():
        course = courses.get_course(summary["id"])
        for module in course["modules_detail"]:
            titles[("module", course["id"], module["id"])] = module["title"]
            for lesson in module["lessons"]:
                titles[("lesson", course["id"], module["id"], lesson["id"])] = lesson["title"]
        titles[("course", course["id"])] = course["title"]
    return titles


def source_activities(learner):
    """{ref: {kind, title, occurred_at, ...}} of every qualifying record of the learner."""

    found = {}
    titles = _titles()
    with store.connect() as db:
        for row in db.execute("SELECT * FROM lesson_progress WHERE learner_id = ? AND status = 'completed' "
                              "AND completed_at IS NOT NULL", (learner,)):
            found[f"lesson:{row['course_id']}/{row['module_id']}/{row['lesson_id']}"] = {
                "kind": "lesson", "occurred_at": row["completed_at"],
                "title": titles.get(("lesson", row["course_id"], row["module_id"], row["lesson_id"]), row["lesson_id"])}
        for row in db.execute("SELECT * FROM course_assessment_attempts WHERE learner_id = ?", (learner,)):
            name = (f"Module assessment · {titles.get(('module', row['course_id'], row['module_id']), row['module_id'])}"
                    if row["kind"] == "module"
                    else f"Final assessment · {titles.get(('course', row['course_id']), row['course_id'])}")
            found[f"course-attempt:{row['attempt_id']}"] = {
                "kind": "assessment", "occurred_at": row["submitted_at"], "title": name,
                "course_id": row["course_id"], "module_id": row["module_id"], "assessment_kind": row["kind"],
                "percent": row["percent"], "passed": bool(row["passed"])}
    with learning._connect() as db:
        rows = db.execute("SELECT a.quiz_id, a.submitted_at, a.correct, a.total, q.quiz FROM quiz_attempts a "
                          "JOIN quizzes q ON q.id = a.quiz_id WHERE a.owner = ?", (learner,)).fetchall()
    for row in rows:
        quiz = learning._loads(row["quiz"], {})
        if quiz.get("course_id"):
            continue                    # a course assessment: counted from its attempt above
        found[f"quiz:{row['quiz_id']}"] = {
            "kind": "practice", "occurred_at": row["submitted_at"],
            "title": quiz.get("assessment_label") or f"Quiz · {quiz.get('topic') or 'an answer'}",
            "correct": row["correct"], "total": row["total"]}
    return found


def sync(learner, zone):
    """The activity log brought in line with the records; returns the events, oldest first."""

    sources = source_activities(learner)
    with connect() as db:
        stored = {r["ref"] for r in db.execute("SELECT ref FROM activity_events WHERE learner_id = ?", (learner,))}
        for ref in stored - set(sources):
            db.execute("DELETE FROM activity_events WHERE learner_id = ? AND ref = ?", (learner, ref))
        for ref in set(sources) - stored:
            item = sources[ref]
            db.execute("INSERT OR IGNORE INTO activity_events (learner_id, ref, kind, title, occurred_at, local_date, "
                       "timezone) VALUES (?, ?, ?, ?, ?, ?, ?)",
                       (learner, ref, item["kind"], item["title"], item["occurred_at"],
                        local_date(item["occurred_at"], zone), zone))
        rows = db.execute("SELECT * FROM activity_events WHERE learner_id = ? ORDER BY occurred_at",
                          (learner,)).fetchall()
    return [{**dict(r), **{k: v for k, v in sources.get(r["ref"], {}).items() if k not in dict(r)}} for r in rows]


# ------------------------------------------------------------
# STREAKS
# ------------------------------------------------------------

def runs(days):
    """[(first day, last day, length)] of consecutive dates (date objects, any order)."""

    ordered = sorted(set(days))
    result = []
    for day in ordered:
        if result and day - result[-1][1] == timedelta(days=1):
            first, _, length = result[-1]
            result[-1] = (first, day, length + 1)
        else:
            result.append((day, day, 1))
    return result


def streak(days, now_day):
    """{current, longest, active_today, at_risk, last_active}."""

    # a day after today (recorded in a time zone further east than the
    # current one) counts as today: the activity has already happened
    days = list(days)
    found = runs(min(day, now_day) for day in days)
    longest = max([r[2] for r in found] + [r[2] for r in runs(days)], default=0)
    current = 0
    if found and found[-1][1] >= now_day - timedelta(days=1):
        current = found[-1][2]
    active_today = bool(found) and found[-1][1] == now_day
    return {"current": current, "longest": longest, "active_today": active_today,
            "at_risk": current > 0 and not active_today,
            "last_active": found[-1][1].isoformat() if found else None}


# ------------------------------------------------------------
# BADGES
# ------------------------------------------------------------

def _streak_timeline(events):
    """Times at which the running streak first reached 1, 2, 3, ... days."""

    first_of_day = {}
    for event in events:
        first_of_day.setdefault(event["local_date"], event["occurred_at"])
    timeline, run, previous = [], 0, None
    for day in sorted(first_of_day):
        current = date.fromisoformat(day)
        run = run + 1 if previous and current - previous == timedelta(days=1) else 1
        previous = current
        if run > len(timeline):
            timeline.append(first_of_day[day])
    return timeline


def metric_timelines(events):
    """{metric: [time the count reached 1, 2, ...]} from the events."""

    lessons = sorted(e["occurred_at"] for e in events if e["kind"] == "lesson")
    quizzes = sorted(e["occurred_at"] for e in events if e["kind"] == "practice")
    perfect = sorted(e["occurred_at"] for e in events
                     if (e["kind"] == "practice" and e.get("total") and e.get("correct") == e.get("total"))
                     or (e["kind"] == "assessment" and e.get("percent") == 100))
    passed_modules, completed = {}, {}
    for e in events:
        if e["kind"] == "assessment" and e.get("passed"):
            key = (e.get("course_id"), e.get("module_id"))
            target = passed_modules if e.get("assessment_kind") == "module" else completed
            target.setdefault(key, e["occurred_at"])
    return {
        "lessons_completed": lessons,
        "quizzes_submitted": quizzes,
        "perfect_scores": perfect,
        "module_assessments_passed": sorted(passed_modules.values()),
        "courses_completed": sorted(completed.values()),
        "longest_streak": _streak_timeline(events),
        "active_days": sorted({e["local_date"] for e in events}),
    }


METRICS = ("lessons_completed", "quizzes_submitted", "perfect_scores", "module_assessments_passed",
           "courses_completed", "longest_streak", "active_days")


def award(learner, events):
    """Badges whose requirement is met are stored once, with the date it was met. Returns {badge_id: row}."""

    timelines = metric_timelines(events)
    with connect() as db:
        for badge in rules()["badges"]:
            need = int(badge["rule"]["at_least"])
            reached = timelines[badge["rule"]["metric"]]
            if len(reached) >= need:
                db.execute("INSERT OR IGNORE INTO badges_awarded (learner_id, badge_id, awarded_at, evidence) "
                           "VALUES (?, ?, ?, ?)", (learner, badge["id"], reached[need - 1],
                                                    f"{badge['rule']['metric']} reached {need}"))
        return {r["badge_id"]: dict(r) for r in db.execute(
            "SELECT * FROM badges_awarded WHERE learner_id = ?", (learner,))}, timelines


# ------------------------------------------------------------
# WHAT THE PAGES SHOW
# ------------------------------------------------------------

def summary(learner=None, browser_tz=None, at=None):
    """The streak chip: {current, longest, active_today, at_risk, timezone}."""

    learner = learner or identity.current()
    zone = timezone_of(learner, browser_tz)
    events = sync(learner, zone)
    info = streak([date.fromisoformat(e["local_date"]) for e in events], today(zone, at))
    award(learner, events)
    return {**info, "timezone": zone}


def dashboard(learner=None, browser_tz=None, at=None):
    """Everything on the Achievements page."""

    learner = learner or identity.current()
    zone = timezone_of(learner, browser_tz)
    events = sync(learner, zone)
    now_day = today(zone, at)
    by_day = {}
    for event in events:
        by_day[event["local_date"]] = by_day.get(event["local_date"], 0) + 1
    info = streak([date.fromisoformat(d) for d in by_day], now_day)
    earned, timelines = award(learner, events)
    config_rules = rules()

    # the calendar: whole weeks (Monday first) ending with this week
    start = now_day - timedelta(days=now_day.weekday()) - timedelta(weeks=CALENDAR_WEEKS - 1)
    calendar = []
    day = start
    while day <= now_day:
        calendar.append({"date": day.isoformat(), "count": by_day.get(day.isoformat(), 0)})
        day += timedelta(days=1)

    goal = config_rules["daily_goal"]
    done_today = by_day.get(now_day.isoformat(), 0)
    badges = []
    for badge in config_rules["badges"]:
        need = int(badge["rule"]["at_least"])
        have = len(timelines[badge["rule"]["metric"]])
        row = earned.get(badge["id"])
        badges.append({"id": badge["id"], "title": badge["title"], "group": badge["group"],
                       "description": badge["description"], "earned": bool(row),
                       "awarded_at": row["awarded_at"] if row else None,
                       "progress": {"have": min(have, need), "need": need}})
    milestones = [{"days": n, "reached": info["longest"] >= n} for n in config_rules["streak_milestones"]]
    next_milestone = next((n for n in config_rules["streak_milestones"] if n > info["current"]), None)
    if info["active_today"]:
        feedback = f"Today counts: your streak is {info['current']} day{'s' if info['current'] != 1 else ''}."
    elif info["current"]:
        feedback = (f"Your {info['current']}-day streak continues if you complete a lesson, a quiz or an "
                    "assessment today.")
    elif info["longest"]:
        feedback = "A missed day ended your streak. Complete a lesson, a quiz or an assessment to start a new one."
    else:
        feedback = "Complete a lesson, a quiz or an assessment to start your streak."
    return {
        "learner_kind": "account" if learner.startswith("user-") else "guest" if learner.startswith("guest-") else "local",
        "timezone": zone, "today": now_day.isoformat(),
        "streak": {**info, "next_milestone": next_milestone, "feedback": feedback},
        "goal": {"text": goal["text"], "target": goal["activities"], "done": min(done_today, goal["activities"]),
                 "met": done_today >= goal["activities"]},
        "calendar": calendar,
        "active_days": len(by_day),
        "milestones": milestones,
        "badges": badges,
        "recent": [{"kind": e["kind"], "title": e["title"], "occurred_at": e["occurred_at"],
                    "local_date": e["local_date"]} for e in reversed(events[-RECENT:])],
        "rules": {"qualifying": ["Completing a course lesson", "Submitting a quiz with every question answered",
                                 "Submitting a module or final assessment"],
                  "not_counted": "Opening pages, asking questions or generating answers does not count."},
    }


def earned_badges(learner=None):
    learner = learner or identity.current()
    titles = {b["id"]: b for b in rules()["badges"]}
    with connect() as db:
        rows = db.execute("SELECT * FROM badges_awarded WHERE learner_id = ? ORDER BY awarded_at",
                          (learner,)).fetchall()
    return [{"id": r["badge_id"], "title": titles[r["badge_id"]]["title"],
             "description": titles[r["badge_id"]]["description"], "awarded_at": r["awarded_at"]}
            for r in rows if r["badge_id"] in titles]


def move(src, dst):
    """Account merge: events and badges follow the learner (the earlier award date is kept)."""

    with connect() as db:
        db.execute("INSERT OR IGNORE INTO activity_events SELECT ?, ref, kind, title, occurred_at, local_date, timezone "
                   "FROM activity_events WHERE learner_id = ?", (dst, src))
        for row in db.execute("SELECT * FROM badges_awarded WHERE learner_id = ?", (src,)).fetchall():
            db.execute("INSERT INTO badges_awarded (learner_id, badge_id, awarded_at, evidence) VALUES (?, ?, ?, ?) "
                       "ON CONFLICT (learner_id, badge_id) DO UPDATE SET awarded_at = MIN(awarded_at, excluded.awarded_at)",
                       (dst, row["badge_id"], row["awarded_at"], row["evidence"]))
        for table in ("activity_events", "badges_awarded"):
            db.execute(f"DELETE FROM {table} WHERE learner_id = ?", (src,))
        db.execute("INSERT OR IGNORE INTO learner_settings SELECT ?, timezone, updated_at FROM learner_settings "
                   "WHERE learner_id = ?", (dst, src))
        db.execute("DELETE FROM learner_settings WHERE learner_id = ?", (src,))
