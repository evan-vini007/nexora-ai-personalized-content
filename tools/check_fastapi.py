"""The final-round brief's Tests 1-7 against the FastAPI server, with the real
local models (Ollama + the NLI verifier), over HTTP.

python tools/check_fastapi.py [test numbers, e.g. 1 7]

Starts backend/fastapi_app.py on port 8001 with throwaway databases (the real
data/ folder is not touched), runs each test, prints what happened and writes
evaluation/fastapi_checks.json and .md. Nothing is assumed: every line
reports the actual response. Slow (each answer is written at three levels).
"""

import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = 8001
BASE = f"http://127.0.0.1:{PORT}"
MISLEADING = "Java recursion is 100% guaranteed to be faster than loops and can never cause memory problems."
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

RESULTS = []
ONLY = set(sys.argv[1:])          # e.g. {"1", "7"}; empty: every test


def wanted(number):
    return not ONLY or str(number) in ONLY


def call(method, path, body=None, timeout=1200):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(BASE + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"})
    started = time.time()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as reply:
            return reply.status, json.load(reply), round(time.time() - started, 1)
    except urllib.error.HTTPError as error:
        return error.code, json.load(error), round(time.time() - started, 1)


def record(test, name, passed, details):
    RESULTS.append({"test": test, "check": name, "passed": bool(passed), "details": details})
    print(f"{'PASS' if passed else 'FAIL'}  {test} {name}  {json.dumps(details, ensure_ascii=False)[:300]}",
          flush=True)


def shown(body):
    return body["variants"][body["selected_level"]]


def summary(body, seconds):
    variant = shown(body)
    understanding = body.get("understanding") or variant.get("understanding") or {}
    reliability = variant.get("reliability") or {}
    counts = ((variant.get("verification") or {}).get("counts")
              or (variant.get("claims") or {}).get("counts") or {})
    return {"seconds": seconds, "intent": understanding.get("intent"), "subject": understanding.get("subject"),
            "generator": (variant.get("generator") or {}).get("backend"),
            "preferences": body.get("preferences"), "levels": sorted(body.get("variants") or {}),
            "reliability_score": body.get("reliability_score"), "risk_level": body.get("risk_level"),
            "verdict": (reliability.get("validation") or {}).get("verdict"), "claim_counts": counts,
            "contradicted_claims": [c.get("text") for c in (variant.get("claims") or {}).get("claims") or []
                                    if c.get("status") == "CONTRADICTED"],
            "self_contradictions": len(variant.get("consistency") or []) if isinstance(variant.get("consistency"), list)
                                   else len((variant.get("consistency") or {}).get("conflicts") or []),
            "input_claim": {k: (body.get("input_claim_analysis") or {}).get(k) for k in ("claim_detected", "risk", "issues")},
            "input_evidence": ((body.get("input_claim_analysis") or {}).get("evidence_check") or {}).get("status"),
            "answer_start": str((variant.get("content") or {}).get("content") or "")[:240].replace("\n", " ")}


def text_of(body):
    return str((shown(body).get("content") or {}).get("content") or "").lower()


def run():
    status, body, _ = call("GET", "/health")
    record("setup", "health", status == 200 and body["llm"]["available"],
           {"llm": body.get("llm", {}).get("state"), "verifier": body.get("verifier", {}).get("installed")})

    # Test 1 - a normal question
    if wanted(1):
        test_1()
    if wanted(2) or wanted(5):
        test_2_5()
    if wanted(3) or wanted(6):
        test_3()
    if wanted(4):
        test_4()
    if wanted(6):
        test_6()
    if wanted(7):
        test_7()


def test_1():
    status, body, seconds = call("POST", "/generate", {"topic": "What is recursion in Java?",
                                                       "preferences": {"level": "beginner", "style": "simple"}})
    s = summary(body, seconds) if status == 200 else body
    record("Test 1", "normal question answered by the local model", status == 200 and s["generator"] == "ollama", s)
    if status == 200:
        record("Test 1", "topic is recursion", "recursion" in str(s["subject"]).lower() and "recursion" in text_of(body),
               {"subject": s["subject"]})
        record("Test 1", "a question raises no input claim", s["input_claim"]["claim_detected"] is False, s["input_claim"])


def test_2_5():
    # an exaggerated claim (no preferences: the defaults, Test 5 too)
    status, body, seconds = call("POST", "/generate", {"topic": MISLEADING})
    s = summary(body, seconds) if status == 200 else body
    record("Test 2", "answered", status == 200, s)
    if status == 200:
        issues = " ".join(s["input_claim"]["issues"] or []).lower()
        record("Test 2", "input flagged: certainty, absolute claim, number",
               s["input_claim"]["claim_detected"] and "certainty" in issues and "absolute" in issues
               and "numerical" in issues, s["input_claim"])
        record("Test 2", "input checked against evidence", s["input_evidence"] is not None,
               {"input_evidence": s["input_evidence"]})
        record("Test 2", "topic stays Java recursion", "recursion" in str(s["subject"]).lower()
               and "recursion" in text_of(body), {"subject": s["subject"]})
        record("Test 2", "reliability is the answer's own (from its claims)",
               body["reliability_score"] == shown(body)["reliability"]["reliability_score"],
               {"reliability_score": s["reliability_score"], "risk_level": s["risk_level"], "verdict": s["verdict"]})
        record("Test 5", "no preferences: the defaults", body["preferences"] == {"level": "beginner", "style": "simple",
                                                                                  "interests": []}, body["preferences"])


def test_3():
    # another topic (also Test 6: intermediate, story-based)
    status, body, seconds = call("POST", "/generate", {"topic": "Explain machine learning.",
                                                       "preferences": {"level": "intermediate", "style": "story"}})
    s = summary(body, seconds) if status == 200 else body
    record("Test 3", "answered", status == 200, s)
    if status == 200:
        record("Test 3", "topic is machine learning, no switch",
               "machine learning" in (str(s["subject"]) + text_of(body)).lower() and "recursion" not in text_of(body),
               {"subject": s["subject"]})
        record("Test 6", "intermediate + story-based kept",
               body["preferences"]["level"] == "intermediate" and body["preferences"]["style"] == "story-based",
               body["preferences"])


def test_4():
    # empty and invalid input
    for name, payload in [("empty topic", {"topic": ""}), ("missing topic", {}),
                          ("unknown level", {"topic": "Q?", "preferences": {"level": "expert"}})]:
        status, body, _ = call("POST", "/generate", payload, timeout=30)
        record("Test 4", f"{name}: 422 with a message", status == 422 and body.get("status") == "error",
               {"status": status, "message": body.get("message")})


def test_6():
    # more learners (advanced visual, practical with an interest)
    for preferences, expected in [({"level": "advanced", "style": "visual"}, ("advanced", "visual")),
                                  ({"level": "beginner", "style": "practical", "interests": ["Sports"]},
                                   ("beginner", "practical"))]:
        status, body, seconds = call("POST", "/generate", {"topic": "What is inheritance in Java?",
                                                           "preferences": preferences})
        s = summary(body, seconds) if status == 200 else body
        ok = (status == 200 and (body["preferences"]["level"], body["preferences"]["style"]) == expected
              and len(body["variants"]) == 3)
        record("Test 6", f"{expected[0]} + {expected[1]}", ok, s)


def test_7():
    # suspicious content and statements, checked on their own; "not trustworthy"
    # and "contradicted" are separate checks: unverifiable is not caught
    for false_text in ["Python was created by James Gosling and first released in 1975. "
                       "Python is a high-level programming language.",
                       "Water boils at 50 degrees Celsius at sea level.",
                       "The Pacific Ocean is the smallest ocean on Earth."]:
        status, body, seconds = call("POST", "/analyze/content", {"response_text": false_text})
        contradicted = [s["text"] for s in body.get("flagged_spans", []) if s.get("type") == "contradicted"]
        details = {"text": false_text[:60], "seconds": seconds, "verdict": body.get("verdict"),
                   "contradicted": contradicted, "hallucination_probability": body.get("hallucination_probability")}
        record("Test 7", "false content not called trustworthy", status == 200 and body.get("verdict") != "trustworthy",
               details)
        record("Test 7", "false claim contradicted by evidence", status == 200 and bool(contradicted), details)
    status, body, seconds = call("POST", "/analyze/content", {
        "response_text": "Photosynthesis is the process by which plants use sunlight to make food from "
                         "carbon dioxide and water."})
    record("Test 7", "true content not flagged as false", status == 200 and not [
        s for s in body.get("flagged_spans", []) if s.get("type") == "contradicted"],
        {"seconds": seconds, "verdict": body.get("verdict")})
    status, body, seconds = call("POST", "/analyze/input", {"text": MISLEADING})
    record("Test 7", "statement: wording and evidence", status == 200 and body["wording"]["claim_detected"]
           and body["evidence_check"] is not None,
           {"seconds": seconds, "wording": body.get("wording", {}).get("issues"),
            "evidence_verdict": (body.get("evidence_check") or {}).get("verdict")})


def write_report():
    os.makedirs(os.path.join(ROOT, "evaluation"), exist_ok=True)
    with open(os.path.join(ROOT, "evaluation", "fastapi_checks.json"), "w", encoding="utf-8") as handle:
        json.dump(RESULTS, handle, indent=2, ensure_ascii=False)
    passed = sum(r["passed"] for r in RESULTS)
    lines = ["# FastAPI checks with the real local models", "",
             f"`python tools/check_fastapi.py`: {passed}/{len(RESULTS)} checks passed "
             f"({time.strftime('%Y-%m-%d')}, qwen2.5:3b + NLI verifier, throwaway databases).", "",
             "| Test | Check | Result | Details |", "|---|---|---|---|"]
    for r in RESULTS:
        details = json.dumps(r["details"], ensure_ascii=False).replace("|", "\\|")
        lines.append(f"| {r['test']} | {r['check']} | {'PASS' if r['passed'] else 'FAIL'} | {details[:400]} |")
    with open(os.path.join(ROOT, "evaluation", "fastapi_checks.md"), "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    print(f"\n{passed}/{len(RESULTS)} passed; wrote evaluation/fastapi_checks.json and .md")
    return passed == len(RESULTS)


def main():
    folder = tempfile.mkdtemp(prefix="nexora-fastapi-check-")
    env = {**os.environ, "NEXORA_FASTAPI_PORT": str(PORT),
           "NEXORA_HISTORY_PATH": os.path.join(folder, "history.db"),
           "NEXORA_LEARNERS_PATH": os.path.join(folder, "learners.db"),
           "NEXORA_COURSES_PATH": os.path.join(folder, "courses.db"),
           "NEXORA_SECRET_KEY": "check-" + "x" * 40}
    log = open(os.path.join(folder, "server.log"), "w")
    server = subprocess.Popen([sys.executable, os.path.join(ROOT, "backend", "fastapi_app.py")], env=env,
                              stdout=log, stderr=subprocess.STDOUT)
    try:
        for _ in range(240):
            try:
                if call("GET", "/health", timeout=5)[0] == 200:
                    break
            except OSError:
                time.sleep(1)
        else:
            raise RuntimeError(f"the server did not start; see {log.name}")
        run()
    finally:
        server.terminate()
    sys.exit(0 if write_report() else 1)


if __name__ == "__main__":
    main()
