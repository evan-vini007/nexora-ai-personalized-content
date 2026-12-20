# ============================================================
# NEXORA - LEARNER DATA STORE (PS4)
# ============================================================
#
# Local SQLite storage for the recommender (config.LEARNERS_PATH):
#
#   students      student_id, cohort, grade, enrolled_at, level, preferred
#                 format, learning style, goals, interests, minutes per day
#   topics        topic_id, name, subject, prerequisites (topic graph), aliases
#   content       content_id, title, topic, subtopic, difficulty (0-1),
#                 format, duration, learning outcome, prerequisites
#   assessments   quiz / assignment / diagnostic scores: score, max_score,
#                 attempt number, timestamp
#   engagement    content accessed: event type, time spent, timestamp
#   mastery       per student and topic, 0-1, recomputed from assessments
#                 (mastery.py); a cache of the events above, never edited
#   recommendation_log
#   reference_mastery   the dataset's own topic mastery (topic_mastery.csv),
#                 for evaluation only: never read by mastery.py or the
#                 recommender, never written from computed mastery
#
# The schema is versioned (migrations.py): SCHEMA below is version 1 as
# it was before versioning; later changes are migrations, applied once
# per database with a backup of an existing file first.
#
# The schema follows the PS4 learner data description, so the official
# anonymized dataset can be loaded with tools/ingest_learning_data.py.
# Rows carry their source: "app" (this installation), "synthetic" (demo
# data from tools/make_demo_learners.py) or the dataset's name.

import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone

import config
import migrations

_lock = threading.RLock()
_catalog_cache = {"topics": None, "content": None}

