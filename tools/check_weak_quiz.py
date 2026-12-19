"""The weak-points quiz with the real local models: an answer, a quiz with
three questions answered wrongly on purpose, then a quiz on those weak
points. Throwaway databases.

python tools/check_weak_quiz.py
"""

import os
import sys
import tempfile
import time

folder = tempfile.mkdtemp(prefix="nexora-weak-")
os.environ.update(NEXORA_HISTORY_PATH=os.path.join(folder, "h.db"), NEXORA_LEARNERS_PATH=os.path.join(folder, "l.db"),
                  NEXORA_COURSES_PATH=os.path.join(folder, "c.db"))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "backend"))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import app  # noqa: E402
import learning  # noqa: E402
import quiz  # noqa: E402

QUESTION = "What is recursion in Java?"
started = time.time()
body = app.process_generation(QUESTION, {"level": "beginner", "style": "simple", "interests": []},
                              levels=["beginner", "intermediate"])
saved = app.save_interaction({"status": "success", "topic": QUESTION,
                              "preferences": {"level": "beginner", "style": "simple", "interests": []}, **body})
print(f"answer: {time.time() - started:.0f} s, levels {sorted(body['variants'])}", flush=True)

t = time.time()
made = quiz.create(saved, "beginner", app.get_backend(), app.get_nli())
print(f"quiz: {time.time() - started:.0f} s total, {time.time() - t:.0f} s, {len(made['questions'])} questions, "
      f"levels {made['material_levels']}", flush=True)
stored, _ = learning.get_quiz(made["id"])
wrong = stored["questions"][:3]
answers = {q["id"]: (q["answer_index"] + 1) % len(q["options"]) if q in wrong else q["answer_index"]
           for q in stored["questions"]}
result = quiz.submit(made["id"], answers)
print(f"submitted: {result['correct']}/{result['total']}; missed facts:", flush=True)
for q in wrong:
    print("   -", q["source"])

t = time.time()
try:
    weak = quiz.create_weak(made["topic_key"], app.get_backend(), app.get_nli())
except quiz.QuizError as error:
    print(f"WEAK QUIZ: no quiz ({error.kind}): {error}")
    sys.exit(1)
weak_stored, _ = learning.get_quiz(weak["id"])
print(f"weak quiz: {time.time() - t:.0f} s, {len(weak['questions'])} questions, label {weak['assessment_label']!r}")
for q in weak_stored["questions"]:
    print(f"   Q: {q['question']}")
    print(f"      key: {q['options'][q['answer_index']]}   (fact: {q['source'][:90]})")
on_missed = sum(1 for q in weak_stored["questions"] if q["source"] in {w['source'] for w in wrong})
print(f"questions on a missed fact: {on_missed}/{len(weak_stored['questions'])}")
