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