SCHEMA = """
CREATE TABLE IF NOT EXISTS students (
    student_id TEXT PRIMARY KEY,
    cohort TEXT, grade TEXT, enrolled_at TEXT,
    level TEXT, preferred_format TEXT, learning_style TEXT,
    goals TEXT, interests TEXT, minutes_per_day INTEGER,
    source TEXT NOT NULL DEFAULT 'app', created_at TEXT NOT NULL, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS topics (
    topic_id TEXT PRIMARY KEY, name TEXT NOT NULL, subject TEXT,
    prerequisites TEXT NOT NULL DEFAULT '[]', aliases TEXT NOT NULL DEFAULT '[]',
    outcome TEXT, source TEXT NOT NULL DEFAULT 'catalog'
);
CREATE TABLE IF NOT EXISTS content (
    content_id TEXT PRIMARY KEY, title TEXT NOT NULL, topic_id TEXT NOT NULL,
    subtopic TEXT, difficulty REAL NOT NULL, level TEXT, format TEXT,
    duration_min INTEGER, learning_outcome TEXT,
    prerequisites TEXT NOT NULL DEFAULT '[]', source TEXT NOT NULL DEFAULT 'catalog'
);
CREATE INDEX IF NOT EXISTS content_topic ON content (topic_id);
CREATE TABLE IF NOT EXISTS assessments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id TEXT NOT NULL, topic_id TEXT NOT NULL, content_id TEXT,
    kind TEXT NOT NULL, score REAL NOT NULL, max_score REAL NOT NULL,
    attempt INTEGER, taken_at TEXT NOT NULL, source TEXT NOT NULL DEFAULT 'app', ref TEXT
);
CREATE INDEX IF NOT EXISTS assessments_student ON assessments (student_id, topic_id, taken_at);
CREATE UNIQUE INDEX IF NOT EXISTS assessments_ref ON assessments (ref) WHERE ref IS NOT NULL;
CREATE TABLE IF NOT EXISTS engagement (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id TEXT NOT NULL, content_id TEXT, topic_id TEXT,
    event_type TEXT NOT NULL, time_spent_s REAL, at TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'app', ref TEXT
);
CREATE INDEX IF NOT EXISTS engagement_student ON engagement (student_id, at);
CREATE UNIQUE INDEX IF NOT EXISTS engagement_ref ON engagement (ref) WHERE ref IS NOT NULL;
CREATE TABLE IF NOT EXISTS mastery (
    student_id TEXT NOT NULL, topic_id TEXT NOT NULL, mastery REAL NOT NULL,
    evidence INTEGER NOT NULL, last_score REAL, updated_at TEXT NOT NULL,
    PRIMARY KEY (student_id, topic_id)
);
CREATE TABLE IF NOT EXISTS recommendation_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT, student_id TEXT NOT NULL,
    generated_at TEXT NOT NULL, request TEXT, items TEXT
);
CREATE TABLE IF NOT EXISTS learning_paths (
    path_id TEXT PRIMARY KEY, student_id TEXT NOT NULL, subject TEXT NOT NULL,
    topics TEXT NOT NULL, origin_question TEXT, level TEXT, method TEXT,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS paths_student ON learning_paths (student_id, updated_at);
CREATE TABLE IF NOT EXISTS path_lessons (
    path_id TEXT NOT NULL, topic_id TEXT NOT NULL, lesson TEXT NOT NULL, source TEXT,
    created_at TEXT NOT NULL,
    PRIMARY KEY (path_id, topic_id)
);
CREATE TABLE IF NOT EXISTS enrollments (
    learner_id TEXT NOT NULL, course_id TEXT NOT NULL,
    enrolled_at TEXT NOT NULL, completed_at TEXT,
    PRIMARY KEY (learner_id, course_id)
);
CREATE TABLE IF NOT EXISTS lesson_progress (
    learner_id TEXT NOT NULL, course_id TEXT NOT NULL, module_id TEXT NOT NULL, lesson_id TEXT NOT NULL,
    status TEXT NOT NULL, interaction_id TEXT, started_at TEXT NOT NULL, completed_at TEXT,
    PRIMARY KEY (learner_id, course_id, module_id, lesson_id)
);
CREATE TABLE IF NOT EXISTS slide_progress (
    learner_id TEXT NOT NULL, course_id TEXT NOT NULL, module_id TEXT NOT NULL, lesson_id TEXT NOT NULL,
    deck_version TEXT NOT NULL, total INTEGER NOT NULL, seen TEXT NOT NULL, completed_at TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (learner_id, course_id, module_id, lesson_id, deck_version)
);
CREATE TABLE IF NOT EXISTS course_assessment_attempts (
    attempt_id TEXT PRIMARY KEY,
    learner_id TEXT NOT NULL, course_id TEXT NOT NULL, kind TEXT NOT NULL, module_id TEXT,
    correct INTEGER NOT NULL, total INTEGER NOT NULL, percent REAL NOT NULL, passed INTEGER NOT NULL,
    submitted_at TEXT NOT NULL, ref TEXT UNIQUE
);
CREATE INDEX IF NOT EXISTS course_attempts_learner ON course_assessment_attempts (learner_id, course_id, kind);
CREATE TABLE IF NOT EXISTS course_assessments (
    assessment_id TEXT PRIMARY KEY,
    learner_id TEXT NOT NULL, course_id TEXT NOT NULL, kind TEXT NOT NULL, module_id TEXT,
    status TEXT NOT NULL, quiz_id TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
    progress TEXT, error TEXT
);
CREATE INDEX IF NOT EXISTS course_assessments_learner ON course_assessments (learner_id, course_id, kind);
CREATE TABLE IF NOT EXISTS recommendations_shown (
    learner_id TEXT NOT NULL, rec_key TEXT NOT NULL, shown INTEGER NOT NULL,
    first_shown TEXT NOT NULL, last_shown TEXT NOT NULL,
    PRIMARY KEY (learner_id, rec_key)
);
CREATE TABLE IF NOT EXISTS path_progress (
    path_id TEXT NOT NULL, topic_id TEXT NOT NULL, interaction_id TEXT,
    level TEXT, learned_at TEXT NOT NULL,
    PRIMARY KEY (path_id, topic_id)
);
"""

EVENT_TYPES = ("view", "start", "complete", "skip", "like", "question")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


_local = threading.local()
_schema_ready = set()


@contextmanager
def connect():
    """
    A connection that commits on success. Inside bulk(), the bulk
    connection is reused, so a whole load is one transaction.
    """

    shared = getattr(_local, "db", None)
    if shared is not None:
        yield shared
        return
    path = config.LEARNERS_PATH
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with _lock:
        # checked before connecting: sqlite3.connect creates the file, so a
        # database deleted while the process runs gets its tables again
        fresh = not os.path.exists(path)
        connection = sqlite3.connect(path, timeout=10)
        connection.row_factory = sqlite3.Row
        try:
            if path not in _schema_ready or fresh:
                migrations.ensure(connection, path)
                _schema_ready.add(path)
            yield connection
            connection.commit()
        finally:
            connection.close()


@contextmanager
def bulk():
    """One connection and one transaction for many writes (data loading)."""

    with connect() as connection:
        _local.db = connection
        try:
            yield connection
        finally:
            _local.db = None


def _loads(text, fallback):
    try:
        value = json.loads(text) if text else fallback
    except ValueError:
        return fallback
    return value if isinstance(value, type(fallback)) else fallback


# ------------------------------------------------------------
# CATALOG
# ------------------------------------------------------------

