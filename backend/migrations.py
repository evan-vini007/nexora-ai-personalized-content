# ============================================================
# NEXORA - LEARNER STORE SCHEMA VERSIONS (PS4)
# ============================================================
#
# learners.db carries its schema version in a schema_version table
# (one row per applied migration). Migrations are ordered and each is
# idempotent, so an interrupted upgrade can simply be run again:
#
#   1  baseline     the tables as they were before versioning
#                   (learner_store.SCHEMA, CREATE ... IF NOT EXISTS)
#   2  reference    reference_mastery: the dataset's own topic mastery
#                   (topic_mastery.csv), kept apart for evaluation only
#   3  content      content.difficulty_raw (the dataset's 1-5 value) and
#                   an index for engagement per content item
#
# Before a migration touches an existing database that already holds
# tables, the file is copied to <db>.bak-<version>-<timestamp> (the
# SQLite backup API: a consistent copy even while it is open). A new,
# empty database is created at the latest version without a backup.
#
# A database already at the latest version is left alone: ensure() then
# costs one query. Downgrades are not supported; a database newer than
# this code is opened as it is (its extra tables are not touched).

import os
import sqlite3
from datetime import datetime, timezone


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _columns(db, table):
    return {r[1] for r in db.execute(f"PRAGMA table_info({table})")}


def _baseline(db):
    import learner_store          # imported here: learner_store imports this module
    db.executescript(learner_store.SCHEMA)


def _reference_mastery(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS reference_mastery (
        student_id TEXT NOT NULL, topic_id TEXT NOT NULL,
        mastery_level REAL NOT NULL, last_updated TEXT,
        source TEXT NOT NULL, loaded_at TEXT NOT NULL,
        PRIMARY KEY (student_id, topic_id, source)
    );
    """)


def _content_raw_difficulty(db):
    if "difficulty_raw" not in _columns(db, "content"):
        db.execute("ALTER TABLE content ADD COLUMN difficulty_raw REAL")
    db.execute("CREATE INDEX IF NOT EXISTS engagement_content ON engagement (student_id, content_id)")


def _activity_progress(db):
    # a lesson's learning activity (curated.py): answered correctly once = done
    db.executescript("""
    CREATE TABLE IF NOT EXISTS activity_progress (
        learner_id TEXT NOT NULL, course_id TEXT NOT NULL, module_id TEXT NOT NULL, lesson_id TEXT NOT NULL,
        attempts INTEGER NOT NULL DEFAULT 0, completed_at TEXT, updated_at TEXT NOT NULL,
        PRIMARY KEY (learner_id, course_id, module_id, lesson_id)
    );
    """)


MIGRATIONS = [
    (1, "baseline", _baseline),
    (2, "reference_mastery", _reference_mastery),
    (3, "content_raw_difficulty", _content_raw_difficulty),
    (4, "activity_progress", _activity_progress),
]
LATEST = MIGRATIONS[-1][0]


VERSION_TABLE = ("CREATE TABLE IF NOT EXISTS schema_version ("
                 "version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL)")


def current_version(db):
    """The highest applied version (0: never versioned). Reads only; creates nothing."""

    if not db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_version'").fetchone():
        return 0
    row = db.execute("SELECT MAX(version) FROM schema_version").fetchone()
    return row[0] or 0


def _has_tables(db):
    return db.execute("SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' "
                      "AND name NOT IN ('schema_version', 'sqlite_sequence')").fetchone()[0] > 0


def backup(db, path, version):
    """Copies the database to <path>.bak-<version>-<timestamp>; returns the copy's path."""

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    target = f"{path}.bak-{version}-{stamp}"
    copy = sqlite3.connect(target)
    try:
        db.backup(copy)
    finally:
        copy.close()
    return target


def ensure(db, path=None):
    """
    Brings an open connection's database to the latest version.
    Returns {"from": v, "to": v, "applied": [versions], "backup": path or None}.
    """

    has_tables = _has_tables(db)
    version = current_version(db)
    result = {"from": version, "to": version, "applied": [], "backup": None}
    pending = [m for m in MIGRATIONS if m[0] > version]
    if not pending:
        return result
    if has_tables and path and path != ":memory:" and os.path.exists(path):
        # an unversioned database with tables is the baseline (version 1)
        result["backup"] = backup(db, path, version or 1)
    db.execute(VERSION_TABLE)
    for number, name, apply in pending:
        apply(db)
        db.execute("INSERT OR IGNORE INTO schema_version (version, name, applied_at) VALUES (?, ?, ?)",
                   (number, name, _now()))
        db.commit()
        result["applied"].append(number)
        result["to"] = number
    return result
