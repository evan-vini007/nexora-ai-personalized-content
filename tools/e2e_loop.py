"""
The complete NEXORA loop with the real local models, in-process:

    python tools/e2e_loop.py ["question"]

question -> personalized answer -> PS2 verification (report) ->
/api/v1/verify on the same text -> MCQ quiz -> submission (some wrong) ->
mastery update -> new recommendations. Uses temporary history and
learner stores; prints every step's result and timing.
"""

import json
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
folder = tempfile.mkdtemp(prefix="nexora-e2e-")
os.environ["NEXORA_HISTORY_PATH"] = os.path.join(folder, "history.db")
os.environ["NEXORA_LEARNERS_PATH"] = os.path.join(folder, "learners.db")
sys.path.insert(0, os.path.join(ROOT, "backend"))

import app as nexora  # noqa: E402
import learning  # noqa: E402


def step(name, started):
    print(f"\n=== {name} ({time.perf_counter() - started:.1f} s)", flush=True)


def main():
    question = sys.argv[1] if len(sys.argv) > 1 else "What is recursion in Java?"
    client = nexora.app.test_client()
    nexora.warm_up_models()

    t = time.perf_counter()
    before = client.post("/api/v1/recommend", json={"student_id": "local-learner", "top_k": 3,
                                                    "context": {"current_topic": question}}).get_json()
    step("1. recommendations before (new learner)", t)
    for r in before["recommendations"]:
        print(f"  {r['rank']}. {r['title']} [{r['action']}] {r['reason']}")

    t = time.perf_counter()
    body = client.post("/generate", json={"topic": question, "preferences": {
        "level": "beginner", "style": "practical", "interests": ["Sports"]}}).get_json()
    step("2. personalized answer + verification (all three levels)", t)
    level = body["selected_level"]
    text = body["content"]["content"]
    validation = body["reliability"]["validation"]
    print(f"  model: {body['generator'].get('model')}; {len(text.split())} words at {level} level")
    print(f"  reliability {body['reliability']['reliability_score']}%, verdict {validation['verdict']} "
          f"-> {validation['decision']}, p(hallucination) {validation['hallucination_probability']}, "
          f"claims decided {validation['claims_decided']}/{validation['claims_total']}")
    for span in validation["flagged_spans"][:5]:
        print(f"  flagged [{span['type']}] {span['text'][:90]} -- {span['reason'][:110]}")

    t = time.perf_counter()
    report = client.post("/api/v1/verify", json={"response_text": text, "source_context": []}).get_json()
    step("3. POST /api/v1/verify on the same answer", t)
    print(f"  verdict {report['verdict']} ({report['decision']}), reliability {report['reliability_score']}, "
          f"p(hallucination) {report['hallucination_probability']}, timing {report['timing_ms']}")

    quiz_level = os.environ.get("E2E_QUIZ_LEVEL", level)
    t = time.perf_counter()
    made = client.post("/learning/quiz", json={"interaction_id": body["interaction_id"], "level": quiz_level})
    step(f"4. MCQ quiz on the {quiz_level} answer, written and checked by the local models", t)
    if made.status_code not in (200, 201):
        print("  quiz failed:", made.get_json())
        return
    quiz_public = made.get_json()["quiz"]
    stored, _ = learning.get_quiz(quiz_public["id"])
    for q in stored["questions"]:
        print(f"  - {q['question']}  -> {q['options'][q['answer_index']]}")

    t = time.perf_counter()
    answers = {q["id"]: (q["answer_index"] if i % 2 else (q["answer_index"] + 1) % 4)
               for i, q in enumerate(stored["questions"])}
    result = client.post(f"/learning/quiz/{quiz_public['id']}/submit", json={"answers": answers}).get_json()["result"]
    step("5. quiz submitted (every other answer wrong)", t)
    print(f"  score {result['correct']}/{result['total']}; mastery update: {json.dumps(result['mastery_update'])}")

    t = time.perf_counter()
    after = client.post("/api/v1/recommend", json={"student_id": "local-learner", "top_k": 3,
                                                   "context": {"current_topic": question}}).get_json()
    mastery = client.get("/api/v1/students/local-learner/mastery").get_json()
    step("6. recommendations after the quiz", t)
    for r in after["recommendations"]:
        print(f"  {r['rank']}. {r['title']} [{r['action']}] {r['reason']}")
    print("  gaps:", mastery["gaps"], " mastered:", mastery["mastered"])


if __name__ == "__main__":
    main()