def load_catalog(data, replace=False, source="catalog"):
    """Loads {"topics": [...], "content": [...]} (catalog.json format)."""

    with connect() as db:
        if replace:
            db.execute("DELETE FROM content")
            db.execute("DELETE FROM topics")
        for t in data.get("topics", []):
            db.execute(
                "INSERT OR REPLACE INTO topics (topic_id, name, subject, prerequisites, aliases, outcome, source) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (t["topic_id"], t["name"], t.get("subject"), json.dumps(t.get("prerequisites") or []),
                 json.dumps(t.get("aliases") or []), t.get("outcome"), t.get("source", source)))
        for c in data.get("content", []):
            db.execute(
                "INSERT OR REPLACE INTO content (content_id, title, topic_id, subtopic, difficulty, level, "
                "format, duration_min, learning_outcome, prerequisites, source, difficulty_raw) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (c["content_id"], c["title"], c["topic_id"], c.get("subtopic"), float(c["difficulty"]),
                 c.get("level"), c.get("format"), c.get("duration_min", c.get("duration_minutes")),
                 c.get("learning_outcome"), json.dumps(c.get("prerequisites") or []), c.get("source", source),
                 c.get("difficulty_raw")))
    _catalog_cache.update(topics=None, content=None)


def ensure_catalog():
    """An empty store gets the catalog file (config.CATALOG_PATH)."""

    with connect() as db:
        empty = db.execute("SELECT COUNT(*) FROM content").fetchone()[0] == 0
    if empty and os.path.exists(config.CATALOG_PATH):
        load_catalog(json.load(open(config.CATALOG_PATH, encoding="utf-8")))


def ensure_topic(topic_id, name, subject=None):
    """A topic seen in the app but not in the catalog (no prerequisites known)."""

    with connect() as db:
        db.execute("INSERT OR IGNORE INTO topics (topic_id, name, subject, source) VALUES (?, ?, ?, 'app')",
                   (topic_id, name, subject))
    _catalog_cache.update(topics=None)


def topics():
    """{topic_id: topic} (cached; the catalog changes only on load)."""

    if _catalog_cache["topics"] is None:
        with connect() as db:
            rows = db.execute("SELECT * FROM topics").fetchall()
        _catalog_cache["topics"] = {
            r["topic_id"]: {**dict(r), "prerequisites": _loads(r["prerequisites"], []),
                            "aliases": _loads(r["aliases"], [])} for r in rows}
    return _catalog_cache["topics"]


def content():
    """
    [content item] (cached). duration_minutes repeats duration_min under
    the dataset's name (content_catalog.csv); both stay for callers.
    """

    if _catalog_cache["content"] is None:
        with connect() as db:
            rows = db.execute("SELECT * FROM content ORDER BY content_id").fetchall()
        _catalog_cache["content"] = [{**dict(r), "prerequisites": _loads(r["prerequisites"], []),
                                      "duration_minutes": r["duration_min"]}
                                     for r in rows]
    return _catalog_cache["content"]


# ------------------------------------------------------------
# STUDENTS AND EVENTS
# ------------------------------------------------------------

STUDENT_FIELDS = ("cohort", "grade", "enrolled_at", "level", "preferred_format", "learning_style",
                  "goals", "interests", "minutes_per_day", "source")


def upsert_student(student_id, **fields):
    student_id = str(student_id)
    values = {k: v for k, v in fields.items() if k in STUDENT_FIELDS and v is not None}
    for key in ("goals", "interests"):
        if key in values and not isinstance(values[key], str):
            values[key] = json.dumps(list(values[key]))
    with connect() as db:
        exists = db.execute("SELECT 1 FROM students WHERE student_id = ?", (student_id,)).fetchone()
        if exists:
            if values:
                db.execute(f"UPDATE students SET {', '.join(f'{k} = ?' for k in values)}, updated_at = ? "
                           "WHERE student_id = ?", (*values.values(), now(), student_id))
        else:
            values.setdefault("source", "app")
            db.execute(f"INSERT INTO students (student_id, {', '.join(values)}, created_at) "
                       f"VALUES (?, {', '.join('?' for _ in values)}, ?)", (student_id, *values.values(), now()))


def get_student(student_id):
    with connect() as db:
        row = db.execute("SELECT * FROM students WHERE student_id = ?", (str(student_id),)).fetchone()
    if row is None:
        return None
    student = dict(row)
    student["goals"] = _loads(student.get("goals"), [])
    student["interests"] = _loads(student.get("interests"), [])
    return student


