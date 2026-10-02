# ============================================================
# NEXORA - DETERMINISTIC CHECKS (code and maths)
# ============================================================
#
# Some parts of an answer can be checked exactly instead of against
# text evidence: code can be compiled and run, arithmetic can be
# recomputed. These checks become claims of their own, with method
# "deterministic", so they appear in the claim list and count towards
# reliability like any other claim:
#
#   the code runs        -> SUPPORTED (it ran) or CONTRADICTED (it failed)
#   the final result     -> SUPPORTED / CONTRADICTED by SymPy's solution
#   a written step       -> CONTRADICTED when the arithmetic is wrong
#
# A sentence the claim extractor already found ("0.15 × 240 = 36") gets
# its evidence-based verdict replaced by the exact one, instead of a
# second claim being added.
#
# Exact checks are certain about what they check, so they score 1.0;
# what they do NOT check (that code is correct for every input, that the
# explanation is right) is stated in the reason.

import platform
import sys

import sympy

from code_check import CODE_FENCE, LANGUAGES, check_code
from math_check import check_math, check_sentence, read_question

TOOL_LABELS = {
    "python": f"Python {sys.version_info.major}.{sys.version_info.minor} interpreter",
    "java": "javac and java (JDK)",
    "javascript": "Node.js",
}

LANGUAGE_NAMES = {"python": "Python", "java": "Java", "javascript": "JavaScript"}

SYMPY_LABEL = f"SymPy {sympy.__version__}"


def _claim(cid, text, status, kind, evidence_text, heading, source, reason, section):
    certain = 1.0 if status in ("SUPPORTED", "CONTRADICTED") else 0.0
    return {
        "id": cid,
        "text": text,
        "source_sentence": None,
        "section": section,
        "block": kind,
        "signals": {},
        "method": "deterministic",
        "check": kind,
        "status": status,
        "confidence": certain,
        "support_score": certain if status == "SUPPORTED" else 0.0,
        "contradiction_score": certain if status == "CONTRADICTED" else 0.0,
        "evidence": {
            "text": evidence_text,
            "heading": heading,
            "source_label": source,
            "origin": "computed",
        },
        "reason": reason,
    }


# ------------------------------------------------------------
# CODE
# ------------------------------------------------------------

def code_claims(blocks):

    claims = []

    for number, block in enumerate(blocks, start=1):
        language = LANGUAGE_NAMES[block["language"]]
        tool = TOOL_LABELS[block["language"]]
        executed = block.get("executed") or {}
        compiled = block.get("compiled") or {}
        syntax = block.get("syntax") or {}
        status = block["status"]
        cid = f"code{number}"
        section = "Code check"

        if status == "ran":
            claims.append(_claim(
                cid, f"The {language} code runs without errors.", "SUPPORTED", "code",
                f"Output: {executed.get('output') or '(no output)'}",
                f"Ran in an isolated temporary folder in {executed.get('seconds')} s", tool,
                "The code was compiled and run. This shows it runs on this input, "
                "not that it is correct for every input.", section))

        elif status == "failed":
            detail = (executed.get("error") or compiled.get("detail") or syntax.get("detail")
                      or f"exit code {executed.get('exit_code')}")
            ran = bool(executed)
            claims.append(_claim(
                cid, f"The {language} code {'runs without errors' if ran else 'is valid ' + language}.",
                "CONTRADICTED", "code", detail,
                "Run in an isolated temporary folder" if ran else "Syntax check", tool,
                block["summary"], section))

        elif status in ("compiled", "syntax_ok") or (status == "not_run" and (compiled or syntax).get("ok")):
            what = "compiles" if compiled else "is valid " + language
            claims.append(_claim(
                cid, f"The {language} code {what}.", "SUPPORTED", "code",
                block["summary"], "Compiled" if compiled else "Syntax check", tool,
                block["summary"] + " Compiling does not show the code is correct.", section))

        else:
            claims.append(_claim(
                cid, f"The {language} code is valid {language}.", "NOT_VERIFIED", "code",
                block["summary"], "Not checked", tool, block["summary"], section))

    return claims


# ------------------------------------------------------------
# MATHS
# ------------------------------------------------------------

