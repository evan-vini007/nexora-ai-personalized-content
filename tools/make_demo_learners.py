"""
Synthetic learner data for the PS4 recommender (no real students).

    python tools/make_demo_learners.py                 # CSVs in data/demo/
    python tools/make_demo_learners.py --load          # ... and load them into the learner store
    python tools/make_demo_learners.py --official      # + the five PS4 export files (synthetic)

Writes students.csv, assessments.csv and engagement.csv in the PS4 data
format, loaded through the same ingestion pipeline as real data
(backend/ingest.py), with source "synthetic".

Simulation (seeded, reproducible):
  - each student has a hidden true mastery per topic: an ability per
    subject, lower for deeper topics, never far above the topic's
    prerequisites
  - before the cutoff (CUTOFF): the student studied some topics in their
    subjects of interest: completed easier resources and took 1-3
    quizzes (10 questions; correct answers ~ Binomial(10, true mastery))
  - after the cutoff: the student completes the resources most useful
    to them (a hidden benefit: true gap x prerequisite readiness x
    difficulty fit x format preference x interest, plus noise); these
    are the ground truth for tools/eval_recommender.py

Caveat, stated with every result: the simulator's idea of a useful
resource uses the same kinds of signals as the ranker. The evaluation
shows whether the ranker recovers them from noisy observed data better
than the baselines; it is not evidence of real learning gains.

--official also writes a SYNTHETIC sample of the official PS4 export, with
its exact file names and columns (students.csv, content_catalog.csv,
assessment_scores.csv, engagement_logs.csv, topic_mastery.csv), in
data/demo/official_synthetic/ (or --official-out), so the official
ingestion path (tools/ingest_learning_data.py --dir) can be run end to
end before the real export is handed out. Student ids start with "SYN-",
the folder carries a SYNTHETIC_DATA.txt note, and topic_mastery.csv holds
the simulator's hidden true mastery (a reference, as in the real file).

Personas (fixed, for the demo and tests):
  demo-new           no activity
  demo-weak          Java basics strong, recursion weak (last quiz 4/10)
  demo-intermediate  Java up to classes, OOP developing
  demo-advanced      Java mastered through polymorphism, prefers projects
"""

import argparse
import csv
import json
import math
import os
import random
import sys
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "backend"))

CATALOG = os.path.join(ROOT, "data", "catalog", "catalog.json")
OUT = os.path.join(ROOT, "data", "demo")
CUTOFF = datetime(2026, 9, 1, tzinfo=timezone.utc)
FORMATS = ("article", "video", "exercise", "project")


def iso(moment):
    return moment.isoformat(timespec="seconds")


def depth(topic_id, topics, memo):
    if topic_id not in memo:
        prereqs = topics[topic_id]["prerequisites"]
        memo[topic_id] = 0 if not prereqs else 1 + max(depth(p, topics, memo) for p in prereqs)
    return memo[topic_id]


def order(topics):
    memo = {}
    return sorted(topics, key=lambda t: depth(t, topics, memo)), memo


