"""
PS4 evaluation: ranking quality, against baselines, with a temporal split.

    python tools/eval_recommender.py --generate        # synthetic data in data/eval/, then evaluate
    python tools/eval_recommender.py --db data/learners.db --cutoff 2026-09-01T00:00:00+00:00

For every student with completions after the cutoff: rankings are made
from the data before the cutoff only; the relevant items are the
resources the student completed after it. Reported: Precision@5,
Recall@5, NDCG@10, HitRate@5 for

  nexora       recommender.recommend (no current topic: latest activity)
  random       uncompleted resources in random order (seeded)
  popularity   most completed by all students before the cutoff
  mastery_gap  resources of the lowest-mastery topics first, easiest first

plus recommendation latency (p50 / p95, the full request path) and the
process memory. With synthetic data the results are labelled synthetic:
see tools/make_demo_learners.py for what that does and does not show.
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

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_DB = os.path.join(ROOT, "data", "eval", "learners_synthetic.db")
CUTOFF = "2026-09-01T00:00:00+00:00"


def precision(ranked, relevant, k):
    return sum(1 for r in ranked[:k] if r in relevant) / k


def recall(ranked, relevant, k):
    return sum(1 for r in ranked[:k] if r in relevant) / len(relevant)


def ndcg(ranked, relevant, k):
    dcg = sum(1 / math.log2(i + 2) for i, r in enumerate(ranked[:k]) if r in relevant)
    ideal = sum(1 / math.log2(i + 2) for i in range(min(k, len(relevant))))
    return dcg / ideal if ideal else 0.0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default=DEFAULT_DB)
    parser.add_argument("--cutoff", default=CUTOFF)
    parser.add_argument("--generate", action="store_true", help="(re)build synthetic data in --db first")
    parser.add_argument("--students", type=int, default=300)
    parser.add_argument("--label", default=None, help="data label for the report (default: from the rows)")
    parser.add_argument("--json", metavar="PATH")
    parser.add_argument("--markdown", metavar="PATH")
    args = parser.parse_args()

    os.environ["NEXORA_LEARNERS_PATH"] = args.db
    if args.generate:
        if os.path.exists(args.db):
            os.remove(args.db)
        os.makedirs(os.path.dirname(args.db), exist_ok=True)
        subprocess.run([sys.executable, os.path.join(ROOT, "tools", "make_demo_learners.py"),
                        "--students", str(args.students), "--out", os.path.join(os.path.dirname(args.db), "csv"),
                        "--load"], check=True, env={**os.environ}, stdout=subprocess.DEVNULL)

    sys.path.insert(0, os.path.join(ROOT, "backend"))
    import psutil

    import learner_store as store
    import mastery
    import recommender

    process = psutil.Process()
    store.ensure_catalog()
    catalog = store.content()
    with store.connect() as db:
        future = {}
        for row in db.execute("SELECT student_id, content_id FROM engagement WHERE event_type = 'complete' "
                              "AND at >= ? AND content_id IS NOT NULL", (args.cutoff,)):
            future.setdefault(row[0], set()).add(row[1])
        sources = {r[0] for r in db.execute("SELECT DISTINCT source FROM students")}
    label = args.label or ("synthetic" if sources <= {"synthetic", "app"} else ", ".join(sorted(sources)))
    popularity = store.completions_by_content(before=args.cutoff)
    rng = random.Random(42)

    methods = ("nexora", "random", "popularity", "mastery_gap")
    scores = {m: {"p5": [], "r5": [], "ndcg10": [], "hit5": []} for m in methods}
    latencies = []

    for sid, relevant in sorted(future.items()):
        done = {e["content_id"] for e in store.engagement(sid, before=args.cutoff)
                if e["event_type"] == "complete"}
        open_items = [c for c in catalog if c["content_id"] not in done]

        started = time.perf_counter()
        result = recommender.recommend(sid, 10, {}, before=args.cutoff, log=False)
        latencies.append((time.perf_counter() - started) * 1000)
        values = mastery.compute(sid, before=args.cutoff)

        shuffled = open_items[:]
        rng.shuffle(shuffled)
        rankings = {
            "nexora": [r["content_id"] for r in result["recommendations"]],
            "random": [c["content_id"] for c in shuffled[:10]],
            "popularity": [c["content_id"] for c in sorted(
                open_items, key=lambda c: (-popularity.get(c["content_id"], 0), c["content_id"]))[:10]],
            "mastery_gap": [c["content_id"] for c in sorted(
                open_items, key=lambda c: (values.get(c["topic_id"], {}).get("mastery", 1), c["difficulty"]))[:10]],
        }
        for method, ranked in rankings.items():
            scores[method]["p5"].append(precision(ranked, relevant, 5))
            scores[method]["r5"].append(recall(ranked, relevant, 5))
            scores[method]["ndcg10"].append(ndcg(ranked, relevant, 10))
            scores[method]["hit5"].append(1.0 if set(ranked[:5]) & relevant else 0.0)

    # latency of a live request (no cutoff), as the API serves it
    live = []
    for sid in sorted(future)[:100]:
        started = time.perf_counter()
        recommender.recommend(sid, 5, {}, log=False)
        live.append((time.perf_counter() - started) * 1000)

    def summary(values):
        return round(statistics.mean(values), 3) if values else None

    table = {m: {k: summary(v) for k, v in s.items()} for m, s in scores.items()}
    base = table["random"]["p5"] or None
    metrics = {
        "data": label, "students_evaluated": len(future), "cutoff": args.cutoff,
        "catalog_items": len(catalog), "results": table,
        "simulated_engagement_lift_vs_random": round(table["nexora"]["p5"] / base, 2) if base else None,
        "lift_vs_best_baseline_ndcg10": round(table["nexora"]["ndcg10"] / max(
            table[m]["ndcg10"] for m in methods if m != "nexora"), 2),
        "latency_ms": {
            "live_p50": round(statistics.median(live), 1), "live_p95": round(sorted(live)[int(0.95 * (len(live) - 1))], 1),
            "eval_p95": round(sorted(latencies)[int(0.95 * (len(latencies) - 1))], 1),
        },
        "process_rss_mb": round(process.memory_info().rss / 2 ** 20, 1),
    }
    print(json.dumps(metrics, indent=2))

    if args.json:
        json.dump(metrics, open(args.json, "w", encoding="utf-8"), indent=1)
    if args.markdown:
        lines = [f"# PS4 recommender evaluation ({label} data)", "",
                 f"{len(future)} students with completions after {args.cutoff}; rankings use only the data "
                 f"before it; relevant = resources completed after it. Catalog: {len(catalog)} resources.", ""]
        if label == "synthetic":
            lines += ["**Synthetic data.** The simulated learners' useful next resources depend on the same kinds "
                      "of signals the ranker uses (mastery gap, prerequisites, difficulty, format); the result shows "
                      "how well the ranker recovers them from noisy observed scores compared with the baselines. "
                      "It is not evidence of real learning gains, and not an official benchmark result.", ""]
        lines += ["| Method | Precision@5 | Recall@5 | NDCG@10 | HitRate@5 |", "|---|---|---|---|---|"]
        lines += [f"| {m} | {table[m]['p5']} | {table[m]['r5']} | {table[m]['ndcg10']} | {table[m]['hit5']} |"
                  for m in methods]
        lines += ["", f"Latency per recommendation request: p50 {metrics['latency_ms']['live_p50']} ms, "
                      f"p95 {metrics['latency_ms']['live_p95']} ms (target < 1000 ms). "
                      f"Process memory after the run: {metrics['process_rss_mb']} MB."]
        open(args.markdown, "w", encoding="utf-8").write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
