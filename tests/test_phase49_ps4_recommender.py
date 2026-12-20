"""
Phase 49 (PS4): the recommendation contract (I-REC), kinds, factors,
reasons, the optional content-similarity signal (I-EMB, faked here),
behaviour-based format preference, determinism and latency, on the real
demo catalog in a temporary learner store.
"""

import json
import os
import sys
import time
import types
from datetime import datetime

import numpy as np
import pytest

import config
import content_index
import learner_store as store
import mastery
import ranking_model
import recommender

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CATALOG_FILE = os.path.join(ROOT, "data", "catalog", "catalog.json")
CONTRACT = {"content_id", "title", "score", "reason", "kind", "topic_id", "difficulty", "format", "factors"}


@pytest.fixture(autouse=True)
def ps4_store(tmp_path, monkeypatch):
    """The real catalog in a throwaway store; fitted weights (if any) in tmp_path."""
    monkeypatch.setattr(config, "LEARNERS_PATH", str(tmp_path / "learners.db"))
    monkeypatch.setattr(config, "CATALOG_PATH", str(tmp_path / "none.json"))
    monkeypatch.setenv("NEXORA_RANKING_WEIGHTS", str(tmp_path / "ranking_weights.json"))
    monkeypatch.setattr(recommender, "content_embedding", None)
    ranking_model._cache.update(key=None, value=None)
    store._catalog_cache.update(topics=None, content=None)
    content_index._index.update(key=None)
    store.load_catalog(json.load(open(CATALOG_FILE, encoding="utf-8")))
    yield tmp_path
    store._catalog_cache.update(topics=None, content=None)
    content_index._index.update(key=None)
    ranking_model._cache.update(key=None, value=None)


def score(student, topic, percent, at=None):
    store.add_assessment(student, topic, percent, 100, taken_at=at)
    mastery.refresh(student)


def brief_example(student="ex"):
    """The brief's learner: Java Basics 85%, Loops 45%, Arrays 35%, Methods 75%."""
    for i, (topic, percent) in enumerate([("java-variables", 85), ("java-loops", 45),
                                          ("java-arrays", 35), ("java-methods", 75)]):
        score(student, topic, percent, at=f"2026-11-0{i + 1}T10:00:00+00:00")


def stable(result):
    return {k: v for k, v in result.items() if k not in ("generated_at", "latency_ms")}


# ------------------------------------------------------------
# THE BRIEF'S EXAMPLE
# ------------------------------------------------------------

def test_weak_loops_and_arrays_come_first_with_loops_before_arrays():
    brief_example()
    recs = recommender.recommend("ex", 5, log=False)["recommendations"]
    top3 = [r["topic_id"] for r in recs[:3]]
    assert set(top3) == {"java-loops", "java-arrays"}
    # prerequisites respected: Loops (a prerequisite of Arrays) first
    topics = [r["topic_id"] for r in recs]
    assert max(i for i, t in enumerate(topics) if t == "java-loops") < \
        min(i for i, t in enumerate(topics) if t == "java-arrays")
    loops = next(r for r in recs if r["topic_id"] == "java-loops")
    arrays = next(r for r in recs if r["topic_id"] == "java-arrays")
    assert "45%" in loops["reason"] and "0.40" in loops["reason"]
    assert "35%" in arrays["reason"] and "weaker prerequisite Loops (0.40)" in arrays["reason"]
    assert {loops["kind"], arrays["kind"]} <= {"practice", "revision", "supplementary"}
    # mastered/strong topics are not where the weak ones are
    assert "java-variables" not in top3


def test_an_unassessed_topic_does_not_outrank_a_failed_one_on_the_gap_feature():
    brief_example()
    rows = {r["content_id"]: r for r in recommender.candidates("ex")}
    # (Classes, built on the weak Loops, is not offered at all: any other
    # never-assessed topic shows the rule)
    unassessed = [r for r in rows.values() if not mastery.compute("ex")[r["topic_id"]]["evidence"]]
    assert unassessed
    assert all(rows["java-arrays-2"]["features"]["gap"] > r["features"]["gap"] for r in unassessed)


# ------------------------------------------------------------
# CONTRACT
# ------------------------------------------------------------

def test_contract_keys_scores_factors_and_ranking():
    brief_example()
    result = recommender.recommend("ex", 10, log=False)
    assert {"student_id", "generated_at", "recommendations", "ranking"} <= set(result)
    stamp = datetime.fromisoformat(result["generated_at"])
    assert stamp.utcoffset().total_seconds() == 0
    assert result["ranking"]["model"] == ranking_model.PRIOR_MODEL
    assert result["ranking"]["version"] == ranking_model.PRIOR_VERSION
    assert len(result["recommendations"]) == 10
    for item in result["recommendations"]:
        assert CONTRACT <= set(item)
        assert 0.0 <= item["score"] <= 1.0
        assert item["kind"] in recommender.KINDS
        assert item["reason"].startswith("Recommended because") and len(item["reason"]) > 40
        assert set(recommender.FEATURES) | {"adjustment"} == set(item["factors"])
        # the factors add up to the score: nothing in the score is unexplained
        assert sum(item["factors"].values()) == pytest.approx(item["score"], abs=2e-3)


