"""Combined quizzes with the real local models (Ollama + NLI), without a browser.

python tools/check_combined_quiz.py

For three narrow answers (3 distinct facts each: too few for a quiz on
their own) it times POST /learning/quiz and prints the connected topic,
why, the lesson's verification and the questions. Photosynthesis and Java
recursion are first placed on a learning path (the connected topic comes
from it); Python functions is not (the model picks the topic itself).
Uses throwaway databases; the real data/ folder is not touched.
"""

import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="nexora-combined-")
os.environ["NEXORA_HISTORY_PATH"] = os.path.join(TMP, "history.db")
os.environ["NEXORA_LEARNERS_PATH"] = os.path.join(TMP, "learners.db")
sys.path.insert(0, os.path.join(ROOT, "backend"))

import app as nexora  # noqa: E402
import config  # noqa: E402
import identity  # noqa: E402
import learning  # noqa: E402

# The answers are saved outside a request (as the local learner); since
# accounts, a request without a session is a new guest, who may not read
# them (HTTP 404). This tool checks quizzes, not identity, so requests act
# as the local learner too, as in tools/ui_test/server.py.
_set_current = identity.set_current
identity.set_current = lambda learner_id: _set_current(config.LOCAL_STUDENT_ID)

CASES = [
    ("Explain photosynthesis.", "Photosynthesis", True,
     "Photosynthesis is the process by which green plants use light energy to make glucose from carbon "
     "dioxide and water. It takes place in the chloroplasts, where the pigment chlorophyll absorbs light. "
     "Oxygen is released into the air as a by-product of the process."),
    ("Explain Java recursion.", "Recursion in Java", True,
     "Recursion is a technique where a Java method calls itself to solve a smaller version of a problem. "
     "Every recursive method needs a base case that stops the chain of calls. "
     "Each recursive call is placed on the call stack until the base case returns a value."),
    ("Explain Python functions.", "Python functions", False,
     "A function in Python is defined with the def keyword followed by its name and parameters. "
     "Calling a function runs its body with the arguments passed in by the caller. "
     "The return statement sends a value back to the code that called the function."),
]


def save(question, subject, lesson):
    level = "intermediate"
    body = {
        "status": "success", "topic": question,
        "preferences": {"level": level, "style": "simple", "interests": []},
        "understanding": {"subject": subject, "domain": "", "intent": "explanation"},
        "content": {"content": lesson}, "levels": [level],
        "variants": {level: {"status": "ready", "content": {"content": lesson}}},
    }
    return nexora.save_interaction(body)["interaction_id"]


def main():
    nexora.warm_up_models()
    client = nexora.app.test_client()
    summary = []
    for question, subject, with_path, lesson in CASES:
        print(f"\n=== {question}  (facts in the answer: {len(nexora.quiz_engine.knowledge_targets(lesson))})")
        iid = save(question, subject, lesson)
        if with_path:
            t = time.time()
            reply = client.post("/learning/path", json={"interaction_id": iid}).get_json()
            path = reply.get("path")
            print(f"path: {time.time() - t:.0f} s  ", path and f"{path['subject']}: "
                  + ", ".join(x["name"] for x in path["topics"]))
        t = time.time()
        reply = client.post("/learning/quiz", json={"interaction_id": iid, "level": "intermediate"})
        seconds = time.time() - t
        body = reply.get_json()
        status = body.get("status")
        if not body.get("quiz"):
            print(f"quiz: HTTP {reply.status_code} {status} in {seconds:.0f} s: {body.get('message')}")
            summary.append((question, status, None, round(seconds)))
            continue
        stored, _ = learning.get_quiz(body["quiz"]["id"])
        c = stored.get("combined")
        print(f"quiz: {len(stored['questions'])} questions in {seconds:.0f} s "
              f"({stored['generator']['model_calls']} model calls)")
        if c:
            print(f"connected: {c['current']['name']} -> {c['connected']['name']}")
            print(f"why: {c['connected']['reason']}")
            print(f"lesson source: {c['connected']['source']}; verification: {c['connected']['verification']}")
            print(f"lesson: {c['connected']['lesson']}")
        print("dropped:", stored["generator"]["dropped"])
        for q in stored["questions"]:
            role = (stored.get("topic_of") or {}).get(q["id"], "current")
            print(f"- [{role}] {q['question']}")
            for i, option in enumerate(q["options"]):
                print("    ", "*" if i == q["answer_index"] else " ", option)
        summary.append((question, "combined" if c else "solo", len(stored["questions"]), round(seconds)))
    print("\nSUMMARY (question, kind, questions, seconds):")
    for row in summary:
        print("  ", row)


if __name__ == "__main__":
    main()