def add_assessment(student_id, topic_id, score, max_score, kind="quiz", content_id=None,
                   attempt=None, taken_at=None, source="app", ref=None):
    """
    Records an assessment and returns its row id (None if ref was already
    recorded: an event is counted once). Mastery is recomputed by the
    caller (mastery.refresh) so bulk loads recompute once.
    """

    if max_score is None or float(max_score) <= 0:
        raise ValueError("max_score must be positive")
    score = min(max(float(score), 0.0), float(max_score))
    with connect() as db:
        if attempt is None:
            attempt = db.execute("SELECT COUNT(*) FROM assessments WHERE student_id = ? AND topic_id = ?",
                                 (student_id, topic_id)).fetchone()[0] + 1
        try:
            cursor = db.execute(
                "INSERT INTO assessments (student_id, topic_id, content_id, kind, score, max_score, attempt, "
                "taken_at, source, ref) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (student_id, topic_id, content_id, kind, score, float(max_score), attempt,
                 taken_at or now(), source, ref))
        except sqlite3.IntegrityError:
            return None
        return cursor.lastrowid


def add_engagement(student_id, event_type, content_id=None, topic_id=None, time_spent_s=None,
                   at=None, source="app", ref=None):
    if event_type not in EVENT_TYPES:
        raise ValueError(f"event_type must be one of {', '.join(EVENT_TYPES)}")
    if content_id and not topic_id:
        item = next((c for c in content() if c["content_id"] == content_id), None)
        topic_id = item["topic_id"] if item else None
    with connect() as db:
        try:
            cursor = db.execute(
                "INSERT INTO engagement (student_id, content_id, topic_id, event_type, time_spent_s, at, source, ref) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (student_id, content_id, topic_id, event_type, time_spent_s, at or now(), source, ref))
        except sqlite3.IntegrityError:
            return None
        return cursor.lastrowid


def assessments(student_id, before=None):
    sql = "SELECT * FROM assessments WHERE student_id = ?"
    params = [student_id]
    if before:
        sql += " AND taken_at < ?"
        params.append(before)
    with connect() as db:
        return [dict(r) for r in db.execute(sql + " ORDER BY taken_at, id", params)]


def engagement(student_id, before=None):
    sql = "SELECT * FROM engagement WHERE student_id = ?"
    params = [student_id]
    if before:
        sql += " AND at < ?"
        params.append(before)
    with connect() as db:
        return [dict(r) for r in db.execute(sql + " ORDER BY at, id", params)]


def completions_by_content(before=None):
    """{content_id: number of students who completed it} (popularity)."""

    sql = "SELECT content_id, COUNT(DISTINCT student_id) n FROM engagement WHERE event_type = 'complete' " \
          "AND content_id IS NOT NULL"
    params = []
    if before:
        sql += " AND at < ?"
        params.append(before)
    with connect() as db:
        return {r["content_id"]: r["n"] for r in db.execute(sql + " GROUP BY content_id", params)}


REREAD_EVENTS = ("view", "start")


def engagement_summary(student_id, before=None):
    """
    {format: {"events", "time_spent_s", "completions", "skips", "rereads"}}
    from the learner's engagement on catalog content. A reread is a view
    or start of an item the learner had already viewed, started or
    completed. Events without a catalog item (questions asked in the app)
    have no format and are not counted here.
    """

    formats = {c["content_id"]: c.get("format") or "unknown" for c in content()}
    summary, seen = {}, set()
    for event in engagement(student_id, before=before):
        fmt = formats.get(event["content_id"])
        if fmt is None:
            continue
        row = summary.setdefault(fmt, {"events": 0, "time_spent_s": 0.0, "completions": 0, "skips": 0,
                                       "rereads": 0})
        row["events"] += 1
        row["time_spent_s"] += float(event["time_spent_s"] or 0)
        kind = event["event_type"]
        if kind == "complete":
            row["completions"] += 1
        elif kind == "skip":
            row["skips"] += 1
        if kind in REREAD_EVENTS and event["content_id"] in seen:
            row["rereads"] += 1
        if kind in REREAD_EVENTS + ("complete",):
            seen.add(event["content_id"])
    for row in summary.values():
        row["time_spent_s"] = round(row["time_spent_s"], 1)
    return summary


def last_activity(student_id):
    """The time of the learner's latest assessment or engagement event, or None."""

    with connect() as db:
        row = db.execute("SELECT MAX(t) FROM (SELECT MAX(taken_at) t FROM assessments WHERE student_id = ? "
                         "UNION ALL SELECT MAX(at) t FROM engagement WHERE student_id = ?)",
                         (student_id, student_id)).fetchone()
    return row[0]


# ------------------------------------------------------------
# REFERENCE MASTERY (evaluation only)
# ------------------------------------------------------------
# The dataset's topic_mastery.csv, in its own table so that it can be
# compared with computed mastery. Nothing here reaches the mastery table
# and mastery.py never reads it.

def save_reference_mastery(rows, source):
    """rows: [(student_id, topic_id, mastery_level, last_updated)]. Returns the number written."""

    with connect() as db:
        db.executemany(
            "INSERT OR REPLACE INTO reference_mastery (student_id, topic_id, mastery_level, last_updated, "
            "source, loaded_at) VALUES (?, ?, ?, ?, ?, ?)",
            [(str(s), t, float(m), u, source, now()) for s, t, m, u in rows])
    return len(rows)


def reference_mastery(student_id=None, source=None):
    """{student_id: {topic_id: mastery_level}} from the dataset's reference file."""

    sql, params = "SELECT * FROM reference_mastery WHERE 1 = 1", []
    if student_id is not None:
        sql += " AND student_id = ?"
        params.append(str(student_id))
    if source:
        sql += " AND source = ?"
        params.append(source)
    result = {}
    with connect() as db:
        for r in db.execute(sql + " ORDER BY student_id, topic_id", params):
            result.setdefault(r["student_id"], {})[r["topic_id"]] = r["mastery_level"]
    return result


def save_mastery(student_id, rows):
    with connect() as db:
        db.execute("DELETE FROM mastery WHERE student_id = ?", (student_id,))
        db.executemany(
            "INSERT INTO mastery (student_id, topic_id, mastery, evidence, last_score, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            [(student_id, r["topic_id"], r["mastery"], r["evidence"], r["last_score"], r["updated_at"])
             for r in rows])


