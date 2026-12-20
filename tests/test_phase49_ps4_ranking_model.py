"""
Phase 49 (PS4): the ranking model. Logistic learning-to-rank fits a known
preference and recovers the signs of its weights; non-negativity holds;
too little data falls back to the hand-set prior; fitted weights are
saved, picked up by the recommender, and rejected when invalid; training
examples come from the store's own interactions, as of their time.
"""

import json
import os
import random

import numpy as np
import pytest

import config
import learner_store as store
import ranking_model
import recommender
from test_phase49_ps4_recommender import ps4_store, score  # noqa: F401 - the shared fixture


def synthetic_examples(n=3000, seed=1, groups=60):
    """Learners who complete resources with a large gap and ready prerequisites, nothing else matters."""
    rng = np.random.default_rng(seed)
    names = list(recommender.WEIGHTS)
    rows = []
    for i in range(n):
        f = {name: float(rng.random()) for name in names}
        z = 6 * f["gap"] + 4 * f["readiness"] - 5.5
        rows.append({"group": f"g{i % groups}", "features": f,
                     "label": int(rng.random() < 1 / (1 + np.exp(-z)))})
    return rows


def test_logistic_fit_recovers_the_signs_of_a_known_preference():
    rng = np.random.default_rng(0)
    X = rng.random((4000, 4))
    true = np.array([3.0, -2.0, 0.0, 1.5])
    y = (rng.random(4000) < 1 / (1 + np.exp(-(X @ true - 1.0)))).astype(int)
    raw = ranking_model.fit(X, y, ["a", "b", "c", "d"], nonneg=False)["coef"]
    assert raw["a"] > 1.5 and raw["d"] > 0.5 and raw["b"] < -1.0
    assert abs(raw["c"]) < 0.5
    assert raw["a"] > raw["d"] > raw["c"] > raw["b"]
    # with the pedagogical constraint, the contradicted feature is held at 0, the others keep their sign
    constrained = ranking_model.fit(X, y, ["a", "b", "c", "d"], nonneg=True)["coef"]
    assert constrained["b"] == 0.0 and constrained["a"] > 1.0 and constrained["d"] > 0.3
    assert min(constrained.values()) >= 0


def test_fit_weights_learns_which_features_matter_and_beats_the_prior_on_held_out_learners():
    result = ranking_model.fit_weights(synthetic_examples(), recommender.WEIGHTS)
    assert result["source"] == "fitted"
    weights = result["weights"]
    assert sum(weights.values()) == pytest.approx(1.0, abs=1e-3) and min(weights.values()) >= 0
    unshrunk = result["fitted_unshrunk"]
    top2 = sorted(unshrunk, key=unshrunk.get)[-2:]
    assert set(top2) == {"gap", "readiness"}
    assert unshrunk["gap"] > unshrunk["readiness"]
    # shrinkage towards the prior grows with less evidence
    assert 0 < result["prior_share"] < 0.2
    assert result["held_out_learners"] >= 1
    assert result["auc_fitted"] > result["auc_prior"]
    assert result["auc_blended"] >= result["auc_prior"]


def test_too_little_data_falls_back_to_the_prior():
    few = synthetic_examples(n=40)
    result = ranking_model.fit_weights(few, recommender.WEIGHTS)
    assert result["source"] == "prior" and result["weights"] == recommender.WEIGHTS
    assert "too little data" in result["note"]
    one_class = [{**e, "label": 0} for e in synthetic_examples(n=500)]
    assert ranking_model.fit_weights(one_class, recommender.WEIGHTS)["source"] == "prior"


def test_saved_weights_are_used_by_the_recommender_and_invalid_ones_are_not(ps4_store):  # noqa: F811
    path = ranking_model.weights_path()
    assert path == str(ps4_store / "ranking_weights.json") and not os.path.exists(path)
    assert recommender.recommend("x", 3, log=False)["ranking"]["model"] == ranking_model.PRIOR_MODEL

    result = ranking_model.fit_weights(synthetic_examples(), recommender.WEIGHTS)
    record = ranking_model.save_weights(result)
    ranking = recommender.recommend("x", 3, log=False)["ranking"]
    assert ranking["model"] == "logistic-ltr" and ranking["version"] == record["version"]
    assert ranking["version"].startswith("ltr-") and ranking["weights"] == "fitted"
    weights, _ = ranking_model.active_weights(recommender.WEIGHTS)
    assert weights == pytest.approx(result["weights"])
    # scores stay 0-1 and explained under fitted weights
    for item in recommender.recommend("x", 5, log=False)["recommendations"]:
        assert 0 <= item["score"] <= 1
        assert sum(item["factors"].values()) == pytest.approx(item["score"], abs=2e-3)

    for broken in ({**record, "weights": {**record["weights"], "gap": -0.5}},
                   {**record, "weights": {**record["weights"], "unknown_feature": 0.2}},
                   {**record, "examples": 3}):
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(broken, handle)
        os.utime(path, (1, random.randint(10, 10 ** 6)))           # a new mtime: re-read
        assert ranking_model.active_weights(recommender.WEIGHTS)[1]["model"] == ranking_model.PRIOR_MODEL
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("{not json")
    os.utime(path, (1, 5))
    assert ranking_model.active_weights(recommender.WEIGHTS)[0] == recommender.WEIGHTS


def test_the_default_weights_file_sits_next_to_the_learner_store(monkeypatch, tmp_path):
    monkeypatch.delenv("NEXORA_RANKING_WEIGHTS", raising=False)
    monkeypatch.setattr(config, "LEARNERS_PATH", str(tmp_path / "x" / "learners.db"))
    assert ranking_model.weights_path() == str(tmp_path / "x" / "ranking_weights.json")


def simulate_learners(n=12):
    """Learners who always complete the easiest open resource of their weakest subject (deterministic)."""
    for s in range(n):
        sid = f"sim{s}"
        store.upsert_student(sid, level="beginner", source="synthetic")
        topic = ("java-variables", "net-basics", "ml-intro", "math-percentages")[s % 4]
        score(sid, topic, 30 + s, at="2026-10-01T08:00:00+00:00")
        items = sorted((c for c in store.content() if c["topic_id"] == topic), key=lambda c: c["difficulty"])
        for day, item in enumerate(items[:3], 1):
            store.add_engagement(sid, "complete", content_id=item["content_id"],
                                 at=f"2026-10-{day + 1:02d}T10:00:00+00:00")


def test_training_examples_come_from_the_store_as_of_their_time():
    simulate_learners()
    store.log_recommendations("sim0", {"top_k": 3}, [{"content_id": "java-variables-2", "score": 0.5},
                                                      {"content_id": "bio-photosynthesis-1", "score": 0.4}])
    examples = ranking_model.examples_from_store(window_days=3, negatives=4)
    assert examples and {e["label"] for e in examples} == {0, 1}
    assert all(set(e["features"]) == set(recommender.FEATURES) for e in examples)
    # nothing at or after `until` is used
    assert ranking_model.examples_from_store(until="2026-10-02T00:00:00+00:00") == []
    result = ranking_model.fit_from_store(recommender.WEIGHTS, window_days=3)
    assert result["positives"] == sum(e["label"] for e in examples)
    assert result["data"] == "synthetic" and "not evidence about real learners" in result["caveat"]
    assert not os.path.exists(ranking_model.weights_path())          # saved only when asked
    if result["source"] == "fitted":
        ranking_model.fit_from_store(recommender.WEIGHTS, window_days=3, save=True)
        saved = json.load(open(ranking_model.weights_path(), encoding="utf-8"))
        assert saved["data"] == "synthetic" and saved["model"] == "logistic-ltr"
