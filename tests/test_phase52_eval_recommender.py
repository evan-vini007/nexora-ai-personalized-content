"""Phase 52: the PS4 evaluation harness.

Metric formulas, splits, the engagement replay and the bootstrap are
checked against hand counts on a tiny store; the official five-file
export is loaded through the ingestion pipeline and evaluated end to end.
"""

import json
import math
import os
import sys

import pytest

import config
import content_index
import learner_store as store
import mastery

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import eval_recommender as ev  # noqa: E402
import official_data  # noqa: E402


# ------------------------------------------------------------
# RANKING METRICS BY HAND
# ------------------------------------------------------------

def test_precision_recall_hit_rate_by_hand():
    ranked, relevant = ["a", "b", "c", "d", "e", "f"], {"a", "c", "x"}
    assert ev.precision(ranked, relevant, 5) == pytest.approx(2 / 5)
    assert ev.recall(ranked, relevant, 5) == pytest.approx(2 / 3)
    assert ev.hit_rate(ranked, relevant, 5) == 1.0
    assert ev.hit_rate(["b", "d"], relevant, 5) == 0.0
    # a short list is not rewarded for being short: 1 hit in 2 items is still /5
    assert ev.precision(["a", "b"], relevant, 5) == pytest.approx(1 / 5)
    assert ev.recall(["a"], set(), 5) == 0.0


def test_ndcg_by_hand():
    # hits at ranks 1 and 3: DCG = 1/log2(2) + 1/log2(4) = 1.5
    # ideal with 3 relevant: 1 + 1/log2(3) + 1/log2(4) = 2.1309
    expected = 1.5 / (1 + 1 / math.log2(3) + 0.5)
    assert ev.ndcg(["a", "b", "c"], {"a", "c", "x"}, 10) == pytest.approx(expected)
    assert ev.ndcg(["a", "b", "c"], {"a", "c", "x"}, 10) == pytest.approx(0.70392, abs=1e-5)
    assert ev.ndcg(["x", "a"], {"a", "x"}, 10) == pytest.approx(1.0)
    assert ev.ndcg(["b"], {"a"}, 10) == 0.0 and ev.ndcg(["a"], set(), 10) == 0.0
    # the ideal is capped at k: 12 relevant items, all 10 slots hits -> 1.0
    assert ev.ndcg(list("abcdefghij"), set("abcdefghijkl"), 10) == pytest.approx(1.0)


def test_repeated_items_never_count_twice():
    assert ev.precision(["a", "a", "b"], {"a"}, 2) == pytest.approx(0.5)
    assert ev.ndcg(["a", "a"], {"a"}, 10) == pytest.approx(1.0)
    assert ev.dedup(["a", "b", "a", "c"]) == ["a", "b", "c"]


# ------------------------------------------------------------
# BOOTSTRAP
# ------------------------------------------------------------

def test_bootstrap_is_seeded_and_brackets_the_mean():
    values = [0.0, 1.0, 0.5, 0.25, 0.75] * 4
    a = ev.mean_ci(values, ev.bootstrap_indices(len(values), 500, 42))
    b = ev.mean_ci(values, ev.bootstrap_indices(len(values), 500, 42))
    assert a == b and a[0] == 0.5 and a[1][0] < 0.5 < a[1][1]
    assert ev.mean_ci([0.3] * 5, ev.bootstrap_indices(5, 50, 1)) == (0.3, [0.3, 0.3])
    assert ev.interval([]) is None and ev.interval([float("inf"), 1.0]) == [1.0, 1.0]


