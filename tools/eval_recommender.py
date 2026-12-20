"""
PS4 evaluation: ranking quality and simulated engagement lift, against
baselines, on held-out interactions.

    python tools/eval_recommender.py --generate        # SYNTHETIC data in data/eval/, then evaluate
    python tools/eval_recommender.py --db data/learners.db --cutoff 2026-09-01T00:00:00+00:00

  the official export (students.csv, content_catalog.csv, assessment_scores.csv,
  engagement_logs.csv, topic_mastery.csv), loaded through backend/ingest.py into
  a fresh evaluation database:
    python tools/eval_recommender.py --official-dir export/ --official --split per-student
    python tools/eval_recommender.py --official-dir export/ --official \\
        --heldout-engagement heldout/engagement_logs.csv       # the judges' held-out log

Splits (rankings never see the held-out interactions):
  cutoff        one time for everyone (--cutoff ISO, or "auto": the time
                before which 1 - --holdout-share of all completions fall)
  per-student   each student's last --holdout-share of completed items
                (at least one held out, at least one kept)
  heldout       a separate held-out engagement file (not loaded into the
                store); rankings use everything loaded
Relevant items = the resources a student completed in the held-out window
and had not completed before it.

Methods
  nexora       recommender.recommend (no current topic: latest activity)
  random       uncompleted resources in random order (seeded)
  popularity   most completed by all students before the student's cutoff
  mastery_gap  resources of the lowest-mastery topics first, easiest first

Ranking metrics: Precision@5, Recall@5, NDCG@10 (binary gains), HitRate@5,
per student, averaged, with 95% bootstrap intervals over students.

Simulated engagement lift (offline replay, logged completion as proxy reward):
  an opportunity is the first logged interaction (view/start/complete/skip/
  like/...) of a student with an item in the held-out window, at time t.
  The policy ranks from the state before t (static state in the heldout
  split). The opportunity is matched when the item is in the policy's
  top --replay-k; the reward is 1 when the student logged a completion of
  that item in the window (at or after t), else 0. Rewards count only on
  matched opportunities (rejection-sampling replay, Li et al. 2011).
    captured completion rate = sum(matched rewards) / opportunities   (primary)
    replay completion rate   = sum(matched rewards) / matched opportunities
  Lift = captured rate of nexora / captured rate of the baseline, with a
  paired 95% bootstrap interval over students (fixed seed). Caveat: the
  logs were not collected under a random policy, so replay is a biased
  offline proxy; with completion-only logs the replay completion rate is
  1 by construction and only the captured rate is informative.

Every report states whether the data is OFFICIAL, INTERNAL or SYNTHETIC.
With synthetic data see tools/make_demo_learners.py for what that does and
does not show.
"""

import argparse
import json
import math
import os
import random
import statistics
import subprocess
import sys
import time
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_DB = os.path.join(ROOT, "data", "eval", "learners_synthetic.db")
OFFICIAL_DB = os.path.join(ROOT, "data", "eval", "learners_official.db")
CUTOFF = "2026-09-01T00:00:00+00:00"
METHODS = ("nexora", "random", "popularity", "mastery_gap")
BASELINES = ("random", "popularity")
NOT_INTERACTIONS = ("question",)
SYNTHETIC_NOTE = ("**Synthetic data.** The simulated learners' useful next resources depend on the same kinds "
                  "of signals the ranker uses (mastery gap, prerequisites, difficulty, format); the result shows "
                  "how well the ranker recovers them from noisy observed scores compared with the baselines. "
                  "It is not evidence of real learning gains, and not an official benchmark result.")


# ------------------------------------------------------------
# RANKING METRICS (binary relevance)
# ------------------------------------------------------------

def dedup(ranked):
    """A ranking with repeats removed (a repeated item must not count twice)."""

    seen, out = set(), []
    for item in ranked:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def precision(ranked, relevant, k):
    """Hits in the top k / k (a list shorter than k is not rewarded for it)."""

    return sum(1 for r in dedup(ranked)[:k] if r in relevant) / k


def recall(ranked, relevant, k):
    return sum(1 for r in dedup(ranked)[:k] if r in relevant) / len(relevant) if relevant else 0.0