def test_every_reason_is_non_empty_and_uses_the_learners_numbers_for_every_learner_kind():
    brief_example("a")
    for topic in ("java-variables", "java-operators", "java-conditionals", "java-loops"):
        score("b", topic, 95)
    store.upsert_student("c", level="beginner", preferred_format="video", minutes_per_day=15)
    for sid in ("a", "b", "c", "nobody"):
        for item in recommender.recommend(sid, 8, log=False)["recommendations"]:
            assert item["reason"].strip()
            assert any(ch.isdigit() for ch in item["reason"])       # a mastery, score or estimate


def test_kinds_follow_the_learner_state_and_the_format():
    for topic in ("java-variables", "java-operators", "java-conditionals", "java-loops"):
        score("adv", topic, 100)
        score("adv", topic, 100)
    recs = recommender.recommend("adv", 10, {"current_topic": "java-loops"}, log=False)["recommendations"]
    on_loops = [r for r in recs if r["topic_id"] == "java-loops"]
    assert on_loops and all(r["kind"] == "advanced" for r in on_loops)
    assert "Advanced challenge" in on_loops[0]["reason"]

    fresh = recommender.recommend("new", 10, log=False)["recommendations"]
    kinds = {r["format"]: r["kind"] for r in fresh}
    assert kinds.get("exercise", "practice") == "practice"
    assert any(r["kind"] == "next_lesson" for r in fresh)

    score("weak", "java-variables", 20)
    weak = [r for r in recommender.recommend("weak", 10, {"current_topic": "java-variables"},
                                             log=False)["recommendations"] if r["topic_id"] == "java-variables"]
    assert weak and {r["kind"] for r in weak} <= {"revision", "practice", "supplementary"}


def test_output_is_deterministic():
    brief_example()
    store.add_engagement("ex", "complete", content_id="java-loops-1", at="2026-11-05T10:00:00+00:00")
    first = recommender.recommend("ex", 10, log=False)
    for _ in range(3):
        assert stable(recommender.recommend("ex", 10, log=False)) == stable(first)


# ------------------------------------------------------------
# BEHAVIOUR: FORMAT PREFERENCE, SKIPS, RE-READS
# ------------------------------------------------------------

def test_format_preference_is_learned_from_completions_and_skips():
    store.upsert_student("beh", level="beginner")
    for i, cid in enumerate(["ml-intro-2", "net-basics-2", "math-percentages-2"]):          # videos finished
        store.add_engagement("beh", "complete", content_id=cid, at=f"2026-11-0{i + 1}T09:00:00+00:00")
    for i, cid in enumerate(["ml-intro-1", "net-basics-1", "math-percentages-1"]):          # articles skipped
        store.add_engagement("beh", "skip", content_id=cid, at=f"2026-11-0{i + 1}T10:00:00+00:00")
    result = recommender.recommend("beh", 10, log=False)
    assert result["ranking"]["learned_format_preference"] is True
    rows = {r["content_id"]: r for r in recommender.candidates("beh")}
    assert rows["java-variables-2"]["features"]["engagement_fit"] > rows["java-variables-1"]["features"]["engagement_fit"]
    video = next(r for r in result["recommendations"] if r["format"] == "video")
    assert "you finish most videos you open (3 completed" in video["reason"]
    # a skipped resource is held back (x SKIPPED_FACTOR, shown in the factors)
    assert rows["ml-intro-1"]["factors"]["adjustment"] < 0


def test_the_store_engagement_summary_is_used_when_available(monkeypatch):
    summary = {"exercise": {"events": 6, "time_spent_s": 900, "completions": 6, "skips": 0, "rereads": 0},
               "article": {"events": 4, "time_spent_s": 60, "completions": 0, "skips": 4, "rereads": 0}}
    monkeypatch.setattr(store, "engagement_summary", lambda sid: summary, raising=False)
    rows = {r["content_id"]: r for r in recommender.candidates("summ")}
    assert rows["java-variables-3"]["features"]["engagement_fit"] == pytest.approx(7 / 8, abs=1e-3)
    assert rows["java-variables-1"]["features"]["engagement_fit"] == pytest.approx(1 / 6, abs=1e-3)
    # a failing summary falls back to the events (none here: neutral)
    monkeypatch.setattr(store, "engagement_summary", lambda sid: 1 / 0, raising=False)
    assert all(r["features"]["engagement_fit"] == 0.5 for r in recommender.candidates("summ"))