def simulate(n, seed, truths=None):
    """truths: an optional dict that receives {student_id: {topic_id: hidden true mastery}}."""

    rng = random.Random(seed)
    catalog = json.load(open(CATALOG, encoding="utf-8"))
    topics = {t["topic_id"]: t for t in catalog["topics"]}
    content = catalog["content"]
    by_topic = {}
    for item in content:
        by_topic.setdefault(item["topic_id"], []).append(item)
    sequence, depths = order(topics)
    subjects = sorted({t["subject"] for t in topics.values()})

    students, assessments, engagement = [], [], []
    for number in range(1, n + 1):
        sid = f"S{number:04d}"
        level = rng.choices(["beginner", "intermediate", "advanced"], [0.45, 0.4, 0.15])[0]
        base = {"beginner": 0.45, "intermediate": 0.6, "advanced": 0.75}[level]
        interests = rng.sample(subjects, rng.choice([1, 2, 2, 3]))
        fmt = rng.choice(FORMATS[:3] + (rng.choice(FORMATS),))
        minutes = rng.choice([10, 20, 30, 45, 60])
        students.append({"student_id": sid, "cohort": f"2026-{rng.choice('ABC')}",
                         "grade": rng.choice(["UG1", "UG2", "UG3"]), "enrolled_at": "2026-06-01",
                         "level": level, "preferred_format": fmt, "learning_style": rng.choice(
                             ["visual", "practical", "simple", "story-based"]), "minutes_per_day": minutes})

        ability = {s: min(0.95, max(0.1, rng.gauss(base, 0.12))) for s in subjects}
        true = {}
        for tid in sequence:
            topic = topics[tid]
            value = ability[topic["subject"]] - 0.06 * depths[tid] + rng.gauss(0, 0.1)
            if topic["prerequisites"]:
                value = min(value, min(true[p] for p in topic["prerequisites"]) + 0.12)
            true[tid] = min(0.98, max(0.02, value))
        if truths is not None:
            truths[sid] = dict(true)

        # before the cutoff: topics of interest the student could already start
        studied = [t for t in sequence if topics[t]["subject"] in interests and rng.random() < 0.65
                   and all(true[p] >= 0.45 for p in topics[t]["prerequisites"])]
        done = set()
        for tid in studied:
            start = CUTOFF - timedelta(days=rng.randint(5, 60))
            for item in by_topic[tid]:
                if item["difficulty"] <= true[tid] + 0.1 and rng.random() < 0.7:
                    done.add(item["content_id"])
                    engagement.append({"student_id": sid, "content_id": item["content_id"],
                                       "event_type": "complete",
                                       "time_spent_s": int(item["duration_min"] * 60 * rng.uniform(0.6, 1.4)),
                                       "timestamp": iso(start + timedelta(hours=rng.randint(1, 72)))})
            for attempt in range(1, rng.choice([1, 2, 2, 3]) + 1):
                p = min(0.98, max(0.02, true[tid] + rng.gauss(0, 0.05)))
                correct = sum(rng.random() < p for _ in range(10))
                assessments.append({"student_id": sid, "topic_id": tid, "score": correct, "max_score": 10,
                                    "attempt": attempt, "kind": "quiz",
                                    "timestamp": iso(start + timedelta(days=attempt, hours=rng.randint(0, 20)))})

        # after the cutoff: the most useful resources, by the hidden benefit
        benefits = []
        for item in content:
            if item["content_id"] in done:
                continue
            tid = item["topic_id"]
            readiness = min([1.0] + [min(1.0, true[p] / 0.6) for p in topics[tid]["prerequisites"]])
            fit = max(0.0, 1 - abs(item["difficulty"] - (true[tid] + 0.1)) / 0.5)
            benefit = ((1 - true[tid]) * readiness ** 2 * fit
                       * (1.3 if item["format"] == fmt else 1.0)
                       * (1.3 if topics[tid]["subject"] in interests else 0.5))
            benefits.append((benefit + rng.gauss(0, 0.04), item))
        benefits.sort(key=lambda b: -b[0])
        for rank, (benefit, item) in enumerate(benefits[:rng.randint(3, 6)]):
            engagement.append({"student_id": sid, "content_id": item["content_id"], "event_type": "complete",
                               "time_spent_s": int(item["duration_min"] * 60 * rng.uniform(0.7, 1.3)),
                               "timestamp": iso(CUTOFF + timedelta(days=rank + 1, hours=rng.randint(0, 20)))})
    return students, assessments, engagement


