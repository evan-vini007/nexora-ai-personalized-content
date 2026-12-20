"""learners.db schema versions: an old (version 1) database is upgraded in
place with a backup first, its data kept; a second run changes nothing."""

import glob
import sqlite3

import pytest

import config
import learner_store as store
import migrations


@pytest.fixture(autouse=True)
def reset_caches():
    store._catalog_cache.update(topics=None, content=None)
    yield
    store._catalog_cache.update(topics=None, content=None)


def make_v1_database(path):
    """A database as it was before versioning: the v1 DDL and some data."""

    db = sqlite3.connect(path)
    db.executescript(store.SCHEMA)
    db.execute("INSERT INTO students (student_id, level, source, created_at) VALUES ('old', 'beginner', 'app', "
               "'2026-01-01T00:00:00+00:00')")
    db.execute("INSERT INTO topics (topic_id, name) VALUES ('loops', 'Loops')")
    db.execute("INSERT INTO content (content_id, title, topic_id, difficulty, format, duration_min) "
               "VALUES ('loops-1', 'Loops', 'loops', 0.2, 'video', 8)")
    db.execute("INSERT INTO assessments (student_id, topic_id, kind, score, max_score, attempt, taken_at, ref) "
               "VALUES ('old', 'loops', 'quiz', 7, 10, 1, '2026-01-02T00:00:00+00:00', 'quiz:1')")
    db.commit()
    db.close()


def tables(path):
    db = sqlite3.connect(path)
    try:
        return {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    finally:
        db.close()


def test_an_old_database_is_upgraded_with_a_backup_and_its_data_kept(tmp_path, monkeypatch):
    path = str(tmp_path / "learners.db")
    make_v1_database(path)
    monkeypatch.setattr(config, "LEARNERS_PATH", path)

    # through the store's normal connection: callers see no difference
    assert store.get_student("old")["level"] == "beginner"
    assert store.assessments("old")[0]["score"] == 7
    assert store.content()[0]["difficulty_raw"] is None and store.content()[0]["duration_minutes"] == 8

    db = sqlite3.connect(path)
    assert migrations.current_version(db) == migrations.LATEST
    assert [r[0] for r in db.execute("SELECT version FROM schema_version ORDER BY version")] == \
        [v for v, _, _ in migrations.MIGRATIONS]
    db.close()
    assert "reference_mastery" in tables(path)

    backups = glob.glob(path + ".bak-1-*")
    assert len(backups) == 1
    # the backup is the database as it was: data, no version table
    copy = sqlite3.connect(backups[0])
    assert copy.execute("SELECT student_id FROM students").fetchall() == [("old",)]
    copy.close()
    assert "schema_version" not in tables(backups[0]) and "reference_mastery" not in tables(backups[0])


def test_running_the_migrations_again_is_a_no_op(tmp_path):
    path = str(tmp_path / "learners.db")
    make_v1_database(path)
    db = sqlite3.connect(path)
    first = migrations.ensure(db, path)
    assert first["from"] == 0 and first["to"] == migrations.LATEST and first["backup"]
    second = migrations.ensure(db, path)
    db.close()
    assert second == {"from": migrations.LATEST, "to": migrations.LATEST, "applied": [], "backup": None}
    assert len(glob.glob(path + ".bak-*")) == 1


def test_each_migration_is_idempotent_after_an_interrupted_upgrade(tmp_path):
    path = str(tmp_path / "learners.db")
    make_v1_database(path)
    db = sqlite3.connect(path)
    migrations.ensure(db, path)
    # as if the process stopped after applying version 3 but before recording it
    db.execute("DELETE FROM schema_version WHERE version >= 2")
    db.commit()
    again = migrations.ensure(db, path)
    assert again["applied"] == list(range(2, migrations.LATEST + 1)) and again["backup"].startswith(path + ".bak-1-")
    assert db.execute("SELECT COUNT(*) FROM students").fetchone()[0] == 1
    db.close()


def test_a_new_database_starts_at_the_latest_version_without_a_backup(tmp_path, monkeypatch):
    path = str(tmp_path / "fresh.db")
    monkeypatch.setattr(config, "LEARNERS_PATH", path)
    assert store.counts()["students"] == 0
    db = sqlite3.connect(path)
    assert migrations.current_version(db) == migrations.LATEST
    db.close()
    assert glob.glob(path + ".bak-*") == []
