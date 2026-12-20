"""Scenario E on the real local models, in ONE real server (FastAPI, HTTP):
a course is being prepared in the background (P4) when a learner asks a
question (P0), a content check is requested while the answer is written (P1),
and the answer's quiz is prepared afterwards (P3). Measures what the learner
waits for, whether the course job was stopped and resumed without losing or
duplicating work, and the scheduler's own metrics.

python tools/check_mixed_workload.py [course id]   (default ui-ux-design)

Uses the app's course database (the prepared lessons are kept: they are real
preparation work) and a throwaway history. First a baseline question with
nothing else running, then the mixed run. Writes evaluation/mixed_workload.json.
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
PORT = 8005
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
COOKIE = {"value": None}


def request(method, path, body=None, timeout=900):
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=timeout)
    headers = {"Content-Type": "application/json"}
    if COOKIE["value"]:
        headers["Cookie"] = COOKIE["value"]
    conn.request(method, path, body=json.dumps(body) if body is not None else None, headers=headers)
    reply = conn.getresponse()
    return reply


def get(path):
    reply = request("GET", path, timeout=60)
    return reply.status, json.loads(reply.read() or b"{}")


def ask(question, on_first=None):
    started = time.time()
    reply = request("POST", "/generate/stream", {"topic": question,
                                                 "preferences": {"level": "beginner", "style": "simple"}})
    if not COOKIE["value"]:
        COOKIE["value"] = (reply.getheader("Set-Cookie") or "").split(";")[0]
    event, out = None, {"question": question}
    while True:
        line = reply.fp.readline()
        if not line:
            break
        line = line.decode("utf-8", "replace").strip()
        if line.startswith("event:"):
            event = line.split(":", 1)[1].strip()
        elif line.startswith("data:") and event == "variant" and "first_level_s" not in out:
            out["first_level_s"] = round(time.time() - started, 1)
            out["interaction_id"] = json.loads(line[5:])["interaction"]["interaction_id"]
            if on_first:
                threading.Thread(target=on_first, daemon=True).start()
        elif line.startswith("data:") and event == "result":
            out["all_levels_s"] = round(time.time() - started, 1)
    out["done_at"] = time.time()
    print(f"  {question}: first level {out.get('first_level_s')} s, all levels {out.get('all_levels_s')} s", flush=True)
    return out


def quiz_ready(interaction_id, since, limit=900):
    until = time.time() + limit
    while time.time() < until:
        _, body = get(f"/learning/quiz/status?interaction_id={interaction_id}&level=beginner")
        state = (body.get("prep") or {}).get("state")
        if state in ("READY", "NOT_ELIGIBLE") or (state == "FAILED" and not body["prep"].get("retrying")):
            return state, round(time.time() - since, 1)
        time.sleep(2)
    return "TIMEOUT", None


def lessons(course):
    _, body = get(f"/api/v1/admin/course-prep/{course}")
    return body.get("lessons", [])


def main():
    course = sys.argv[1] if len(sys.argv) > 1 else "ui-ux-design"
    folder = tempfile.mkdtemp(prefix="nexora-mixed-")
    env = {**os.environ, "NEXORA_FASTAPI_PORT": str(PORT), "NEXORA_HISTORY_PATH": os.path.join(folder, "h.db"),
           "NEXORA_LEARNERS_PATH": os.path.join(folder, "l.db"), "NEXORA_SECRET_KEY": "mixed-" + "x" * 40,
           # the course job starts when this test asks for it, after the baseline
           "NEXORA_COURSE_PREP": "0"}
    log = open(os.path.join(folder, "server.log"), "w")
    server = subprocess.Popen([sys.executable, os.path.join(ROOT, "backend", "fastapi_app.py")], env=env,
                              stdout=log, stderr=subprocess.STDOUT)
    report = {"course": course}
    try:
        for _ in range(240):
            try:
                status, body = get("/health")
                if status == 200 and body.get("llm", {}).get("available"):
                    break
            except OSError:
                pass
            time.sleep(1)
        # ---- baseline: a question with nothing else running ----
        print("baseline (nothing else running):", flush=True)
        report["baseline"] = ask("What is a linked list in programming?")

        # ---- the course is being prepared ----
        reply = request("POST", f"/api/v1/admin/course-prep/{course}")
        report["queued"] = json.loads(reply.read()).get("queued")
        print(f"{course}: {report['queued']} lessons queued; waiting until one is being written", flush=True)
        while not any(l["state"] == "GENERATING" for l in lessons(course)):
            time.sleep(2)
        time.sleep(30)                                   # the course job is in the middle of a lesson
        before = {(l["module_id"], l["lesson_id"]): l for l in lessons(course)}
        _, metrics_before = get("/api/v1/admin/metrics")

        # ---- a learner asks; a content check while it is written ----
        check = {}

        def content_check():
            t = time.time()
            reply = request("POST", "/api/v1/content-checks",
                            {"text": "Binary search works on sorted lists. It always checks every element one by one.",
                             "corrections": True})
            body = json.loads(reply.read() or b"{}")
            check.update(status=reply.status, seconds=round(time.time() - t, 1), verdict=body.get("verdict"),
                         summary=body.get("summary"), error=body.get("error"))
            print(f"  content check: HTTP {reply.status} in {check['seconds']} s, {body.get('verdict')}", flush=True)

        print("mixed run:", flush=True)
        report["mixed"] = ask("What is a binary search algorithm?", on_first=content_check)
        while not check:
            time.sleep(1)
        report["content_check"] = check
        state, after_s = quiz_ready(report["mixed"]["interaction_id"], report["mixed"]["done_at"])
        report["quiz"] = {"state": state, "ready_after_answer_s": after_s}
        print(f"  quiz: {state} {after_s} s after the answer", flush=True)

        # ---- the course job resumes ----
        t = time.time()
        ready_before = sum(1 for l in before.values() if l["state"] == "READY")
        while time.time() - t < 900:
            now = lessons(course)
            if sum(1 for l in now if l["state"] == "READY") > ready_before:
                break
            time.sleep(5)
        report["course_resumed_s"] = round(time.time() - t, 1)
        after = lessons(course)
        _, metrics = get("/api/v1/admin/metrics")
        report["course_lessons_after"] = [{k: l[k] for k in ("lesson_id", "state", "attempts", "seconds")} for l in after
                                          if l["state"] not in ("NOT_STARTED", "QUEUED") or l["attempts"]]
        report["course_lessons_ready"] = sum(1 for l in after if l["state"] == "READY")
        report["duplicate_rows"] = len(after) - len({(l["module_id"], l["lesson_id"]) for l in after})
        report["attempts_counted_for_preemption"] = [l["lesson_id"] for l in after if l["attempts"]
                                                     and "misleading" not in (l["error"] or "")
                                                     and "levels" not in (l["error"] or "")]
        report["scheduler"] = metrics["scheduler"]
        report["course_prep_stats"] = metrics["queues"]["course_preparation"]["stats"]
        report["machine"] = metrics["machine"]
        report["scheduler_before"] = metrics_before["scheduler"]
        print(f"course: resumed and finished a lesson {report['course_resumed_s']} s later; "
              f"stats {report['course_prep_stats']}; duplicates {report['duplicate_rows']}", flush=True)
    finally:
        server.terminate()
    with open(os.path.join(ROOT, "evaluation", "mixed_workload.json"), "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2, ensure_ascii=False)
    print(f"wrote evaluation/mixed_workload.json; server log {log.name}")


if __name__ == "__main__":
    main()