def personas():
    now = CUTOFF - timedelta(days=2)
    students = [
        {"student_id": "demo-new", "level": "beginner", "preferred_format": "video", "minutes_per_day": 20},
        {"student_id": "demo-weak", "level": "beginner", "preferred_format": "exercise", "minutes_per_day": 30},
        {"student_id": "demo-intermediate", "level": "intermediate", "preferred_format": "article",
         "minutes_per_day": 30},
        {"student_id": "demo-advanced", "level": "advanced", "preferred_format": "project", "minutes_per_day": 60},
    ]
    scores = {
        "demo-weak": [("java-variables", [9, 10]), ("java-operators", [9]), ("java-conditionals", [8]),
                      ("java-loops", [8, 9]), ("java-methods", [7, 8]), ("java-recursion", [5, 4])],
        "demo-intermediate": [("java-variables", [9]), ("java-operators", [9]), ("java-conditionals", [9]),
                              ("java-loops", [8]), ("java-methods", [8]), ("java-arrays", [7]),
                              ("java-classes", [7, 8]), ("java-inheritance", [6])],
        "demo-advanced": [(t, [10, 9]) for t in ("java-variables", "java-operators", "java-conditionals",
                                                  "java-loops", "java-methods", "java-arrays", "java-recursion",
                                                  "java-classes", "java-inheritance")] +
                         [("java-polymorphism", [9])],
    }
    assessments = []
    for sid, rows in scores.items():
        for tid, results in rows:
            for attempt, correct in enumerate(results, 1):
                assessments.append({"student_id": sid, "topic_id": tid, "score": correct, "max_score": 10,
                                    "attempt": attempt, "kind": "quiz",
                                    "timestamp": iso(now - timedelta(days=10 - attempt))})
    for student in students:
        student.update(cohort="demo", grade="", enrolled_at="2026-06-01", learning_style="")
    return students, assessments, []


def write(path, rows, fields):
    with open(path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k, "") for k in fields})


OFFICIAL_OUT = os.path.join(OUT, "official_synthetic")
OFFICIAL_COLUMNS = {
    "students.csv": ["student_id", "cohort", "grade", "enrollment_date"],
    "content_catalog.csv": ["content_id", "title", "topic", "subtopic", "difficulty", "format",
                            "duration_minutes"],
    "assessment_scores.csv": ["student_id", "content_id", "topic_id", "score", "max_score", "attempt_number",
                              "timestamp"],
    "engagement_logs.csv": ["student_id", "content_id", "event_type", "timestamp", "time_spent_seconds"],
    "topic_mastery.csv": ["student_id", "topic_id", "mastery_level", "last_updated"],
}
SYNTHETIC_NOTE = """SYNTHETIC DATA - NOT REAL STUDENTS.
Generated by tools/make_demo_learners.py --official (seed {seed}, {n} students)
in the file names and columns of the official PS4 export, to test the
ingestion path end to end. topic_mastery.csv is the simulator's hidden true
mastery. No result computed on these files is an official result.
"""