def ndcg(ranked, relevant, k):
    """DCG with gain 1 at rank i (1-based) discounted by log2(i + 1), over the ideal DCG."""

    dcg = sum(1 / math.log2(i + 2) for i, r in enumerate(dedup(ranked)[:k]) if r in relevant)
    ideal = sum(1 / math.log2(i + 2) for i in range(min(k, len(relevant))))
    return dcg / ideal if ideal else 0.0


def hit_rate(ranked, relevant, k):
    return 1.0 if set(dedup(ranked)[:k]) & set(relevant) else 0.0


# ------------------------------------------------------------
# BOOTSTRAP OVER STUDENTS
# ------------------------------------------------------------

def bootstrap_indices(n, rounds, seed):
    rng = random.Random(seed)
    return [[rng.randrange(n) for _ in range(n)] for _ in range(rounds)]


def interval(values, alpha=0.05):
    values = sorted(v for v in values if v is not None and math.isfinite(v))
    if not values:
        return None
    low = values[int(math.floor(alpha / 2 * (len(values) - 1)))]
    high = values[int(math.ceil((1 - alpha / 2) * (len(values) - 1)))]
    return [round(low, 4), round(high, 4)]


def mean_ci(values, indices):
    """Mean and 95% percentile-bootstrap interval of per-student values."""

    if not values:
        return None, None
    means = [sum(values[i] for i in sample) / len(sample) for sample in indices]
    return round(statistics.mean(values), 4), interval(means)


# ------------------------------------------------------------
# SPLITS
# ------------------------------------------------------------

def _first_per_item(events):
    seen, out = set(), []
    for at, cid in sorted(events):
        if cid not in seen:
            seen.add(cid)
            out.append((at, cid))
    return out


def auto_cutoff(store, share):
    with store.connect() as db:
        times = sorted(r[0] for r in db.execute(
            "SELECT at FROM engagement WHERE event_type = 'complete' AND content_id IS NOT NULL"))
    if not times:
        raise SystemExit("No completions in the data: nothing to evaluate against.")
    return times[min(len(times) - 1, int(len(times) * (1 - share)))]


def make_split(store, mode="cutoff", cutoff=CUTOFF, share=0.2, heldout=None):
    """
    {student_id: {"before": ISO or None, "relevant": set, "opportunities": [(at, cid)],
                  "completed": {cid: first completion time in the window}}}
    for every student with at least one relevant item.
    """

    with store.connect() as db:
        rows = [tuple(r) for r in db.execute(
            "SELECT student_id, content_id, event_type, at FROM engagement WHERE content_id IS NOT NULL "
            "ORDER BY at, id")]
    by_student = {}
    for sid, cid, event, at in rows:
        by_student.setdefault(sid, []).append((sid, cid, event, at))

    split = {}
    if mode == "heldout":
        window = {}
        for e in heldout or []:
            window.setdefault(e["student_id"], []).append((e["student_id"], e["content_id"], e["event_type"], e["at"]))
        for sid, events in window.items():
            done = {cid for _, cid, event, _ in by_student.get(sid, []) if event == "complete"}
            _add(split, sid, None, events, done)
        return split

    for sid, events in by_student.items():
        if mode == "per-student":
            completions = _first_per_item([(at, cid) for _, cid, event, at in events if event == "complete"])
            if len(completions) < 2:
                continue
            held = max(1, round(share * len(completions)))
            held = min(held, len(completions) - 1)
            before = completions[-held][0]
            if before <= completions[0][0]:
                continue        # everything at one instant: nothing would be kept
        else:
            before = cutoff
        done = {cid for _, cid, event, at in events if event == "complete" and at < before}
        _add(split, sid, before, [e for e in events if e[3] >= before], done)
    return split


def _add(split, sid, before, window, done):
    completed = {}
    for _, cid, event, at in sorted(window, key=lambda e: e[3]):
        if event == "complete" and cid not in done:
            completed.setdefault(cid, at)
    if not completed:
        return
    # any logged interaction with an item counts (a question is not one)
    opportunities = _first_per_item([(at, cid) for _, cid, event, at in window
                                     if cid not in done and event not in NOT_INTERACTIONS])
    split[sid] = {"before": before, "relevant": set(completed), "opportunities": opportunities,
                  "completed": completed}


# ------------------------------------------------------------
# POLICIES
# ------------------------------------------------------------

