"""Integration fixes after merging the PS2/PS4 workstreams."""

import os

import config
import learner_store as store
from app import app


def test_another_origin_gets_no_cors_permission():
    client = app.test_client()
    reply = client.get("/api/v1/content", headers={"Origin": "https://evil.example"})
    assert reply.status_code == 200
    assert "Access-Control-Allow-Origin" not in reply.headers


def test_the_apps_own_origin_keeps_cors_permission():
    client = app.test_client()
    reply = client.get("/api/v1/content", headers={"Origin": "http://127.0.0.1:8000"})
    assert reply.headers.get("Access-Control-Allow-Origin") == "http://127.0.0.1:8000"


def test_a_learner_database_deleted_while_running_gets_its_tables_again(tmp_path, monkeypatch):
    path = str(tmp_path / "learners.db")
    monkeypatch.setattr(config, "LEARNERS_PATH", path)
    with store.connect() as db:
        db.execute("SELECT count(*) FROM students").fetchone()
    os.remove(path)
    with store.connect() as db:
        assert db.execute("SELECT count(*) FROM students").fetchone()[0] == 0


def test_an_imported_dataset_can_be_purged_and_app_learners_are_kept(tmp_path, monkeypatch):
    # PS4 data rule: the export is deleted at the end of the hackathon
    import mastery
    monkeypatch.setattr(config, "LEARNERS_PATH", str(tmp_path / "learners.db"))
    store.ensure_catalog()
    topic = next(iter(store.topics()))
    store.upsert_student("SYN-1", source="official")
    store.add_assessment("SYN-1", topic, 3, 10, source="official")
    store.add_engagement("SYN-1", "complete", topic_id=topic, source="official")
    mastery.refresh("SYN-1")
    store.upsert_student("me")                       # an app learner
    store.add_assessment("me", topic, 9, 10)
    deleted = store.purge_source("official")
    assert deleted["students"] == 1 and deleted["assessments"] == 1 and deleted["engagement"] == 1
    with store.connect() as db:
        assert db.execute("SELECT count(*) FROM students WHERE student_id = 'SYN-1'").fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM mastery WHERE student_id = 'SYN-1'").fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM assessments WHERE student_id = 'me'").fetchone()[0] == 1
    import pytest
    with pytest.raises(ValueError):
        store.purge_source("app")