def write_official(out=OFFICIAL_OUT, n=40, seed=11):
    """Writes the five official-format files (synthetic). Returns {kind: path} for ingest.ingest."""

    rng = random.Random(seed + 1)
    truths = {}
    students, assessments, engagement = simulate(n, seed, truths)
    catalog = json.load(open(CATALOG, encoding="utf-8"))
    by_topic = {}
    for item in catalog["content"]:
        by_topic.setdefault(item["topic_id"], []).append(item)

    def syn(sid):
        return f"SYN-{sid}"

    rows = {name: [] for name in OFFICIAL_COLUMNS}
    for s in students:
        rows["students.csv"].append({"student_id": syn(s["student_id"]), "cohort": s["cohort"],
                                     "grade": s["grade"], "enrollment_date": s["enrolled_at"]})
    for item in catalog["content"]:
        # the official 1-5 difficulty: 0.2 -> 1, 0.35 -> 2, 0.55 -> 3, 0.8 / 0.85 -> 4
        rows["content_catalog.csv"].append({
            "content_id": item["content_id"], "title": item["title"], "topic": item["topic_id"],
            "subtopic": item.get("subtopic", ""), "difficulty": min(5, max(1, round(item["difficulty"] * 5))),
            "format": item["format"], "duration_minutes": item["duration_min"]})
    for a in assessments:
        practice = next((c for c in by_topic.get(a["topic_id"], []) if c["format"] == "exercise"), None)
        rows["assessment_scores.csv"].append({
            "student_id": syn(a["student_id"]), "content_id": practice["content_id"] if practice else "",
            "topic_id": a["topic_id"], "score": a["score"], "max_score": a["max_score"],
            "attempt_number": a["attempt"], "timestamp": a["timestamp"]})
    for e in engagement:
        moment = datetime.fromisoformat(e["timestamp"])
        rows["engagement_logs.csv"].append({
            "student_id": syn(e["student_id"]), "content_id": e["content_id"], "event_type": "view",
            "timestamp": iso(moment - timedelta(seconds=e["time_spent_s"] + 60)), "time_spent_seconds": 30})
        rows["engagement_logs.csv"].append({
            "student_id": syn(e["student_id"]), "content_id": e["content_id"], "event_type": "complete",
            "timestamp": e["timestamp"], "time_spent_seconds": e["time_spent_s"]})
        if rng.random() < 0.15:
            other = rng.choice(catalog["content"])
            rows["engagement_logs.csv"].append({
                "student_id": syn(e["student_id"]), "content_id": other["content_id"], "event_type": "skip",
                "timestamp": iso(moment + timedelta(minutes=5)), "time_spent_seconds": rng.randint(5, 40)})
    for sid, true in truths.items():
        for tid, value in sorted(true.items()):
            rows["topic_mastery.csv"].append({"student_id": syn(sid), "topic_id": tid,
                                              "mastery_level": round(value, 3), "last_updated": iso(CUTOFF)})

    os.makedirs(out, exist_ok=True)
    for name, fields in OFFICIAL_COLUMNS.items():
        write(os.path.join(out, name), rows[name], fields)
    with open(os.path.join(out, "SYNTHETIC_DATA.txt"), "w", encoding="utf-8") as handle:
        handle.write(SYNTHETIC_NOTE.format(seed=seed, n=n))
    return {"students": os.path.join(out, "students.csv"),
            "content": os.path.join(out, "content_catalog.csv"),
            "assessments": os.path.join(out, "assessment_scores.csv"),
            "engagement": os.path.join(out, "engagement_logs.csv"),
            "topic_mastery": os.path.join(out, "topic_mastery.csv")}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--students", type=int, default=300)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--out", default=OUT)
    parser.add_argument("--load", action="store_true", help="load into the learner store (source synthetic)")
    parser.add_argument("--official", action="store_true",
                        help="also write a synthetic sample of the five official PS4 export files")
    parser.add_argument("--official-out", default=OFFICIAL_OUT)
    parser.add_argument("--official-students", type=int, default=40)
    args = parser.parse_args()

    if args.official:
        paths = write_official(args.official_out, args.official_students, args.seed)
        print("official-format synthetic sample (SYNTHETIC):", os.path.dirname(paths["students"]))

    students, assessments, engagement = simulate(args.students, args.seed)
    p_students, p_assessments, _ = personas()
    os.makedirs(args.out, exist_ok=True)
    files = {
        "students": (students + p_students, ["student_id", "cohort", "grade", "enrolled_at", "level",
                                              "preferred_format", "learning_style", "minutes_per_day"]),
        "assessments": (assessments + p_assessments, ["student_id", "topic_id", "score", "max_score",
                                                       "attempt", "kind", "timestamp"]),
        "engagement": (engagement, ["student_id", "content_id", "event_type", "time_spent_s", "timestamp"]),
    }
    for name, (rows, fields) in files.items():
        write(os.path.join(args.out, f"{name}.csv"), rows, fields)
        print(f"{name}: {len(rows)} rows")
    print("cutoff (ground truth after it):", iso(CUTOFF))

    if args.load:
        import ingest
        report = ingest.ingest(students=os.path.join(args.out, "students.csv"),
                               assessments=os.path.join(args.out, "assessments.csv"),
                               engagement=os.path.join(args.out, "engagement.csv"), source="synthetic")
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
