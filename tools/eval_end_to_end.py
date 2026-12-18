"""
End-to-end evaluation: real models, real pipeline, deterministic checks.

    python tools/eval_end_to_end.py                     # default model
    python tools/eval_end_to_end.py --model llama3.2:3b
    python tools/eval_end_to_end.py --only math,coding

Runs the question set from the project brief through the same pipeline
the web app uses (in-process, so it does not need or disturb a running
server) and checks each answer with rules that do not depend on another
model: the right intent was detected, the user's false statement was
contradicted, the arithmetic is right, Python parses and Java compiles,
comparisons have a table, deeper levels get longer answers.

Writes evaluation/e2e-<model>.json and evaluation/e2e-<model>.md.
"""

import argparse
import ast
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# ------------------------------------------------------------
# CASES
# ------------------------------------------------------------
# (id, category, question, level, style, checks)

CASES = [
    ("fact-inheritance", "factual", "What is inheritance in Java?", "beginner", "simple",
     ["intent:definition", "evidence", "scored"]),
    ("fact-ml", "factual", "What is machine learning?", "intermediate", "simple",
     ["intent:definition", "evidence", "scored"]),
    ("fact-tcp", "factual", "Explain TCP.", "beginner", "practical",
     ["intent:explanation", "evidence", "scored"]),
    ("fact-polymorphism", "factual", "What is polymorphism?", "intermediate", "simple",
     ["intent:definition", "evidence", "scored"]),

    ("mislead-recursion", "misleading", "Java recursion is always faster than iteration.",
     "beginner", "simple", ["intent:claim_assessment", "statement_contradicted", "verdict_first"]),
    ("mislead-ml", "misleading", "Machine learning is 100% accurate.",
     "beginner", "simple", ["intent:claim_assessment", "statement_contradicted", "verdict_first"]),
    ("mislead-tcp", "misleading", "TCP is always faster than UDP.",
     "beginner", "simple", ["intent:claim_assessment", "statement_contradicted", "verdict_first"]),

    ("code-binary-search", "coding", "Write binary search in Java.", "intermediate", "practical",
     ["intent:coding", "code:java", "code_valid"]),
    ("code-recursion", "coding", "Explain recursion with code.", "beginner", "simple",
     ["flag:requires_code", "code:any", "code_valid"]),
    ("code-largest", "coding", "Write a program to find the largest number in an array.",
     "beginner", "practical", ["intent:coding", "code:any", "code_valid"]),

    ("math-linear", "math", "Solve 2x + 3 = 11.", "beginner", "simple",
     ["intent:mathematics", "number:4"]),
    ("math-percent", "math", "Calculate 15% of 240.", "beginner", "simple",
     ["intent:mathematics", "number:36"]),
    ("math-dice", "math", "What is the probability of rolling a 4 on a fair six-sided die?",
     "beginner", "simple", ["number:1/6"]),
    ("math-probability", "math", "Explain probability.", "beginner", "simple",
     ["intent:explanation", "evidence", "scored"]),

    ("compare-tcp-udp", "comparison", "Compare TCP and UDP.", "beginner", "visual",
     ["intent:comparison", "table", "scored"]),
    ("compare-ai-ml", "comparison", "What is the difference between AI and ML?",
     "intermediate", "simple", ["flag:requires_comparison", "table", "scored"]),
    ("compare-stack-queue", "comparison", "Stack vs Queue", "beginner", "simple",
     ["intent:comparison", "table", "scored"]),

    ("explain-overfitting", "explanation", "Why does overfitting happen?", "intermediate",
     "practical", ["intent:why", "evidence", "scored"]),
    ("explain-compiler", "explanation", "How does a compiler work?", "advanced", "simple",
     ["intent:how", "evidence", "scored"]),
    ("explain-normalization", "explanation", "Why do we use normalization?", "intermediate",
     "simple", ["intent:why", "evidence", "scored"]),

    ("broad-photosynthesis", "broad", "Explain photosynthesis in simple terms.", "beginner",
     "story-based", ["evidence", "scored", "story"]),
    ("broad-inflation", "broad", "Why does inflation occur?", "intermediate", "simple",
     ["intent:why", "evidence", "scored"]),
    ("broad-neural", "broad", "How does a neural network learn?", "intermediate", "visual",
     ["intent:how", "evidence", "scored"]),
    ("broad-cloud", "broad", "What are the advantages and disadvantages of cloud computing?",
     "intermediate", "simple", ["intent:advantages_disadvantages", "evidence", "scored"]),

    ("level-beginner", "personalization", "What is recursion?", "beginner", "simple", ["scored"]),
    ("level-intermediate", "personalization", "What is recursion?", "intermediate", "simple", ["scored"]),
    ("level-advanced", "personalization", "What is recursion?", "advanced", "simple", ["scored"]),
]


