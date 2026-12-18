"""A real course lesson through the local models, then the shared cache.

python tools/check_lesson_cache.py [course_id]

Generates the first lesson of a course for one learner with the real
pipeline (Ollama + NLI), links it, and checks that a second learner with
the same preferences gets a verified copy at once. Throwaway databases.
"""

import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="nexora-lesson-")
os.environ["NEXORA_HISTORY_PATH"] = os.path.join(TMP, "history.db")
os.environ["NEXORA_LEARNERS_PATH"] = os.path.join(TMP, "learners.db")
os.environ["NEXORA_COURSES_PATH"] = os.path.join(TMP, "courses.db")
sys.path.insert(0, os.path.join(ROOT, "backend"))

import app as nexora  # noqa: E402
import courses  # noqa: E402
import identity  # noqa: E402
import progress  # noqa: E402

COURSE = sys.argv[1] if len(sys.argv) > 1 else "java-programming"
FIRST, SECOND = "guest-" + "1" * 32, "guest-" + "2" * 32
PREFS = {"level": "beginner", "style": "simple", "interests": []}


def main():
    nexora.warm_up_models()
    courses.ensure_synced()
    module = courses.get_course(COURSE)["modules_detail"][0]
    lesson = module["lessons"][0]
    print("lesson question:", lesson["question"])

    with identity.acting_as(FIRST):
        progress.enroll(FIRST, COURSE)
        opened = progress.open_lesson(FIRST, COURSE, module["id"], lesson["id"], PREFS, nexora.save_interaction)
        print("first learner:", opened["status"])
        started = time.time()
        client = nexora.app.test_client()
        with client.session_transaction() as session:       # the same browser session as the learner
            session["guest"] = FIRST
        reply = client.post("/generate", json={"topic": lesson["question"], "preferences": PREFS})
        body = reply.get_json()
        print(f"generated in {time.time() - started:.0f} s; levels:",
              {k: (v or {}).get("status") for k, v in (body.get("variants") or {}).items()})
        for level, variant in (body.get("variants") or {}).items():
            report = ((variant or {}).get("reliability") or {}).get("validation") or {}
            print(f"  {level}: {(variant.get('generator') or {}).get('backend')} · verdict {report.get('verdict')} · "
                  f"reliability {report.get('reliability_score')} · {report.get('claims_decided')}/{report.get('claims_total')} decided")
        print("cacheable:", progress.cacheable(body, lesson["question"]))
        progress.start_lesson(FIRST, COURSE, module["id"], lesson["id"], body["interaction_id"])

    with identity.acting_as(SECOND):
        progress.enroll(SECOND, COURSE)
        started = time.time()
        second = progress.open_lesson(SECOND, COURSE, module["id"], lesson["id"], PREFS, nexora.save_interaction)
        print(f"second learner: {second['status']} from {second.get('source')} in {time.time() - started:.2f} s")
        if second["status"] == "ready":
            print("  copy is theirs:", second["interaction"]["interaction_id"] != body["interaction_id"])


if __name__ == "__main__":
    main()