class Policies:
    """The four rankers, each from the data before a given time only."""

    def __init__(self, store, mastery, recommender, seed=42):
        self.store, self.mastery, self.recommender = store, mastery, recommender
        self.catalog = store.content()
        self.rng = random.Random(seed)
        self._popularity = {}
        self.latencies_ms = []

    def popularity(self, before):
        if before not in self._popularity:
            self._popularity[before] = self.store.completions_by_content(before=before)
        return self._popularity[before]

    def rank_all(self, sid, before, k):
        done = {e["content_id"] for e in self.store.engagement(sid, before=before) if e["event_type"] == "complete"}
        open_items = [c for c in self.catalog if c["content_id"] not in done]

        started = time.perf_counter()
        result = self.recommender.recommend(sid, k, {}, before=before, log=False)
        self.latencies_ms.append((time.perf_counter() - started) * 1000)
        values = self.mastery.compute(sid, before=before)
        popularity = self.popularity(before)
        shuffled = open_items[:]
        self.rng.shuffle(shuffled)
        return {
            "nexora": [r["content_id"] for r in result["recommendations"]],
            "random": [c["content_id"] for c in shuffled[:k]],
            "popularity": [c["content_id"] for c in sorted(
                open_items, key=lambda c: (-popularity.get(c["content_id"], 0), c["content_id"]))[:k]],
            "mastery_gap": [c["content_id"] for c in sorted(
                open_items, key=lambda c: (values.get(c["topic_id"], {}).get("mastery", 1), c["difficulty"],
                                           c["content_id"]))[:k]],
        }


# ------------------------------------------------------------
# EVALUATION
# ------------------------------------------------------------

def evaluate_ranking(split, policies, rounds=1000, seed=42):
    students = sorted(split)
    per = {m: {"p5": [], "r5": [], "ndcg10": [], "hit5": []} for m in METHODS}
    for sid in students:
        rankings = policies.rank_all(sid, split[sid]["before"], 10)
        relevant = split[sid]["relevant"]
        for method, ranked in rankings.items():
            per[method]["p5"].append(precision(ranked, relevant, 5))
            per[method]["r5"].append(recall(ranked, relevant, 5))
            per[method]["ndcg10"].append(ndcg(ranked, relevant, 10))
            per[method]["hit5"].append(hit_rate(ranked, relevant, 5))
    indices = bootstrap_indices(len(students), rounds, seed) if students else []
    table, intervals = {}, {}
    for method, metrics in per.items():
        table[method], intervals[method] = {}, {}
        for name, values in metrics.items():
            table[method][name], intervals[method][name] = mean_ci(values, indices)
    return table, intervals, per


def replay(split, policies, k=5, static=False):
    """
    Per student and method: {"opportunities", "matched", "rewards"} (see
    the module docstring for the definition).
    """

    out = {m: {} for m in METHODS}
    for sid in sorted(split):
        entry = split[sid]
        counts = {m: [0, 0, 0] for m in METHODS}
        static_rankings = policies.rank_all(sid, entry["before"], k) if static else None
        for at, cid in entry["opportunities"]:
            rankings = static_rankings or policies.rank_all(sid, at, k)
            reward = 1 if cid in entry["completed"] and entry["completed"][cid] >= at else 0
            for method, ranked in rankings.items():
                counts[method][0] += 1
                if cid in dedup(ranked)[:k]:
                    counts[method][1] += 1
                    counts[method][2] += reward
        for method in METHODS:
            out[method][sid] = dict(zip(("opportunities", "matched", "rewards"), counts[method]))
    return out