def _apply_to_claim(claim, check):
    """Replace a sentence's evidence verdict with the exact one."""

    wrong, correct = check["wrong"], check["correct"]
    shown = "; ".join(
        f"{s['text']}  ✗ (correct: {s['correct_value']})" for s in wrong
    ) or "; ".join(f"{s['text']}  ✓" for s in correct)

    status = "CONTRADICTED" if wrong else "SUPPORTED"
    claim.update({
        "status": status,
        "confidence": 1.0,
        "support_score": 0.0 if wrong else 1.0,
        "contradiction_score": 1.0 if wrong else 0.0,
        "method": "deterministic",
        "check": "calculation",
        "evidence": {"text": shown, "heading": "Recomputed exactly",
                     "source_label": SYMPY_LABEL, "origin": "computed"},
        "reason": (f"{len(wrong)} calculation{'s' if len(wrong) != 1 else ''} in this sentence "
                   "are wrong (recomputed exactly)." if wrong
                   else "Every calculation in this sentence was recomputed exactly and is correct."),
    })


def math_claims(question, math, claims):
    """
    Updates claims whose sentence contains checkable maths, and returns
    new claims for the final result and for steps no claim covered.
    """

    problem = read_question(question)
    covered = set()

    for claim in claims:
        check = check_sentence(question, claim.get("source_sentence") or claim["text"], problem)
        if check["correct"] or check["wrong"]:
            _apply_to_claim(claim, check)
            covered.update(s["text"] for s in check["correct"] + check["wrong"])

    added = []
    final = math.get("final")
    section = "Calculation check"

    if final and final["status"] in ("correct", "wrong"):
        problem_text = math["problem"]["text"]
        if final["status"] == "correct":
            reason = "The stated result matches the independently computed solution."
            if final.get("incomplete"):
                reason += f" The full solution is {final['expected']}."
        else:
            reason = f"The correct result is {final['expected']}."
        added.append(_claim(
            "calc1", f"Final result: {problem_text} gives {final['stated']}.",
            "SUPPORTED" if final["status"] == "correct" else "CONTRADICTED", "calculation",
            f"{problem_text}  →  {final['expected']}", "Solved independently",
            SYMPY_LABEL, reason, section))

    for step in math["wrong_steps"]:
        if step["text"] in covered:
            continue
        added.append(_claim(
            f"calc{len(added) + 1}", f"{step['text']}", "CONTRADICTED", "calculation",
            f"{step['text']}  ✗  (correct: {step['correct_value']})", "Recomputed exactly",
            SYMPY_LABEL, f"This step is wrong: the correct value is {step['correct_value']}.", section))

    uncovered = [s for s in math["correct_steps"] if s["text"] not in covered]
    if uncovered:
        added.append(_claim(
            f"calc{len(added) + 1}",
            f"{len(uncovered)} written calculation step{'s are' if len(uncovered) != 1 else ' is'} correct.",
            "SUPPORTED", "calculation",
            "; ".join(f"{s['text']}  ✓" for s in uncovered), "Recomputed exactly",
            SYMPY_LABEL, "Each step was recomputed exactly.", section))

    return added


# ------------------------------------------------------------
# PIPELINE ENTRY
# ------------------------------------------------------------

def has_runnable_code(answer):
    return any(LANGUAGES.get(tag.lower()) for tag, _ in CODE_FENCE.findall(answer or ""))


def run_checks(question, understanding, answer, claims, execute=True):
    """
    Runs the code and maths checks that apply, updates claims in place,
    and returns:

    {"code": [block results], "math": {...} | None,
     "claims": [new claims], "updated": int, "ran": bool}
    """

    understanding = understanding or {}
    result = {"code": [], "math": None, "claims": [], "updated": 0, "ran": False}

    if has_runnable_code(answer):
        result["code"] = check_code(answer, execute=execute)
        result["claims"] += code_claims(result["code"])
        result["ran"] = True

    if understanding.get("requires_calculation") or read_question(question):
        result["math"] = check_math(question, answer)
        before = sum(1 for c in claims if c.get("method") == "deterministic")
        result["claims"] += math_claims(question, result["math"], claims)
        result["updated"] = sum(1 for c in claims if c.get("method") == "deterministic") - before
        result["ran"] = True

    return result


def environment():
    """What the checks run with, for the dashboard."""

    return {"platform": platform.system(), "python": TOOL_LABELS["python"], "sympy": SYMPY_LABEL}