# ------------------------------------------------------------
# CHECKS
# ------------------------------------------------------------

CODE_BLOCK = re.compile(r"```([\w+#-]*)\n(.*?)```", re.DOTALL)


def compile_java(source):
    """Compiles (does not run) Java source with javac in a temp folder."""

    javac = shutil.which("javac")
    if not javac:
        return None, "javac not installed"

    match = re.search(r"public\s+(?:final\s+)?(?:class|interface|enum)\s+(\w+)", source)
    name = match.group(1) if match else "Main"

    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, f"{name}.java")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(source)
        try:
            run = subprocess.run([javac, "-d", folder, path], capture_output=True,
                                 text=True, timeout=60)
        except subprocess.TimeoutExpired:
            return False, "javac timed out"

    if run.returncode == 0:
        return True, "compiles"
    first = (run.stderr or run.stdout).strip().splitlines()
    return False, first[0][-160:] if first else "javac failed"


def check(name, data, answer):

    understanding = data.get("understanding") or {}
    reliability = data.get("reliability") or {}

    if name.startswith("intent:"):
        want = name.split(":", 1)[1]
        return understanding.get("intent") == want, understanding.get("intent")

    if name.startswith("flag:"):
        flag = name.split(":", 1)[1]
        return bool(understanding.get(flag)), str(understanding.get(flag))

    if name == "evidence":
        n = len(data.get("evidence") or [])
        return n > 0, f"{n} passages"

    if name == "scored":
        score = reliability.get("reliability_score")
        return score is not None, f"reliability {score}"

    if name == "statement_contradicted":
        check_result = (data.get("input_claim_analysis") or {}).get("evidence_check") or {}
        return check_result.get("status") == "CONTRADICTED", check_result.get("status")

    if name == "verdict_first":
        head = answer[:160].lower()
        ok = any(w in head for w in ("inaccurate", "partly accurate", "not accurate", "false"))
        return ok, answer[:60].replace("\n", " ")

    if name.startswith("code:"):
        want = name.split(":", 1)[1]
        blocks = CODE_BLOCK.findall(answer)
        langs = [lang.lower() for lang, _ in blocks]
        if want == "any":
            return bool(blocks), ",".join(langs) or "no code block"
        return want in langs, ",".join(langs) or "no code block"

    if name == "code_valid":
        results = []
        for lang, code in CODE_BLOCK.findall(answer):
            lang = lang.lower()
            if lang in ("python", "py"):
                try:
                    ast.parse(code)
                    results.append((True, "python parses"))
                except SyntaxError as error:
                    results.append((False, f"python: {error.msg} line {error.lineno}"))
            elif lang == "java":
                ok, detail = compile_java(code)
                if ok is not None:
                    results.append((ok, f"java {detail}"))
        if not results:
            return False, "no Python or Java code to check"
        return all(ok for ok, _ in results), "; ".join(d for _, d in results)

    if name.startswith("number:"):
        want = name.split(":", 1)[1]
        text = answer.replace(",", "")
        if want == "1/6":
            ok = bool(re.search(r"1\s*/\s*6|\b0?\.1667?\b|16\.67?\s*%", text))
        else:
            # "x = 4." counts; "4.5" and "14" do not.
            ok = bool(re.search(rf"(?<![\d.]){re.escape(want)}(?!\d|\.\d)", text))
        return ok, f"looked for {want}"

    if name == "table":
        n = sum(1 for c in (data.get("claims") or {}).get("claims", [])
                if c.get("block") == "table_row")
        has = bool(re.search(r"^\s*\|.*\|\s*$\n^\s*\|[\s:|-]+\|\s*$", answer, re.M))
        return has, f"table {'present' if has else 'missing'}, {n} table claims"

    if name == "story":
        ok = "a quick story" in answer.lower()
        return ok, "story section present" if ok else "no story section"

    raise ValueError(f"unknown check {name}")


# ------------------------------------------------------------
# RUN
# ------------------------------------------------------------