def stored_mastery(student_id):
    with connect() as db:
        return {r["topic_id"]: dict(r) for r in db.execute(
            "SELECT * FROM mastery WHERE student_id = ?", (student_id,))}


def log_recommendations(student_id, request, items):
    with connect() as db:
        db.execute("INSERT INTO recommendation_log (student_id, generated_at, request, items) VALUES (?, ?, ?, ?)",
                   (student_id, now(), json.dumps(request), json.dumps(
                       [{"content_id": i["content_id"], "score": i["score"]} for i in items])))


def student_ids(source=None):
    with connect() as db:
        if source:
            rows = db.execute("SELECT student_id FROM students WHERE source = ? ORDER BY student_id", (source,))
        else:
            rows = db.execute("SELECT student_id FROM students ORDER BY student_id")
        return [r[0] for r in rows]


def counts():
    with connect() as db:
        return {table: db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                for table in ("students", "topics", "content", "assessments", "engagement")}


# tables that hold one learner's rows (student_id column)
STUDENT_TABLES = ("assessments", "engagement", "mastery", "recommendation_log", "reference_mastery",
                  "learning_paths")


def purge_source(source):
    """
    Deletes an imported dataset (PS4: the export must be deleted at the end
    of the hackathon): every learner whose profile came from `source`, all
    their rows, and any other row loaded with that source label; then
    VACUUM, so the deleted data does not stay in the file. The app's own
    learners ("app") are refused. Returns {table: rows deleted}.
    """

    if not source or source == "app":
        raise ValueError("purge_source needs an imported source label (not 'app').")
    deleted = {}
    with connect() as db:
        learners = [r[0] for r in db.execute("SELECT student_id FROM students WHERE source = ?", (source,))]
        for table in STUDENT_TABLES:
            columns = {r[1] for r in db.execute(f"PRAGMA table_info({table})")}
            if not columns:
                continue
            count = 0
            for i in range(0, len(learners), 500):
                chunk = learners[i:i + 500]
                count += db.execute(f"DELETE FROM {table} WHERE student_id IN ({','.join('?' * len(chunk))})",
                                    chunk).rowcount
            if "source" in columns:
                count += db.execute(f"DELETE FROM {table} WHERE source = ?", (source,)).rowcount
            deleted[table] = count
        deleted["students"] = db.execute("DELETE FROM students WHERE source = ?", (source,)).rowcount
    with connect() as db:
        db.commit()
        db.isolation_level = None       # VACUUM cannot run inside a transaction
        db.execute("VACUUM")
    return deleted


def delete_student_data(student_id):
    with connect() as db:
        for table in ("assessments", "engagement", "mastery", "recommendation_log", "reference_mastery"):
            db.execute(f"DELETE FROM {table} WHERE student_id = ?", (student_id,))
