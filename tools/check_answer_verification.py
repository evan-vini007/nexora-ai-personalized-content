"""What reaches the reliability page for real answers (local models, no browser).

python tools/check_answer_verification.py ["question" ...]

Runs POST /generate in-process on throwaway databases and prints, per
answer: the generator, claims, per-claim verdicts, the reliability block
and the validation report that the page renders. Then it verifies a
planted false statement through the same path the page uses for a
claim-assessment question.
"""

import json
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="nexora-verify-")
os.environ["NEXORA_HISTORY_PATH"] = os.path.join(TMP, "history.db")
os.environ["NEXORA_LEARNERS_PATH"] = os.path.join(TMP, "learners.db")
sys.path.insert(0, os.path.join(ROOT, "backend"))

import app as nexora  # noqa: E402

QUESTIONS = sys.argv[1:] or [
    "What is photosynthesis?",
    "The Sun orbits the Earth once a year. Is that true?",
]


def show(body):
    variant = body
    level = (body.get("preferences") or {}).get("level")
    if body.get("variants") and level in body["variants"]:
        variant = {**body, **(body["variants"][level] or {})}
    rel = variant.get("reliability") or {}
    print("keys:", sorted(k for k in variant if k not in ("content",)))
    print("generator:", (variant.get("generator") or {}).get("backend"), (variant.get("generator") or {}).get("model"))
    claims = (variant.get("claims") or {}).get("claims") or []
    print(f"claims: {len(claims)}")
    for c in claims[:12]:
        print(f"   [{c.get('status')}] s={c.get('support_score')} c={c.get('contradiction_score')} :: {c.get('text', '')[:90]}")
    ver = variant.get("verification") or {}
    print("verification:", {k: ver.get(k) for k in ("available", "counts", "error", "model")})
    print("reliability:", json.dumps({k: rel.get(k) for k in list(rel)[:20]}, default=str)[:900])
    val = rel.get("validation") or variant.get("validation")
    print("validation:", {k: (val or {}).get(k) for k in ("verdict", "decision", "reliability_score",
                                                          "hallucination_probability", "claims_decided",
                                                          "claims_total", "recommended_action")})
    content = variant.get("content")
    text = content.get("content") if isinstance(content, dict) else str(content or "")
    print("answer opens:", text[:160].replace("\n", " | "))
    statement = (body.get("input_claim_analysis") or {}).get("evidence_check")
    if statement:
        print("user statement checked:", statement.get("text"), "->", statement.get("status"),
              "|", statement.get("reason"))


def main():
    nexora.warm_up_models()
    client = nexora.app.test_client()
    for question in QUESTIONS:
        print(f"\n===== {question}")
        started = time.time()
        reply = client.post("/generate", json={"topic": question, "level": "intermediate", "style": "simple"})
        body = reply.get_json()
        print(f"HTTP {reply.status_code} in {time.time() - started:.0f} s")
        if reply.status_code != 200:
            print(body)
            continue
        show(body)


if __name__ == "__main__":
    main()
