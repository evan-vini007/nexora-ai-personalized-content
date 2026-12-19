"""How long quizzes prepared in advance take, on the real local models,
with real HTTP and throwaway data.

python tools/check_quiz_prep_timing.py [label]

Asks the questions one after another, each as soon as the previous answer
is complete (so a quiz is prepared while the next answer is written, as
when a learner keeps studying). For every answer it records when its first
and last levels arrived, the preparation states the page would see (polled
every second), how long until the quiz was READY, and then how long opening
the ready quiz takes. Writes evaluation/quiz_prep_timing[-label].json.
"""

import http.client
import json
import os
import subprocess
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = 8004
QUESTIONS = ["What is a lambda function in Python?", "What is recursion in Java?", "What is photosynthesis?"]
DONE = ("READY", "NOT_ELIGIBLE")
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
COOKIE = {"value": None}


def request(method, path, body=None, timeout=900):
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=timeout)
    headers = {"Content-Type": "application/json"}
    if COOKIE["value"]:
        headers["Cookie"] = COOKIE["value"]
    conn.request(method, path, body=json.dumps(body) if body is not None else None, headers=headers)
    return conn, conn.getresponse()


def answer(question):
    """Streams one answer to its end; the times of its first and last levels."""
    started = time.time()
    conn, reply = request("POST", "/generate/stream", {"topic": question,
                                                       "preferences": {"level": "beginner", "style": "simple"}})
    if not COOKIE["value"]:
        COOKIE["value"] = (reply.getheader("Set-Cookie") or "").split(";")[0]
    event, result = None, {"question": question}
    while True:
        line = reply.fp.readline()
        if not line:
            break
        line = line.decode("utf-8", "replace").strip()
        if line.startswith("event:"):
            event = line.split(":", 1)[1].strip()
        elif line.startswith("data:") and event == "variant" and "first_level_s" not in result:
            result["interaction_id"] = json.loads(line[5:])["interaction"]["interaction_id"]
            result["first_level_s"] = round(time.time() - started, 1)
        elif line.startswith("data:") and event == "result":
            result["all_levels_s"] = round(time.time() - started, 1)
            result["levels"] = (json.loads(line[5:]) or {}).get("levels")
    result["answer_done_at"] = time.time()
    print(f"   answer: first level {result.get('first_level_s')} s, all levels {result.get('all_levels_s')} s",
          flush=True)
    return result


def watch(result, deadline_s=1200):
    """Polls the preparation state every second, as the page does (more often)."""
    path = f"/learning/quiz/status?interaction_id={result['interaction_id']}&level=beginner"
    transitions, last = [], None
    until = time.time() + deadline_s
    while time.time() < until:
        _, reply = request("GET", path, timeout=30)
        prep = json.loads(reply.read()).get("prep") or {}
        if prep.get("state") != last:
            last = prep.get("state")
            transitions.append({"state": last, "after_answer_s": round(time.time() - result["answer_done_at"], 1),
                                "facts": prep.get("facts"), "attempts": prep.get("attempts")})
            print(f"   [{result['question'][:30]}] {last} at +{transitions[-1]['after_answer_s']} s "
                  f"(facts {prep.get('facts')})", flush=True)
        if last in DONE or (last == "FAILED" and not prep.get("retrying")):
            break
        time.sleep(1)
    result["states"] = transitions
    result["final_state"] = last


def main():
    label = sys.argv[1] if len(sys.argv) > 1 else ""
    folder = tempfile.mkdtemp(prefix="nexora-quiz-prep-")
    env = {**os.environ, "NEXORA_FASTAPI_PORT": str(PORT), "NEXORA_HISTORY_PATH": os.path.join(folder, "h.db"),
           "NEXORA_LEARNERS_PATH": os.path.join(folder, "l.db"), "NEXORA_COURSES_PATH": os.path.join(folder, "c.db"),
           "NEXORA_SECRET_KEY": "timing-" + "x" * 40}
    log = open(os.path.join(folder, "server.log"), "w")
    server = subprocess.Popen([sys.executable, os.path.join(ROOT, "backend", "fastapi_app.py")], env=env,
                              stdout=log, stderr=subprocess.STDOUT)
    results, watchers = [], []
    try:
        for _ in range(240):
            try:
                c, r = request("GET", "/health", timeout=5)
                if r.status == 200 and json.loads(r.read()).get("llm", {}).get("available"):
                    break
            except OSError:
                pass
            time.sleep(1)
        for question in QUESTIONS:
            print(question, flush=True)
            result = answer(question)
            results.append(result)
            if result.get("interaction_id"):
                watcher = threading.Thread(target=watch, args=(result,))
                watcher.start()
                watchers.append(watcher)
        for watcher in watchers:
            watcher.join()
        # open every ready quiz: only reads it from storage
        for result in results:
            states = {t["state"]: t["after_answer_s"] for t in result.get("states", [])}
            prep_started = states.get("PREPARING")
            if "READY" in states:
                result["ready_after_answer_s"] = states["READY"]
                if prep_started is not None:
                    result["preparing_s"] = round(states["READY"] - prep_started, 1)
                t = time.time()
                _, reply = request("POST", "/learning/quiz", {"interaction_id": result["interaction_id"],
                                                             "level": "beginner"})
                body = json.loads(reply.read() or b"{}")
                result["open_ms"] = round(1000 * (time.time() - t))
                result["open_http"] = reply.status
                quiz = body.get("quiz") or {}
                result["questions"] = len(quiz.get("questions") or [])
                result["material_levels"] = quiz.get("material_levels")
                generator = quiz.get("generator") or {}
                result.update({k: generator.get(k) for k in ("model_calls", "facts_found", "seconds")})
            print(f"{result['question']}: final {result.get('final_state')}, ready +{result.get('ready_after_answer_s')} s "
                  f"after the answer, preparing {result.get('preparing_s')} s, opened in {result.get('open_ms')} ms "
                  f"(HTTP {result.get('open_http')}), {result.get('questions')} questions", flush=True)
            result.pop("answer_done_at", None)
    finally:
        server.terminate()
    name = f"quiz_prep_timing{'-' + label if label else ''}.json"
    with open(os.path.join(ROOT, "evaluation", name), "w", encoding="utf-8") as handle:
        json.dump(results, handle, indent=2, ensure_ascii=False)
    print(f"wrote evaluation/{name}; server log: {log.name}")


if __name__ == "__main__":
    main()