def summarize_replay(per_student, rounds=1000, seed=42):
    students = sorted(per_student["nexora"])
    indices = bootstrap_indices(len(students), rounds, seed) if students else []

    def captured(method, sample):
        rewards = sum(per_student[method][students[i]]["rewards"] for i in sample)
        opportunities = sum(per_student[method][students[i]]["opportunities"] for i in sample)
        return rewards / opportunities if opportunities else None

    everyone = list(range(len(students)))
    result = {"students": len(students), "methods": {}, "lift": {}}
    for method in METHODS:
        totals = {key: sum(v[key] for v in per_student[method].values())
                  for key in ("opportunities", "matched", "rewards")}
        result["methods"][method] = {
            **totals,
            "captured_completion_rate": None if captured(method, everyone) is None
            else round(captured(method, everyone), 4),
            "captured_ci95": interval([captured(method, s) for s in indices]),
            "match_rate": round(totals["matched"] / totals["opportunities"], 4) if totals["opportunities"] else None,
            "replay_completion_rate": round(totals["rewards"] / totals["matched"], 4) if totals["matched"] else None,
        }
    for base in BASELINES:
        ours, theirs = captured("nexora", everyone), captured(base, everyone)
        samples, infinite = [], 0
        for sample in indices:
            a, b = captured("nexora", sample), captured(base, sample)
            if a is None or b is None:
                continue
            if b == 0:
                infinite += 1
                continue
            samples.append(a / b)
        result["lift"][base] = {
            "lift": round(ours / theirs, 3) if ours is not None and theirs else None,
            "ci95": interval(samples), "bootstrap_rounds_with_zero_baseline": infinite,
            "difference": round(ours - theirs, 4) if ours is not None and theirs is not None else None,
        }
    return result


def compare_reference_mastery(reference, mastery):
    """Computed mastery (all data) vs topic_mastery.csv: descriptive, reference only."""

    computed, given = [], []
    cache = {}
    for (sid, tid), value in reference.items():
        if sid not in cache:
            cache[sid] = mastery.compute(sid)
        row = cache[sid].get(tid)
        if row and row.get("evidence"):
            computed.append(row["mastery"])
            given.append(value)
    if not computed:
        return {"pairs": 0}
    mae = sum(abs(a - b) for a, b in zip(computed, given)) / len(computed)
    r = None
    if len(computed) > 2 and statistics.pstdev(computed) > 0 and statistics.pstdev(given) > 0:
        r = statistics.correlation(computed, given)
    return {"pairs": len(computed), "mae": round(mae, 4), "pearson_r": None if r is None else round(r, 4),
            "note": "topic_mastery.csv is a reference for checking the mastery tracker; it is never used "
                    "for ranking."}


def shown_path(path):
    full = os.path.abspath(path)
    try:
        inside = os.path.commonpath([full, ROOT]) == ROOT
    except ValueError:
        inside = False
    return os.path.relpath(full, ROOT) if inside else full


def percentile(values, share):
    values = sorted(values)
    return round(values[min(len(values) - 1, int(math.ceil(share * len(values))) - 1)], 1) if values else None


# ------------------------------------------------------------
# REPORT
# ------------------------------------------------------------

