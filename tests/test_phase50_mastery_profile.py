"""PS4 student profile and mastery tracker: mastery moves only with scores;
time spent, attempts, progress and the engagement summary are reported
beside it."""

import pytest

import config
import content_embedding
import content_index
import learner_store as store
import mastery

CATALOG = {
    "topics": [
        {"topic_id": "loops", "name": "Loops", "subject": "Java", "prerequisites": [], "aliases": []},
        {"topic_id": "photo", "name": "Photosynthesis", "subject": "Biology", "prerequisites": [],
         "aliases": []},
    ],
    "content": [
        {"content_id": "loops-v", "title": "Loops video", "topic_id": "loops", "difficulty": 0.2,
         "format": "video", "duration_min": 8},
        {"content_id": "loops-a", "title": "Loops article", "topic_id": "loops", "difficulty": 0.4,
         "format": "article", "duration_min": 10},
        {"content_id": "loops-e", "title": "Loops exercise", "topic_id": "loops", "difficulty": 0.6,
         "format": "exercise", "duration_min": 20},
        {"content_id": "loops-p", "title": "Loops project", "topic_id": "loops", "difficulty": 0.8,
         "format": "project", "duration_min": 45},
        {"content_id": "photo-v", "title": "Photosynthesis video", "topic_id": "photo", "difficulty": 0.2,
         "format": "video", "duration_min": 8},
    ],
}


@pytest.fixture(autouse=True)
def fresh_store(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LEARNERS_PATH", str(tmp_path / "learners.db"))
    monkeypatch.setattr(config, "CATALOG_PATH", str(tmp_path / "none.json"))
    store._catalog_cache.update(topics=None, content=None)
    content_index._index.update(key=None)
    content_embedding.reset()
    store.load_catalog(CATALOG)
    yield
    store._catalog_cache.update(topics=None, content=None)
    content_index._index.update(key=None)
    content_embedding.reset()


def engage(student, content_id, event, at, seconds=None):
    store.add_engagement(student, event, content_id=content_id, time_spent_s=seconds, at=at)


def test_engagement_alone_never_changes_mastery():
    before = mastery.refresh("L1")["loops"]
    for i, cid in enumerate(("loops-v", "loops-a", "loops-e", "loops-p")):
        engage("L1", cid, "complete", f"2026-09-0{i + 1}T10:00:00+00:00", 3600)
    store.save_reference_mastery([("L1", "loops", 0.95, "2026-09-05")], "dataset")
    after = mastery.refresh("L1")["loops"]
    assert after["mastery"] == before["mastery"] == mastery.DEFAULT_PRIOR
    assert after["evidence"] == 0 and after["state"] == "not_assessed"
    assert after["time_spent_s"] == 4 * 3600.0       # reported beside mastery
    assert store.stored_mastery("L1") == {}


def test_mastery_changes_with_a_real_score():
    store.add_assessment("L1", "loops", 4, 10, taken_at="2026-09-01T10:00:00+00:00")
    first = mastery.refresh("L1")["loops"]
    store.add_assessment("L1", "loops", 9, 10, taken_at="2026-09-02T10:00:00+00:00")
    second = mastery.refresh("L1")["loops"]
    assert first["mastery"] == mastery.topic_mastery([0.4], mastery.DEFAULT_PRIOR)[0]
    assert second["mastery"] == mastery.topic_mastery([0.4, 0.9], mastery.DEFAULT_PRIOR)[0]
    assert second["mastery"] > first["mastery"] and second["attempts"] == 2


def test_engagement_summary_per_format():
    engage("L1", "loops-v", "view", "2026-09-01T10:00:00+00:00", 60)
    engage("L1", "loops-v", "complete", "2026-09-01T10:10:00+00:00", 480)
    engage("L1", "loops-v", "view", "2026-09-03T10:00:00+00:00", 120)        # a reread
    engage("L1", "loops-a", "skip", "2026-09-02T10:00:00+00:00", 5)
    engage("L1", "photo-v", "start", "2026-09-02T11:00:00+00:00", 30)
    store.add_engagement("L1", "question", topic_id="loops", at="2026-09-02T12:00:00+00:00")
    summary = store.engagement_summary("L1")
    assert summary == {
        "video": {"events": 4, "time_spent_s": 690.0, "completions": 1, "skips": 0, "rereads": 1},
        "article": {"events": 1, "time_spent_s": 5.0, "completions": 0, "skips": 1, "rereads": 0},
    }
    # a cutoff leaves later events out (held-out evaluation)
    assert store.engagement_summary("L1", before="2026-09-02T00:00:00+00:00") == {
        "video": {"events": 2, "time_spent_s": 540.0, "completions": 1, "skips": 0, "rereads": 0}}
    assert store.engagement_summary("nobody") == {}


def test_profile_reports_activity_attempts_assignments_and_progress():
    store.add_assessment("L1", "loops", 6, 10, kind="quiz", taken_at="2026-09-01T10:00:00+00:00")
    store.add_assessment("L1", "loops", 8, 10, kind="lesson_quiz", taken_at="2026-09-02T10:00:00+00:00")
    store.add_assessment("L1", "loops", 15, 20, kind="assignment", taken_at="2026-09-03T10:00:00+00:00")
    store.add_assessment("L1", "loops", 9, 10, kind="assignment", taken_at="2026-09-04T10:00:00+00:00")
    engage("L1", "loops-v", "complete", "2026-09-01T09:00:00+00:00", 500)
    engage("L1", "loops-e", "complete", "2026-09-05T09:00:00+00:00", 1200)
    engage("L1", "loops-e", "complete", "2026-09-06T09:00:00+00:00", 100)     # same item, counted once

    profile = mastery.profile("L1")
    assert profile["last_activity"] == "2026-09-06T09:00:00+00:00" == store.last_activity("L1")
    assert profile["quizzes_taken"] == 2
    assert profile["assessments_by_kind"] == {"quiz": 1, "lesson_quiz": 1, "assignment": 2}
    assert profile["assignments"] == {"count": 2, "mean_score": 0.825, "last_score": 0.9}
    assert profile["time_spent_s"] == 1800.0
    loops = profile["topics"]["loops"]
    assert loops["attempts"] == 4 and loops["time_spent_s"] == 1800.0
    assert loops["completed"] == 2 and loops["content_total"] == 4 and loops["progress"] == 0.5
    assert loops["mastery"] == mastery.compute("L1")["loops"]["mastery"]
    assert "photo" not in profile["topics"]
    assert profile["progress"] == 0.4                # 2 of the catalog's 5 resources
    assert profile["engagement"]["exercise"]["completions"] == 2


def test_profile_of_a_new_learner_is_empty_not_an_error():
    profile = mastery.profile("new")
    assert profile["last_activity"] is None and profile["topics"] == {}
    assert profile["assignments"] == {"count": 0, "mean_score": None, "last_score": None}
