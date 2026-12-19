"""How long a quiz takes in the real situation: requested as soon as the
first level of an answer is shown, while the other levels are still being
written in the background. Real local models, real HTTP, throwaway data.

python tools/check_quiz_timing.py [label]

Writes evaluation/quiz_timing[-label].json and prints, per question: when
the first level arrived, how long the quiz took, its outcome (questions or
the message), the model calls, and the facts found.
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
PORT = 8003
QUESTIONS = ["What is a lambda function in Python?", "What is recursion in Java?", "What is photosynthesis?"]
sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def request(method, path, body=None, timeout=900, cookie=None):
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=timeout)
    headers = {"Content-Type": "application/json"}
    if cookie:
        headers["Cookie"] = cookie
    conn.request(method, path, body=json.dumps(body) if body is not None else None, headers=headers)
    return conn, conn.getresponse()


def first_level_then_quiz(question):
    """Streams the answer; at its first level, asks for the quiz (the stream goes on)."""
    started = time.time()
    conn, reply = request("POST", "/generate/stream", {"topic": question,
                                                       "preferences": {"level": "beginner", "style": "simple"}})
    cookie = (reply.getheader("Set-Cookie") or "").split(";")[0]
    event, result = None, {"question": question}
    quiz_thread = None

    def take_quiz(interaction_id):
        t = time.time()
        qconn, qreply = request("POST", "/learning/quiz", {"interaction_id": interaction_id, "level": "beginner"},
                                cookie=cookie)
        body = json.loads(qreply.read() or b"{}")
        result["quiz_seconds"] = round(time.time() - t, 1)
        result["quiz_http"] = qreply.status
        result["quiz_status"] = body.get("status")
        quiz = body.get("quiz") or {}
        result["questions"] = len(quiz.get("questions") or [])
        result["message"] = body.get("message")
        generator = quiz.get("generator") or {}
        result.update({k: generator.get(k) for k in ("model_calls", "facts_found", "planned", "seconds")})
        result["material_levels"] = quiz.get("material_levels")
        result["kind"] = quiz.get("assessment_kind") or ("combined" if quiz.get("combined") else "answer")
        print(f"   quiz: {result['quiz_seconds']} s, {result['questions']} questions, status {result['quiz_status']}, "
              f"calls {result.get('model_calls')}, facts {result.get('facts_found')}, {result['message'] or ''}",
              flush=True)

    while True:
        line = reply.fp.readline()
        if not line:
            break
        line = line.decode("utf-8", "replace").strip()
        if line.startswith("event:"):
            event = line.split(":", 1)[1].strip()
        elif line.startswith("data:") and event == "variant" and quiz_thread is None:
            data = json.loads(line[5:])
            result["first_level_seconds"] = round(time.time() - started, 1)
            print(f"   first level after {result['first_level_seconds']} s; asking for the quiz now", flush=True)
            quiz_thread = threading.Thread(target=take_quiz, args=(data["interaction"]["interaction_id"],))
            quiz_thread.start()
        elif line.startswith("data:") and event == "result":
            result["all_levels_seconds"] = round(time.time() - started, 1)
    if quiz_thread:
        quiz_thread.join()
    return result


def main():
    label = sys.argv[1] if len(sys.argv) > 1 else ""
    folder = tempfile.mkdtemp(prefix="nexora-quiz-timing-")
    env = {**os.environ, "NEXORA_FASTAPI_PORT": str(PORT), "NEXORA_HISTORY_PATH": os.path.join(folder, "h.db"),
           "NEXORA_LEARNERS_PATH": os.path.join(folder, "l.db"), "NEXORA_COURSES_PATH": os.path.join(folder, "c.db"),
           "NEXORA_SECRET_KEY": "timing-" + "x" * 40}
    log = open(os.path.join(folder, "server.log"), "w")
    server = subprocess.Popen([sys.executable, os.path.join(ROOT, "backend", "fastapi_app.py")], env=env,
                              stdout=log, stderr=subprocess.STDOUT)
    results = []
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
            results.append(first_level_then_quiz(question))
    finally:
        server.terminate()
    name = f"quiz_timing{'-' + label if label else ''}.json"
    with open(os.path.join(ROOT, "evaluation", name), "w", encoding="utf-8") as handle:
        json.dump(results, handle, indent=2, ensure_ascii=False)
    print(f"wrote evaluation/{name}; server log: {log.name}")


if __name__ == "__main__":
    main()