def markdown(metrics):
    status, table, ci = metrics["status"], metrics["results"], metrics["results_ci95"]
    lines = [f"# PS4 recommender evaluation: {metrics['data']} ({status})", ""]
    if status == "SYNTHETIC":
        lines += [SYNTHETIC_NOTE, ""]
    elif status == "INTERNAL":
        lines += ["**INTERNAL data, not the official held-out log.**", ""]
    else:
        lines += ["**OFFICIAL data export.**", ""]
    split = metrics["split"]
    lines += [f"{metrics['students_evaluated']} students with held-out completions; split: {split['mode']}"
              + (f" at {split['cutoff']}" if split.get("cutoff") else "")
              + (f", held-out share {split['holdout_share']}" if split["mode"] == "per-student" else "")
              + f". Rankings use only the data before each student's cutoff; relevant = resources completed "
                f"in the held-out window and not before. Catalog: {metrics['catalog_items']} resources. "
                f"95% intervals: bootstrap over students ({metrics['bootstrap_rounds']} rounds, seed "
                f"{metrics['seed']}). Run {metrics['run_at']}.", "",
              "| Method | Precision@5 | Recall@5 | NDCG@10 | HitRate@5 |", "|---|---|---|---|---|"]
    for m in METHODS:
        cells = [f"{table[m][k]} [{ci[m][k][0]}, {ci[m][k][1]}]" if ci[m][k] else f"{table[m][k]}"
                 for k in ("p5", "r5", "ndcg10", "hit5")]
        lines.append(f"| {m} | " + " | ".join(cells) + " |")
    rep = metrics.get("engagement_replay")
    if rep:
        lines += ["", f"## Simulated engagement lift (offline replay, top-{rep['k']})", "",
                  f"Opportunities: the first logged interaction of a student with an item in the held-out window; "
                  f"matched when the item is in the policy's top {rep['k']} ranked from the state before it"
                  + (" (static state: the held-out log is not in the store)" if rep["static_state"] else "")
                  + "; reward 1 when the student logged a completion of it. Captured completion rate = matched "
                    "rewards / opportunities. Biased offline proxy (the logs were not collected under a random "
                    "policy).", "",
                  "| Method | Opportunities | Matched | Rewards | Captured completion rate [95% CI] | "
                  "Replay completion rate |", "|---|---|---|---|---|---|"]
        for m in METHODS:
            r = rep["methods"][m]
            lines.append(f"| {m} | {r['opportunities']} | {r['matched']} | {r['rewards']} | "
                         f"{r['captured_completion_rate']} {r['captured_ci95']} | {r['replay_completion_rate']} |")
        lines += [""] + [f"Lift of nexora over {b}: {v['lift']} (95% CI {v['ci95']}; difference {v['difference']})."
                         for b, v in rep["lift"].items()]
    ref = metrics.get("reference_mastery")
    if ref:
        lines += ["", f"Mastery tracker vs topic_mastery.csv (reference only): {ref}"]
    if metrics.get("ingest"):
        lines += ["", f"Ingestion: {json.dumps(metrics['ingest'])}"]
    lat = metrics["latency_ms"]
    lines += ["", f"Latency per recommendation (in-process, no HTTP): live p50 {lat['live_p50']} ms, p95 "
                  f"{lat['live_p95']} ms (target < 1000 ms at the API); evaluation calls p95 {lat['eval_p95']} ms. "
                  f"Process memory (RSS) after the run: {metrics['process_rss_mb']} MB."]
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--db", default=None, help="learner database to evaluate")
    parser.add_argument("--generate", action="store_true", help="(re)build synthetic data in --db first")
    parser.add_argument("--students", type=int, default=300)
    parser.add_argument("--official-dir", help="folder with the official export files (loaded into a fresh --db)")
    for role in ("students", "content", "assessments", "engagement", "topic-mastery", "topics"):
        parser.add_argument(f"--{role}-file", help=f"path of the {role} file (overrides --official-dir)")
    parser.add_argument("--official", action="store_true", help="the loaded files ARE the official export")
    parser.add_argument("--split", choices=("cutoff", "per-student", "heldout"), default=None)
    parser.add_argument("--cutoff", default=CUTOFF, help="ISO time or 'auto' (split cutoff)")
    parser.add_argument("--holdout-share", type=float, default=0.2)
    parser.add_argument("--heldout-engagement", help="held-out engagement log (split heldout)")
    parser.add_argument("--replay-k", type=int, default=5)
    parser.add_argument("--no-replay", action="store_true")
    parser.add_argument("--max-students", type=int, help="evaluate the first N students only")
    parser.add_argument("--bootstrap", type=int, default=1000)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--label", default=None, help="data label for the report (default: from the rows)")
    parser.add_argument("--json", metavar="PATH")
    parser.add_argument("--markdown", metavar="PATH")
    args = parser.parse_args()

    sys.path.insert(0, os.path.join(ROOT, "tools"))
    import official_data

    files = {}
    if args.official_dir:
        files = official_data.find_ps4_files(args.official_dir)
    for role in ("students", "content", "assessments", "engagement", "topic_mastery", "topics"):
        path = getattr(args, f"{role}_file")
        if path:
            files[role] = path
    if args.official and not files:
        sys.exit("--official needs the official files (--official-dir or --*-file).")
    db_path = args.db or (OFFICIAL_DB if files else DEFAULT_DB)
    os.environ["NEXORA_LEARNERS_PATH"] = db_path
    if files or args.generate:
        if os.path.exists(db_path):
            os.remove(db_path)
        os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
    if args.generate:
        subprocess.run([sys.executable, os.path.join(ROOT, "tools", "make_demo_learners.py"),
                        "--students", str(args.students), "--out",
                        os.path.join(os.path.dirname(os.path.abspath(db_path)), "csv"),
                        "--load"], check=True, env={**os.environ}, stdout=subprocess.DEVNULL)

    sys.path.insert(0, os.path.join(ROOT, "backend"))
    import psutil

    import config
    import learner_store as store
    import mastery
    import recommender

    # config reads the environment once; when it was imported earlier (tests,
    # another tool), point it at the evaluation database explicitly
    if config.LEARNERS_PATH != db_path:
        config.LEARNERS_PATH = db_path
        store._catalog_cache.update(topics=None, content=None)
    if files:
        # the file was just deleted: the store must create its tables again
        # (connect() checks for the file after sqlite has already created it)
        store._schema_ready.discard(db_path)
        store._catalog_cache.update(topics=None, content=None)
    process = psutil.Process()
    ingest_info = None
    if files:
        ingest_info = official_data.load_ps4(files, source="official" if args.official else "dataset")
        print(json.dumps(ingest_info, indent=2), flush=True)
    store.ensure_catalog()
    catalog = store.content()
    with store.connect() as db:
        sources = {r[0] for r in db.execute("SELECT DISTINCT source FROM students")}
    if args.official:
        status = official_data.OFFICIAL
    elif sources and sources <= {"synthetic", "app"}:
        status = official_data.SYNTHETIC
    else:
        status = official_data.INTERNAL
    label = args.label or ("synthetic" if status == "SYNTHETIC" else ", ".join(sorted(sources)) or "empty")

    mode = args.split or ("heldout" if args.heldout_engagement else "cutoff")
    heldout = official_data.read_events(args.heldout_engagement) if args.heldout_engagement else None
    if mode == "heldout" and heldout is None:
        sys.exit("--split heldout needs --heldout-engagement.")
    cutoff = auto_cutoff(store, args.holdout_share) if args.cutoff == "auto" else args.cutoff
    split = make_split(store, mode, cutoff, args.holdout_share, heldout)
    if args.max_students:
        split = {sid: split[sid] for sid in sorted(split)[:args.max_students]}
    if not split:
        sys.exit("No student has held-out completions under this split.")

    policies = Policies(store, mastery, recommender, seed=args.seed)
    started = time.perf_counter()
    table, intervals, _ = evaluate_ranking(split, policies, args.bootstrap, args.seed)
    eval_latencies = policies.latencies_ms[:]
    ranking_s = time.perf_counter() - started

    engagement = None
    if not args.no_replay:
        started = time.perf_counter()
        per_student = replay(split, policies, args.replay_k, static=mode == "heldout")
        engagement = {"k": args.replay_k, "static_state": mode == "heldout",
                      **summarize_replay(per_student, args.bootstrap, args.seed),
                      "seconds": round(time.perf_counter() - started, 1)}

    # latency of a live request (no cutoff), as the API serves it
    live = []
    for sid in sorted(split)[:100]:
        started_one = time.perf_counter()
        recommender.recommend(sid, 5, {}, log=False)
        live.append((time.perf_counter() - started_one) * 1000)

    reference = None
    if files.get("topic_mastery"):
        reference = compare_reference_mastery(official_data.read_topic_mastery(files["topic_mastery"]), mastery)

    best = max(table[m]["ndcg10"] for m in METHODS if m != "nexora")
    metrics = {
        "data": label, "status": status, "run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "db": shown_path(db_path),
        "split": {"mode": mode, "cutoff": cutoff if mode == "cutoff" else None,
                  "holdout_share": args.holdout_share if mode == "per-student" else None},
        "students_evaluated": len(split), "catalog_items": len(catalog),
        "bootstrap_rounds": args.bootstrap, "seed": args.seed,
        "results": table, "results_ci95": intervals,
        "simulated_engagement_lift_vs_random": engagement["lift"]["random"]["lift"] if engagement else None,
        "simulated_engagement_lift_vs_popularity": engagement["lift"]["popularity"]["lift"] if engagement else None,
        "engagement_replay": engagement,
        "lift_vs_best_baseline_ndcg10": round(table["nexora"]["ndcg10"] / best, 2) if best else None,
        "reference_mastery": reference, "ingest": ingest_info,
        "latency_ms": {"live_p50": round(statistics.median(live), 1), "live_p95": percentile(live, 0.95),
                       "eval_p95": percentile(eval_latencies, 0.95), "eval_max": round(max(eval_latencies), 1)},
        "ranking_seconds": round(ranking_s, 1),
        "process_rss_mb": round(process.memory_info().rss / 2 ** 20, 1),
    }
    print(json.dumps(metrics, indent=2))

    if args.json:
        json.dump(metrics, open(args.json, "w", encoding="utf-8"), indent=1)
    if args.markdown:
        open(args.markdown, "w", encoding="utf-8").write(markdown(metrics))


if __name__ == "__main__":
    main()