def test_replay_summary_lift_and_zero_baseline():
    per = {m: {} for m in ev.METHODS}
    for sid, ours, rand, pop in (("s1", (4, 2, 2), (4, 0, 0), (4, 1, 1)), ("s2", (6, 3, 2), (6, 1, 1), (6, 1, 1))):
        for method, counts in zip(("nexora", "random", "popularity", "mastery_gap"), (ours, rand, pop, rand)):
            per[method][sid] = dict(zip(("opportunities", "matched", "rewards"), counts))
    s = ev.summarize_replay(per, rounds=200, seed=3)
    assert s["methods"]["nexora"]["captured_completion_rate"] == 0.4      # 4 / 10
    assert s["methods"]["nexora"]["replay_completion_rate"] == 0.8        # 4 / 5
    assert s["methods"]["nexora"]["match_rate"] == 0.5
    assert s["methods"]["random"]["captured_completion_rate"] == 0.1
    assert s["lift"]["random"]["lift"] == 4.0 and s["lift"]["popularity"]["lift"] == 2.0
    assert s["lift"]["popularity"]["difference"] == 0.2
    # resamples drawing only s1 have a random baseline of 0: counted, not divided by
    assert s["lift"]["random"]["bootstrap_rounds_with_zero_baseline"] > 0
    low, high = s["lift"]["popularity"]["ci95"]
    assert low <= 2.0 <= high


# ------------------------------------------------------------
# A TINY STORE: SPLITS AND REPLAY
# ------------------------------------------------------------

CATALOG = {
    "topics": [{"topic_id": "t1", "name": "T1", "prerequisites": []},
               {"topic_id": "t2", "name": "T2", "prerequisites": ["t1"]}],
    "content": [{"content_id": c, "title": c, "topic_id": t, "difficulty": d, "format": "video", "duration_min": 5}
                for c, t, d in (("a1", "t1", 0.2), ("a2", "t1", 0.5), ("a3", "t1", 0.8),
                                ("b1", "t2", 0.3), ("b2", "t2", 0.6))],
}
T = "2026-{}T10:00:00+00:00".format
EVENTS = [("s1", "a1", "complete", T("08-01")), ("s1", "a2", "complete", T("09-02")),
          ("s1", "b1", "view", T("09-03")), ("s1", "b2", "complete", T("09-04")),
          ("s2", "a1", "complete", T("08-02")), ("s2", "a3", "complete", T("08-03")),
          ("s3", "a2", "complete", T("08-05")), ("s3", "a2", "complete", T("09-05")),
          ("s1", None, "question", T("09-03"))]