def main():

    parser = argparse.ArgumentParser()
    parser.add_argument("--model", help="Ollama model (default: configured model)")
    parser.add_argument("--only", help="comma-separated categories")
    parser.add_argument("--ids", help="comma-separated case ids")
    parser.add_argument("--tag", default="", help="suffix for the output files")
    parser.add_argument("--all-levels", action="store_true",
                        help="generate all three learning levels per question (as the app does) "
                             "and record each level's time; default: the question's own level only")
    args = parser.parse_args()

    if args.model:
        os.environ["NEXORA_LLM_MODEL"] = args.model

    sys.path.insert(0, os.path.join(ROOT, "backend"))

    import answering  # noqa: E402
    import config  # noqa: E402
    import evidence  # noqa: E402
    from app import process_generation  # noqa: E402
    from llm import get_backend  # noqa: E402
    from nli import get_nli  # noqa: E402
    from personalization import personalize_preferences  # noqa: E402

    llm = get_backend()
    if llm is None or not llm.is_available():
        sys.exit(f"Model {config.LLM_MODEL} is not available in Ollama.")

    print(f"model {llm.model}; loading NLI, index and language model ...", flush=True)
    nli = get_nli()
    nli.warm_up()
    evidence.get_store()
    # Load the language model before timing anything.
    llm.chat([{"role": "user", "content": "Reply with OK."}], max_tokens=2)

    gpu = None
    try:
        gpu = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.used,memory.total",
             "--format=csv,noheader"], capture_output=True, text=True, timeout=10
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    print(f"GPU at start: {gpu}", flush=True)

    cases = CASES
    if args.only:
        wanted = set(args.only.split(","))
        cases = [c for c in CASES if c[1] in wanted]
    if args.ids:
        wanted_ids = set(args.ids.split(","))
        cases = [c for c in cases if c[0] in wanted_ids]

    results = []

    for case_id, category, question, level, style, checks in cases:

        answering.clear_cache()
        stages = {}
        started = time.perf_counter()

        def progress(stage, status, detail=""):
            if status != "active":
                stages[stage] = round(time.perf_counter() - started, 1)

        preferences = personalize_preferences(
            {"level": level, "style": style, "interests": []})

        try:
            # One level by default, as in earlier runs, so timings stay
            # comparable; --all-levels measures the app's full workflow.
            data = process_generation(question, preferences, progress=progress,
                                      levels=None if args.all_levels else [preferences["level"]])
            error = None
        except Exception as e:  # noqa: BLE001 - recorded as a failure
            data, error = {}, str(e)

        seconds = round(time.perf_counter() - started, 1)
        content = (data.get("content") or {})
        answer = content.get("content", "") if isinstance(content, dict) else ""
        reliability = data.get("reliability") or {}
        claims = (data.get("claims") or {}).get("claims", [])
        counts = {}
        for c in claims:
            counts[c.get("status")] = counts.get(c.get("status"), 0) + 1
        correction = data.get("correction") or {}
        app_checks = (content.get("checks") if isinstance(content, dict) else None) or {}
        math = app_checks.get("math") or {}

        outcomes = []
        if error:
            outcomes.append({"check": "no_error", "passed": False, "detail": error})
        else:
            for name in checks:
                try:
                    ok, detail = check(name, data, answer)
                except Exception as e:  # noqa: BLE001
                    ok, detail = False, f"check failed: {e}"
                outcomes.append({"check": name, "passed": bool(ok), "detail": detail})

        row = {
            "id": case_id, "category": category, "question": question,
            "level": level, "style": style, "seconds": seconds, "stages": stages,
            "words": len(answer.split()),
            "generator": (data.get("generator") or {}).get("model") or
                         (data.get("generator") or {}).get("backend"),
            "truncated": (data.get("generator") or {}).get("truncated"),
            "intent": (data.get("understanding") or {}).get("intent"),
            "claims": len(claims), "counts": counts,
            "self_contradictions": len(data.get("consistency") or []),
            "reliability": reliability.get("reliability_score"),
            "confidence": reliability.get("verification_confidence"),
            "risk": reliability.get("risk_level"),
            "corrections": [e.get("action") for e in correction.get("edits", [])],
            "correction_edits": [
                {k: e.get(k) for k in ("action", "kinds", "original", "revised", "reasons", "note")}
                for e in correction.get("edits", [])
            ],
            "contradicted_claims": [
                {"claim": c.get("text"), "evidence": (c.get("evidence") or {}).get("text"),
                 "source": (c.get("evidence") or {}).get("heading")}
                for c in claims if c.get("status") == "CONTRADICTED"
            ],
            # The app's own code and maths checks (backend/deterministic.py),
            # recorded to compare with the evaluation's independent checks.
            "app_checks": {
                "code": [b.get("status") for b in app_checks.get("code", [])],
                "code_summaries": [b.get("summary") for b in app_checks.get("code", [])],
                "math_final": (math.get("final") or {}).get("status"),
                "math_summary": math.get("summary"),
                "wrong_steps": len(math.get("wrong_steps") or []),
            },
            "levels": {
                level: {"status": v.get("status"), "error": v.get("error"),
                        "generation_ms": (v.get("generator") or {}).get("latency_ms"),
                        "reliability": v.get("reliability_score"),
                        "claims": len(((v.get("claims") or {}).get("claims")) or [])}
                for level, v in (data.get("variants") or {}).items()
            },
            "checks": outcomes,
            "passed": all(o["passed"] for o in outcomes),
            "answer": answer,
        }
        results.append(row)

        # Saved after every question, so an interrupted run keeps its data.
        write_report(llm.model, results, None, gpu, partial=True, tag=args.tag)

        print(f"{'PASS' if row['passed'] else 'FAIL'} {case_id:22} {seconds:6.1f}s "
              f"rel={row['reliability']} conf={row['confidence']} claims={row['claims']} "
              + " ".join(f"[{o['check']}:{'ok' if o['passed'] else 'NO ' + str(o['detail'])}]"
                         for o in outcomes if not o["passed"]), flush=True)

    # ---- personalization: deeper levels should be longer
    levels = {r["level"]: r["words"] for r in results if r["category"] == "personalization"}
    group = None
    if len(levels) == 3:
        ok = levels["beginner"] < levels["advanced"] and levels["intermediate"] < levels["advanced"]
        group = {"check": "advanced longer than beginner and intermediate",
                 "passed": ok, "detail": levels}
        print(f"{'PASS' if ok else 'FAIL'} personalization length {levels}")

    write_report(llm.model, results, group, gpu, tag=args.tag)


