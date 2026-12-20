"""Prepares predefined courses before publication with the real local models
(backend/course_prep.py), in this process, into the app's own course
database, and reports each lesson as it is prepared.

python tools/prepare_courses.py java-programming [more course ids] [--all] [--minutes N]
python tools/prepare_courses.py --status

Courses are prepared one after another in the order given (--all: the
catalogue order, after the ones named). Interrupted? Run it again: lessons
already READY are kept, the rest are queued again. A running NEXORA server
also resumes queued lessons at start-up. --minutes N: no new lesson is
started after N minutes (the one being written finishes). Per-lesson timings are written to
evaluation/course_prep-<course>.json.
"""

import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "backend"))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import app  # noqa: E402,F401 - configures course_prep with the real pipeline
import course_prep  # noqa: E402
import courses  # noqa: E402
from llm import get_backend  # noqa: E402


def status():
    courses.ensure_synced()
    for row in course_prep.overview()["courses"]:
        print(f"{row['id']:32} {row['state']:12} {row['lessons_ready']}/{row['lessons_total']} ready  {row['counts']}")


def report(course_id):
    course = courses.get_course(course_id)
    states = course_prep.lesson_states(course_id)
    rows = []
    for module_id, lesson, position in course_prep.lessons_of(course):
        row = states[(module_id, lesson["id"])]
        rows.append({"module": module_id, "lesson": lesson["id"], "title": lesson["title"], "state": row["state"],
                     "seconds": row.get("seconds"), "attempts": row.get("attempts"), "error": row.get("error"),
                     "slides": (json.loads(row["slides"])["count"] if row.get("slides") else 0),
                     "quiz_questions": (len(json.loads(row["quiz"])["questions"]) if row.get("quiz") else 0),
                     "quiz_error": row.get("quiz_error"),
                     "checks": json.loads(row["checks"]) if row.get("checks") else None})
    with open(os.path.join(ROOT, "evaluation", f"course_prep-{course_id}.json"), "w", encoding="utf-8") as handle:
        json.dump({"course": course_id, **course_prep.course_state(course_id), "lessons": rows}, handle, indent=2,
                  ensure_ascii=False)
    return rows


DEADLINE = {"at": None}


def prepare(course_id):
    started = time.time()
    # lessons a stopped run left in the middle are queued again first
    course_prep.resume()
    queued = course_prep.request(course_id)
    print(f"{course_id}: {queued} lessons queued", flush=True)
    seen = {}
    while True:
        states = course_prep.lesson_states(course_id)
        for key, row in states.items():
            if row["state"] != seen.get(key) and row["state"] in ("READY", "FAILED", "GENERATING"):
                seen[key] = row["state"]
                extra = ""
                if row["state"] == "READY":
                    slides = json.loads(row["slides"])["count"] if row.get("slides") else 0
                    quiz = len(json.loads(row["quiz"])["questions"]) if row.get("quiz") else 0
                    extra = f"{row.get('seconds')} s, slides {slides}, quiz {quiz}"
                elif row["state"] == "FAILED":
                    extra = f"attempt {row.get('attempts')}: {row.get('error')}"
                print(f"  [{time.strftime('%H:%M:%S')}] {key[0]}/{key[1]} {row['state']} {extra}", flush=True)
            elif row["state"] != seen.get(key):
                seen[key] = row["state"]
        busy = any(r["state"] in ("QUEUED", *course_prep.WORKING) for r in states.values())
        if not busy:
            break
        if DEADLINE["at"] and time.time() >= DEADLINE["at"]:
            # time is up: no new lesson; the one being written finishes, the rest stay queued
            course_prep.pause()
            if not course_prep.busy():
                print(f"{course_id}: stopped at the time limit; run again to continue", flush=True)
                report(course_id)
                return False
        time.sleep(5)
    rows = report(course_id)
    state = course_prep.course_state(course_id)
    took = round(time.time() - started)
    print(f"{course_id}: {state['state']}, {state['lessons_ready']}/{state['lessons_total']} ready in {took} s; "
          f"failed: {[r['lesson'] for r in rows if r['state'] == 'FAILED']}", flush=True)
    return True


def main():
    args = sys.argv[1:]
    if not args or args == ["--status"]:
        status()
        return
    courses.ensure_synced()
    if "--minutes" in args:
        minutes = float(args[args.index("--minutes") + 1])
        DEADLINE["at"] = time.time() + 60 * minutes
        args = [a for i, a in enumerate(args) if a != "--minutes" and (i == 0 or args[i - 1] != "--minutes")]
    names = [a for a in args if not a.startswith("--")]
    if "--all" in args:
        names += [c["id"] for c in courses.list_courses() if c["id"] not in names]
    llm = get_backend()
    if not llm.is_available():
        print("The local model is not available (is Ollama running?).")
        sys.exit(1)
    for course_id in names:
        if not prepare(course_id):
            break


if __name__ == "__main__":
    main()