@pytest.fixture
def tiny(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LEARNERS_PATH", str(tmp_path / "learners.db"))
    monkeypatch.setattr(config, "HISTORY_PATH", str(tmp_path / "history.db"))
    monkeypatch.setattr(config, "CATALOG_PATH", str(tmp_path / "none.json"))
    store._catalog_cache.update(topics=None, content=None)
    content_index._index.update(key=None)
    store.load_catalog(CATALOG)
    for sid, cid, event, at in EVENTS:
        store.upsert_student(sid, source="test")
        store.add_engagement(sid, event, content_id=cid, at=at)
    yield
    store._catalog_cache.update(topics=None, content=None)
    content_index._index.update(key=None)


def test_cutoff_split(tiny):
    split = ev.make_split(store, "cutoff", T("09-01"))
    # s2 has nothing after the cutoff; s3 only re-completed an item it had done
    assert set(split) == {"s1"}
    s1 = split["s1"]
    assert s1["before"] == T("09-01") and s1["relevant"] == {"a2", "b2"}
    assert s1["opportunities"] == [(T("09-02"), "a2"), (T("09-03"), "b1"), (T("09-04"), "b2")]


def test_per_student_split(tiny):
    split = ev.make_split(store, "per-student", share=0.5)
    assert set(split) == {"s1", "s2"}          # s3 completed one distinct item: nothing to keep
    assert split["s1"]["before"] == T("09-02") and split["s1"]["relevant"] == {"a2", "b2"}
    assert split["s2"]["before"] == T("08-03") and split["s2"]["relevant"] == {"a3"}


def test_auto_cutoff_and_heldout_split(tiny):
    # 7 completions; 80% fall before the 6th (index 5)
    assert ev.auto_cutoff(store, 0.2) == T("09-04")
    heldout = [{"student_id": "s2", "content_id": "b1", "event_type": "complete", "at": T("10-01")},
               {"student_id": "s2", "content_id": "a1", "event_type": "complete", "at": T("10-02")}]
    split = ev.make_split(store, "heldout", heldout=heldout)
    assert set(split) == {"s2"} and split["s2"]["before"] is None
    assert split["s2"]["relevant"] == {"b1"}   # a1 was already completed in the training data


class FixedRecommender:
    """Always the same ranking, so the replay can be counted by hand."""

    def __init__(self):
        self.calls = []

    def recommend(self, sid, k, context, before=None, log=True):
        self.calls.append((sid, before))
        return {"recommendations": [{"content_id": c} for c in ("a2", "b1", "a3")][:k]}


def test_replay_by_hand(tiny):
    split = ev.make_split(store, "cutoff", T("09-01"))
    rec = FixedRecommender()
    per = ev.replay(split, ev.Policies(store, mastery, rec), k=2)
    # nexora's top 2 is [a2, b1]: a2 matched and completed, b1 matched but only viewed, b2 missed
    assert per["nexora"]["s1"] == {"opportunities": 3, "matched": 2, "rewards": 1}
    # popularity from the state before each opportunity: [a2, a3], then [a3, b1], then [a3, b1]
    assert per["popularity"]["s1"] == {"opportunities": 3, "matched": 2, "rewards": 1}
    # every opportunity is ranked from the state before it
    assert rec.calls == [("s1", T("09-02")), ("s1", T("09-03")), ("s1", T("09-04"))]
    summary = ev.summarize_replay(per, rounds=20)
    assert summary["methods"]["nexora"]["captured_completion_rate"] == pytest.approx(0.3333, abs=1e-4)
    assert summary["methods"]["nexora"]["replay_completion_rate"] == 0.5
    assert summary["lift"]["popularity"]["lift"] == 1.0


def test_static_replay_ranks_once_per_student(tiny):
    heldout = [{"student_id": "s2", "content_id": "b1", "event_type": "view", "at": T("10-01")},
               {"student_id": "s2", "content_id": "b1", "event_type": "complete", "at": T("10-02")},
               {"student_id": "s2", "content_id": "a2", "event_type": "view", "at": T("10-03")}]
    split = ev.make_split(store, "heldout", heldout=heldout)
    rec = FixedRecommender()
    per = ev.replay(split, ev.Policies(store, mastery, rec), k=2, static=True)
    assert rec.calls == [("s2", None)]
    assert per["nexora"]["s2"] == {"opportunities": 2, "matched": 2, "rewards": 1}


def test_ranking_evaluation_by_hand(tiny):
    split = ev.make_split(store, "cutoff", T("09-01"))
    table, intervals, per = ev.evaluate_ranking(split, ev.Policies(store, mastery, FixedRecommender()), rounds=10)
    # nexora ranks [a2, b1, a3] against relevant {a2, b2}
    assert per["nexora"]["p5"] == [pytest.approx(1 / 5)] and per["nexora"]["r5"] == [0.5]
    assert per["nexora"]["ndcg10"] == [pytest.approx(1 / (1 + 1 / math.log2(3)))]
    assert table["nexora"]["hit5"] == 1.0 and intervals["nexora"]["p5"] == [0.2, 0.2]


# ------------------------------------------------------------
# THE OFFICIAL FIVE-FILE EXPORT, END TO END
# ------------------------------------------------------------

def write_export(folder):
    folder.mkdir()
    (folder / "students.csv").write_text("student_id,cohort,enrollment_date\nX1,A,2026-06-01\nX2,A,2026-06-01\n",
                                         encoding="utf-8")
    (folder / "content_catalog.csv").write_text(
        "content_id,title,topic,subtopic,difficulty,format,duration_minutes\n"
        "c1,Intro,algebra,basics,1,video,10\nc2,Practice,algebra,basics,3,practice,20\n"
        "c3,Advanced,algebra,proofs,5,text,30\nc4,Geometry,geometry,shapes,2,video,15\n", encoding="utf-8")
    (folder / "assessment_scores.csv").write_text(
        "student_id,topic_id,score,max_score,attempt_number,timestamp\n"
        "X1,algebra,4,10,1,2026-07-01 10:00\nX2,geometry,9,10,1,2026-07-02 10:00\n", encoding="utf-8")
    (folder / "engagement_logs.csv").write_text(
        "student_id,content_id,event_type,timestamp,time_spent_seconds\n"
        "X1,c1,complete,2026-07-01 09:00,600\nX1,c2,complete,2026-07-05 09:00,900\n"
        "X1,c3,complete,2026-07-09 09:00,900\nX2,c4,complete,2026-07-01 09:00,300\n"
        "X2,c1,complete,2026-07-06 09:00,300\n", encoding="utf-8")
    (folder / "topic_mastery.csv").write_text(
        "student_id,topic_id,mastery_level,last_updated\nX1,algebra,0.45,2026-07-10\nX2,geometry,0.85,2026-07-10\n",
        encoding="utf-8")


def test_find_and_load_the_official_files(tiny, tmp_path):
    write_export(tmp_path / "export")
    files = official_data.find_ps4_files(str(tmp_path / "export"))
    assert set(files) == {"students", "content", "assessments", "engagement", "topic_mastery"}
    store.load_catalog({"topics": [], "content": []}, replace=True)
    info = official_data.load_ps4(files, source="official")
    loaded = info["ingest_report"]["loaded"]
    assert loaded["content"] == 4 and loaded["students"] == 2 and loaded["assessments"] == 2
    assert loaded["engagement"] == 5
    # topic_mastery is a reference: passed to ingest only if ingest takes it
    assert "topic_mastery" in info["not_ingested"] or "topic_mastery" in info["files"]
    assert official_data.read_topic_mastery(files["topic_mastery"]) == {("X1", "algebra"): 0.45,
                                                                       ("X2", "geometry"): 0.85}


def test_read_events_normalizes_completions(tmp_path):
    path = tmp_path / "heldout.csv"
    path.write_text("student_id,content_id,event_type,timestamp\nX1,c4,Completed,2026-08-01 10:00\n"
                    "X1,c3,view,1785000000\n,c1,complete,2026-08-01\n", encoding="utf-8")
    events = official_data.read_events(str(path))
    assert [e["event_type"] for e in events] == ["complete", "view"]
    assert events[0]["at"] == "2026-08-01T10:00:00+00:00"


def test_eval_recommender_runs_on_an_official_export(tiny, tmp_path, monkeypatch, capsys):
    write_export(tmp_path / "export")
    (tmp_path / "heldout.csv").write_text("student_id,content_id,event_type,timestamp\n"
                                          "X2,c2,complete,2026-08-01 10:00\nX2,c3,view,2026-08-02 10:00\n",
                                          encoding="utf-8")
    db = tmp_path / "eval.db"
    out_json, out_md = tmp_path / "r.json", tmp_path / "r.md"
    monkeypatch.setattr(sys, "argv", [
        "eval_recommender.py", "--official-dir", str(tmp_path / "export"), "--official", "--db", str(db),
        "--heldout-engagement", str(tmp_path / "heldout.csv"), "--bootstrap", "20",
        "--json", str(out_json), "--markdown", str(out_md)])
    ev.main()
    report = json.load(open(out_json, encoding="utf-8"))
    assert report["status"] == "OFFICIAL" and report["split"]["mode"] == "heldout"
    assert report["students_evaluated"] == 1 and report["catalog_items"] == 4
    assert set(report["results"]) == set(ev.METHODS)
    rep = report["engagement_replay"]
    assert rep["static_state"] is True and rep["methods"]["nexora"]["opportunities"] == 2
    assert report["reference_mastery"]["pairs"] >= 1
    assert "(OFFICIAL)" in out_md.read_text(encoding="utf-8")

    # the same export without --official is never labelled official
    monkeypatch.setattr(sys, "argv", ["eval_recommender.py", "--official-dir", str(tmp_path / "export"),
                                      "--db", str(db), "--split", "per-student", "--holdout-share", "0.5",
                                      "--bootstrap", "20", "--json", str(out_json)])
    ev.main()
    report = json.load(open(out_json, encoding="utf-8"))
    assert report["status"] == "INTERNAL" and report["split"]["mode"] == "per-student"
    assert report["students_evaluated"] == 2