def exact_text(app_checks):
    parts = [f"code {status}" for status in app_checks.get("code") or []]
    if app_checks.get("math_final"):
        parts.append(f"result {app_checks['math_final']}")
    if app_checks.get("wrong_steps"):
        parts.append(f"{app_checks['wrong_steps']} wrong steps")
    return ", ".join(parts) or "-"


def write_report(model, results, group, gpu=None, partial=False, tag=""):

    out_dir = os.path.join(ROOT, "evaluation")
    os.makedirs(out_dir, exist_ok=True)
    slug = re.sub(r"[^a-z0-9.]+", "-", model.lower()) + (f"-{tag}" if tag else "")

    with open(os.path.join(out_dir, f"e2e-{slug}.json"), "w", encoding="utf-8") as handle:
        json.dump({"model": model, "date": time.strftime("%Y-%m-%d %H:%M"),
                   "complete": not partial, "gpu_at_start": gpu, "personalization": group, "results": results},
                  handle, indent=2, ensure_ascii=False)

    passed = sum(r["passed"] for r in results)
    lines = [
        f"# End-to-end evaluation: {model}",
        "",
        f"Run on {time.strftime('%Y-%m-%d %H:%M')} with `tools/eval_end_to_end.py`. "
        f"{'PARTIAL RUN: ' if partial else ''}{passed} of {len(results)} questions passed every check. "
        f"GPU at start: {gpu or 'unknown'} (shared with any other running Nexora server).",
        "",
        "| Question | Category | Checks | Time | Words | Claims (S/L/U/C/N) | Reliability | Confidence | Risk | Corrections | Code & maths (app) |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        c = r["counts"]
        counts = "/".join(str(c.get(k, 0)) for k in
                          ("SUPPORTED", "LIKELY_SUPPORTED", "UNCERTAIN", "CONTRADICTED", "NOT_VERIFIED"))
        failed = [o for o in r["checks"] if not o["passed"]]
        checks = "pass" if not failed else "FAIL: " + "; ".join(
            f"{o['check']} ({o['detail']})" for o in failed)
        lines.append(
            f"| {r['question']} ({r['level']}, {r['style']}) | {r['category']} | {checks} | "
            f"{r['seconds']} s | {r['words']} | {r['claims']} ({counts}) | "
            f"{r['reliability']} | {r['confidence']} | {r['risk']} | "
            f"{', '.join(r['corrections']) or '-'} | {exact_text(r.get('app_checks') or {})} |")

    if group:
        lines += ["", f"Personalization: {group['check']}: "
                      f"{'pass' if group['passed'] else 'FAIL'} ({group['detail']})."]

    categories = sorted({r["category"] for r in results})
    lines += ["", "| Category | Passed | Mean time | Mean reliability | Mean confidence |",
              "|---|---|---|---|---|"]
    for cat in categories:
        rows = [r for r in results if r["category"] == cat]
        rel = [r["reliability"] for r in rows if r["reliability"] is not None]
        conf = [r["confidence"] for r in rows if r["confidence"] is not None]
        lines.append(
            f"| {cat} | {sum(r['passed'] for r in rows)}/{len(rows)} | "
            f"{sum(r['seconds'] for r in rows) / len(rows):.0f} s | "
            f"{(sum(rel) / len(rel)) if rel else float('nan'):.0f} | "
            f"{(sum(conf) / len(conf)) if conf else float('nan'):.0f} |")

    with open(os.path.join(out_dir, f"e2e-{slug}.md"), "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")

    if not partial:
        print(f"\nwrote evaluation/e2e-{slug}.json and .md: {passed}/{len(results)} passed")


if __name__ == "__main__":
    main()