def test_rereading_a_topic_counts_as_struggling():
    score("rr", "java-variables", 70)
    for day in (1, 2, 3):
        store.add_engagement("rr", "view", content_id="java-variables-1", at=f"2026-11-0{day}T10:00:00+00:00")
    rows = [r for r in recommender.candidates("rr") if r["topic_id"] == "java-variables"]
    assert rows and all(r["features"]["reinforcement"] >= 0.3 for r in rows)
    assert all(r["action"] == "reinforce" for r in rows)
    assert any("re-read Variables and data types material 2 times" in r["reason"] for r in rows)


# ------------------------------------------------------------
# CONTENT SIMILARITY (I-EMB), FAKED
# ------------------------------------------------------------

def fake_embedding(broken=False):
    """I-EMB stand-in: a unit vector per resource from its subject and topic."""
    items = {c["content_id"]: c for c in store.content()}
    subjects = sorted({t.get("subject") or "" for t in store.topics().values()})
    topic_ids = sorted(store.topics())

    def topic_vec(tid):
        v = np.zeros(len(subjects) + len(topic_ids), dtype=np.float32)
        v[subjects.index(store.topics()[tid].get("subject") or "")] = 1.0
        v[len(subjects) + topic_ids.index(tid)] = 1.0
        return v / np.linalg.norm(v)

    module = types.ModuleType("content_embedding")
    module.ensure = (lambda: 1 / 0) if broken else (lambda: None)
    module.vector = lambda cid: topic_vec(items[cid]["topic_id"]) if cid in items else None
    module.topic_vector = lambda tid: topic_vec(tid) if tid in store.topics() else None
    module.similarity = lambda a, b: float(module.vector(a) @ module.vector(b))
    module.text_vector = lambda text: None
    module.similar = lambda q, k=5, exclude=(): []
    module.info = lambda: {"method": "fake", "dims": len(subjects) + len(topic_ids), "items": len(items),
                           "built_in_ms": 0, "bytes": 0}
    return module


def test_without_the_embedding_module_the_content_signals_contribute_nothing():
    rows = recommender.candidates("x", context={"current_topic": "java-loops"})
    assert all(r["features"]["similarity"] == 0 and r["factors"]["similarity"] == 0 for r in rows)
    assert all(r["features"]["novelty"] == 0 for r in rows)


def test_content_similarity_and_novelty_from_the_embedding(monkeypatch):
    monkeypatch.setattr(recommender, "content_embedding", fake_embedding())
    store.add_engagement("sim", "complete", content_id="java-loops-1", at="2026-11-01T10:00:00+00:00")
    result = recommender.recommend("sim", 10, {"current_topic": "java-loops"}, log=False)
    assert result["ranking"]["content_similarity"] is True
    rows = {r["content_id"]: r for r in recommender.candidates("sim", context={"current_topic": "java-loops"})}
    assert rows["java-loops-2"]["features"]["similarity"] == pytest.approx(1.0, abs=1e-3)
    assert 0 < rows["java-arrays-2"]["features"]["similarity"] < 1          # same subject only
    assert rows["bio-photosynthesis-1"]["features"]["similarity"] == 0
    # novelty: unlike the completed Loops resource
    assert rows["java-loops-2"]["features"]["novelty"] < rows["bio-photosynthesis-1"]["features"]["novelty"]
    assert rows["java-loops-2"]["factors"]["similarity"] > 0


def test_a_struggled_topic_is_an_anchor_for_similarity(monkeypatch):
    monkeypatch.setattr(recommender, "content_embedding", fake_embedding())
    score("hard", "net-ip", 20)
    rows = {r["content_id"]: r for r in recommender.candidates("hard", context={"current_topic": "ml-intro"})}
    assert rows["net-ip-2"]["features"]["similarity"] == pytest.approx(1.0, abs=1e-3)


def test_a_failing_embedding_module_never_breaks_a_recommendation(monkeypatch):
    monkeypatch.setattr(recommender, "content_embedding", fake_embedding(broken=True))
    result = recommender.recommend("x", 5, {"current_topic": "java-loops"}, log=False)
    assert len(result["recommendations"]) == 5
    assert all(r["features"]["similarity"] == 0 for r in result["recommendations"])


# ------------------------------------------------------------
# LATENCY
# ------------------------------------------------------------

def test_recommend_is_fast_in_process_on_the_demo_catalog():
    brief_example()
    recommender.recommend("ex", 5, log=False)                    # warm caches
    times = []
    for _ in range(30):
        started = time.perf_counter()
        recommender.recommend("ex", 5, {"current_topic": "java-collections"}, log=False)
        times.append((time.perf_counter() - started) * 1000)
    p95 = sorted(times)[int(0.95 * (len(times) - 1))]
    # the target is < 50 ms (measured ~10-25 ms); the bound is loose for a busy test machine
    assert p95 < 250, f"p95 {p95:.1f} ms"


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
