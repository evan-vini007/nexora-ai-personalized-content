"""Response times of the platform's pages for a heavy learner (no models).

python tools/bench_platform.py [--quizzes 300] [--runs 5]

Throwaway databases. The learner is enrolled in every course with every
lesson studied (an answer of the size real answers have, ~120 KB) and
completed, every module assessment passed, and has N practice quizzes.
Each endpoint is called --runs times; the median and the slowest are
printed in milliseconds.
"""

import argparse
import os
import shutil
import statistics
import sys
import tempfile
import time
import uuid
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "backend"))

FOLDER = tempfile.mkdtemp(prefix="nexora-bench-")
os.environ.update(NEXORA_HISTORY_PATH=os.path.join(FOLDER, "history.db"),
                  NEXORA_LEARNERS_PATH=os.path.join(FOLDER, "learners.db"),
                  NEXORA_COURSES_PATH=os.path.join(FOLDER, "courses.db"),
                  NEXORA_LLM_BACKEND="rules")

import app as app_module  # noqa: E402
import courses  # noqa: E402
import identity  # noqa: E402
import learning  # noqa: E402
import learner_store as store  # noqa: E402
import progress  # noqa: E402

PAD = "Objects bundle state and behaviour; a class is the blueprint objects are made from. " * 1400


def seed(me, quizzes):
    courses.ensure_synced()
    start = datetime(2026, 9, 1, 9, tzinfo=timezone.utc)
    step = 0
    for summary in courses.list_courses():
        course = courses.get_course(summary["id"])
        progress.enroll(me, course["id"])
        for module in course["modules_detail"]:
            for lesson in module["lessons"]:
                body = {"status": "success", "topic": lesson["question"], "preferences": {"level": "beginner"},
                        "understanding": {"subject": lesson["title"]}, "content": {"content": PAD},
                        "levels": ["beginner"],
                        "variants": {"beginner": {"status": "ready", "content": {"content": PAD}}}}
                iid = app_module.save_interaction(body)["interaction_id"]
                progress.start_lesson(me, course["id"], module["id"], lesson["id"], iid)
                progress.complete_lesson(me, course["id"], module["id"], lesson["id"])
                step += 1
            progress.record_attempt(me, course["id"], "module", 6, 6, module_id=module["id"],
                                    ref=f"m-{course['id']}-{module['id']}",
                                    submitted_at=(start + timedelta(hours=step)).isoformat())
    for i in range(quizzes):
        quiz_id = uuid.uuid4().hex
        quiz = {"id": quiz_id, "created_at": store.now(), "interaction_id": None, "level": "beginner",
                "topic_key": f"topic-{i % 40}", "topic": f"Topic {i % 40}",
                "questions": [{"id": f"q{n}", "question": "?", "type": "mcq", "options": ["a", "b", "c", "d"],
                               "answer_index": 0, "difficulty": "easy", "explanation": "", "concept": f"c{n}"}
                              for n in range(5)]}
        learning.save_quiz(quiz)
        result = {"correct": i % 6, "total": 5, "accuracy": 100 * (i % 6) / 5,
                  "submitted_at": (start + timedelta(hours=3 * i)).isoformat(),
                  "answers": [{"id": f"q{n}", "concept": f"c{n}", "is_correct": n < i % 6, "difficulty": "easy"}
                              for n in range(5)], "concepts": [], "by_difficulty": {}}
        learning.save_attempt(quiz, result)
    return step


ENDPOINTS = [
    "/api/v1/courses", "/api/v1/courses/object-oriented-programming",
    "/api/v1/courses/object-oriented-programming/progress", "/api/v1/me/courses",
    "/api/v1/me/streak", "/api/v1/me/achievements", "/api/v1/me/recommendations?limit=3",
    "/api/v1/graph", "/api/v1/me/profile", "/api/v1/me/certificates", "/history?limit=20", "/learning",
    "/api/v1/auth/me",
]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--quizzes", type=int, default=300)
    parser.add_argument("--runs", type=int, default=5)
    args = parser.parse_args()
    client = app_module.app.test_client()
    client.get("/api/v1/auth/me")
    with client.session_transaction() as session:
        me = session["guest"]                    # the browser's own learner
    began = time.perf_counter()
    with identity.acting_as(me):
        lessons = seed(me, args.quizzes)
    print(f"seeded {lessons} lessons and {args.quizzes} quizzes in {time.perf_counter() - began:.0f} s\n")
    print(f"{'endpoint':58} {'median':>8} {'slowest':>8}  status")
    for url in ENDPOINTS:
        times, status = [], None
        for _ in range(args.runs):
            t = time.perf_counter()
            reply = client.get(url)
            times.append(1000 * (time.perf_counter() - t))
            status = reply.status_code
        print(f"{url:58} {statistics.median(times):8.0f} {max(times):8.0f}  {status}")
    shutil.rmtree(FOLDER, ignore_errors=True)


if __name__ == "__main__":
    main()
