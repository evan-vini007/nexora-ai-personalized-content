# ============================================================
# NEXORA - SELF-CORRECTION
# ============================================================
#
# generate -> check -> find risky claims -> fix them -> check again
#
# Risky claims are those the evidence contradicts and absolute
# statements ("always", "100%") the evidence does not support.
# Self-contradictions are reported, not rewritten. Merely uncertain claims are left alone:
# rewriting everything the knowledge base cannot confirm would remove
# most of a correct answer.
#
# Corrections are surgical. Each flagged sentence is rewritten on its
# own by the local model, given the problem and the evidence, and the
# rewrite is accepted only if
#
#   * its words come from the original sentence, the evidence or a
#     small set of qualifiers (no new facts),
#   * it no longer uses absolute wording where that was the problem,
#   * re-checked against the evidence, none of its claims is
#     contradicted, and, when the sentence was contradicted, every
#     claim of the rewrite is supported.
#
# A contradicted sentence whose rewrite fails is removed instead; an
# absolute sentence whose rewrite fails is kept and stays flagged.
# Without a language model, contradicted sentences are removed and
# nothing is rewritten. Only changed sentences are re-checked; every
# other claim keeps its verdict.

import copy
import json
import re
import time

from claims import (
    _content_words,
    claim_signals,
    extract_claims,
    strip_inline_markdown,
)
from llm import LLMUnavailable
from reliability import calculate_reliability
from verification import check_consistency, verify_claims


MAX_SENTENCES_TO_FIX = 5

# Removing a sentence is destructive, so it needs stronger evidence
# than flagging one. In the end-to-end evaluation, true sentences were
# removed after contradictions of 0.83 ("factorial(3) returns 6" against
# a sentence about factorial 6). Below this, a contradicted sentence
# whose rewrite fails is kept and stays flagged.
REMOVE_MIN_CONTRADICTION = 0.90

# Share of a rewrite's content words that must come from the original
# sentence, the evidence, the topic or QUALIFIERS.
MIN_REWRITE_GROUNDING = 0.75

QUALIFIERS = {
    "often", "usually", "typically", "generally", "commonly", "frequently",
    "sometimes", "many", "most", "some", "cases", "can", "may", "might",
    "not", "necessarily", "tend", "tends", "likely", "depending", "depends",
    "situations", "conditions", "certain", "although", "however",
}

POSITIVE = ("SUPPORTED", "LIKELY_SUPPORTED")

# A rewrite must state facts, not talk about the answer. A real rewrite
# appended "which contradicts the statement that ...".
META_WORDS = {
    "contradict", "contradicts", "contradicted", "contradiction", "statement",
    "statements", "claim", "claims", "evidence", "sentence", "answer",
    "mentioned", "above", "previous", "incorrect", "inaccurate",
}


# ------------------------------------------------------------
# WHAT TO FIX
# ------------------------------------------------------------

def find_problems(claims, conflicts):
    """
    Groups problems by the sentence they come from:
    {sentence: {"claims": [...], "problems": [...], "evidence": [...],
                "removable": bool, "section": str, "block": str}}
    """

    by_id = {c["id"]: c for c in claims}
    sentences = {}

    def add(claim, kind, detail, evidence_text=None, removable=False):
        entry = sentences.setdefault(claim["source_sentence"], {
            "claims": [], "problems": [], "evidence": [],
            "removable": False, "section": claim.get("section", ""),
            "block": claim.get("block", "paragraph"),
        })
        if claim["id"] not in entry["claims"]:
            entry["claims"].append(claim["id"])
        entry["problems"].append({"kind": kind, "claim": claim["text"], "detail": detail})
        if evidence_text and evidence_text not in entry["evidence"]:
            entry["evidence"].append(evidence_text)
        entry["removable"] = entry["removable"] or removable

    for claim in claims:
        if "source_sentence" not in claim:
            continue

        if claim.get("status") == "CONTRADICTED":
            add(claim, "contradicted",
                "The evidence contradicts this.",
                (claim.get("evidence") or {}).get("text"),
                removable=(claim.get("contradiction_score") or 0) >= REMOVE_MIN_CONTRADICTION)

        elif (claim.get("signals") or {}).get("absolute_terms") \
                and claim.get("status") not in POSITIVE:
            terms = ", ".join(claim["signals"]["absolute_terms"])
            add(claim, "absolute",
                f"Uses absolute wording ({terms}) that the evidence does not support.")

    # Self-contradictions are not corrected here. They stay visible as a
    # warning and in the consistency factor, but a conflict between two
    # claims does not say which one is right: on a real answer, the
    # false claim of a pair was handed to the model as "evidence" and
    # copied into a correct sentence.

    return sentences


# ------------------------------------------------------------
# REWRITING
# ------------------------------------------------------------

REWRITE_SCHEMA = {
    "type": "object",
    "properties": {"sentence": {"type": "string"}},
    "required": ["sentence"],
}

REWRITE_SYSTEM = """You fix one sentence of an educational answer so that it is accurate. Reply with JSON only: {"sentence": "..."}.

Rules:
- Change only what is needed to fix the listed problems. Keep the rest of the sentence and its style.
- If evidence is given, make the sentence agree with it. Do not add facts that are in neither the sentence nor the evidence.
- Replace absolute wording (always, never, 100%, guaranteed, completely) with accurate, qualified wording.
- If the sentence cannot be made accurate, reply {"sentence": ""} to delete it."""


def rewrite_sentence(sentence, entry, subject, llm):

    lines = [f"Topic: {subject or 'the question'}", f"Sentence: {sentence}", "Problems:"]
    lines += [f"- {p['detail']}" for p in entry["problems"]]

    if entry["evidence"]:
        lines.append("Evidence:")
        lines += [f"- {e}" for e in entry["evidence"]]

    result = llm.chat(
        [{"role": "system", "content": REWRITE_SYSTEM},
         {"role": "user", "content": "\n".join(lines)}],
        temperature=0,
        max_tokens=160,
        json_schema=REWRITE_SCHEMA
    )

    try:
        text = json.loads(result.text).get("sentence", "")
    except (json.JSONDecodeError, AttributeError) as error:
        raise LLMUnavailable("Model returned invalid rewrite JSON.") from error

    return re.sub(r"\s+", " ", str(text)).strip()


def grounded_enough(rewrite, sentence, entry, subject):
    allowed = (
        _content_words(sentence)
        | _content_words(" ".join(entry["evidence"]))
        | _content_words(subject or "")
        | QUALIFIERS
    )
    words = _content_words(rewrite)

    if not words:
        return False

    return len(words & allowed) / len(words) >= MIN_REWRITE_GROUNDING


# ------------------------------------------------------------
# EDITING THE MARKDOWN
# ------------------------------------------------------------

# Leading indentation, optionally followed by a list marker.
LINE_PREFIX = re.compile(r"^(\s*(?:(?:[-*+]|\d+[.)])\s+)?)")


def replace_sentence(markdown, sentence, replacement):
    """
    Replaces (or, with replacement "", removes) a sentence in the answer.
    Returns the new Markdown, or None if the sentence cannot be found.
    Code blocks are never touched.
    """

    lines = markdown.split("\n")
    in_code = False

    for index, line in enumerate(lines):

        if line.strip().startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue

        prefix = LINE_PREFIX.match(line).group(1)
        body = line[len(prefix):]

        if sentence in body:
            body = body.replace(sentence, replacement, 1)
        else:
            # The claim text has inline Markdown removed; match against
            # the same plain form of the line. Formatting on that one
            # line is lost when it is edited.
            plain = strip_inline_markdown(body)
            if sentence not in plain:
                continue
            body = plain.replace(sentence, replacement, 1)

        body = re.sub(r"[ \t]{2,}", " ", body).strip()

        if body:
            lines[index] = prefix + body
        else:
            # Nothing left on this line (or list item): drop it.
            del lines[index]

        return "\n".join(lines)

    return None


# ------------------------------------------------------------
# PUBLIC API
# ------------------------------------------------------------

def _recheck_sentence(text, subject, question_evidence, nli, search):
    """Claims of a rewritten sentence, verified (rules only, no model split)."""

    data = extract_claims(text, subject=subject, llm=None)
    if not data["claims"] and text:
        # A short or unusual sentence: check it as a whole.
        data["claims"] = [{
            "id": "r", "text": text, "source_sentence": text,
            "section": "", "block": "paragraph",
            "extraction": "rules", "signals": claim_signals(text),
        }]
    verify_claims(data, question_evidence, nli, **({"search": search} if search else {}))
    return data["claims"]


def self_correct(result, subject, question_evidence, llm, nli, search=None):
    """
    Corrects risky sentences of result["content"] in place and returns a
    log:

    {
      "attempted": bool, "applied": bool, "method": "model" | "rules" | None,
      "edits": [{"original", "revised" | None, "action": "rewritten" |
                 "removed" | "kept", "reasons", "recheck", "note"}],
      "before": {reliability summary}, "after": {reliability summary},
      "latency_ms": int, "original_content": str | None
    }
    """

    started = time.perf_counter()
    claim_data = result.get("claims") or {}
    claims = claim_data.get("claims", [])
    verification = result.get("verification") or {}
    conflicts = result.get("consistency") or []

    def summary(cs, cf):
        r = calculate_reliability(cs, verification, cf)
        return {k: r[k] for k in ("reliability_score", "verification_confidence",
                                  "risk_level", "counts")}

    log = {
        "attempted": False, "applied": False, "method": None, "edits": [],
        "before": summary(claims, conflicts), "after": None,
        "latency_ms": 0, "original_content": None,
    }

    if not verification.get("available"):
        log["note"] = "Claims were not verified, so nothing could be corrected."
        return log

    problems = find_problems(claims, conflicts)

    if not problems:
        log["note"] = ("No claim was contradicted, self-contradictory, or "
                       "worded absolutely without support.")
        log["after"] = log["before"]
        return log

    log["attempted"] = True
    use_model = llm is not None and llm.is_available()
    log["method"] = "model" if use_model else "rules"

    markdown = result.get("content", "")
    original_markdown = markdown
    removed_ids = set()
    new_claims = []

    for sentence, entry in list(problems.items())[:MAX_SENTENCES_TO_FIX]:

        reasons = [p["detail"] for p in entry["problems"]]
        kinds = {p["kind"] for p in entry["problems"]}
        edit = {"original": sentence, "revised": None, "action": "kept",
                "reasons": reasons, "kinds": sorted(kinds), "recheck": [], "note": ""}
        log["edits"].append(edit)

        if entry["block"] == "table_row":
            edit["note"] = "Table cells are flagged, not edited."
            continue

        revised = None
        recheck = []

        if use_model:
            try:
                candidate = rewrite_sentence(sentence, entry, subject, llm)
            except LLMUnavailable as error:
                candidate = None
                edit["note"] = f"Rewrite failed: {error}"

            if candidate:
                checks = []
                if not grounded_enough(candidate, sentence, entry, subject):
                    checks.append("added content not in the sentence or evidence")
                meta = (set(re.findall(r"[a-z]+", candidate.lower())) & META_WORDS) \
                    - set(re.findall(r"[a-z]+", sentence.lower()))
                if meta:
                    checks.append("talks about the answer instead of the topic")
                if "absolute" in kinds and claim_signals(candidate)["absolute_terms"]:
                    checks.append("still uses absolute wording")
                if not checks:
                    recheck = _recheck_sentence(candidate, subject, question_evidence, nli, search)
                    if any(c["status"] == "CONTRADICTED" for c in recheck):
                        checks.append("the rewrite is still contradicted by evidence")
                    # Fixing a contradicted claim means the evidence now
                    # supports it; a paraphrase of the same error is
                    # merely "uncertain" and is not a correction.
                    elif "contradicted" in kinds and not all(
                            c["status"] in POSITIVE for c in recheck):
                        checks.append("the rewrite is not supported by the evidence")

                if checks:
                    edit["note"] = "Rewrite rejected: " + "; ".join(checks) + "."
                else:
                    revised = candidate

            elif candidate == "":
                edit["note"] = "The model could not make the sentence accurate."

        if revised is not None:
            new_markdown = replace_sentence(markdown, sentence, revised)
            if new_markdown is None:
                edit["note"] = "The sentence could not be located in the answer."
                continue
            markdown = new_markdown
            edit.update(action="rewritten", revised=revised,
                        recheck=[{"text": c["text"], "status": c["status"]} for c in recheck])
            removed_ids.update(entry["claims"])
            for k, c in enumerate(recheck, 1):
                c["id"] = f"{entry['claims'][0]}r{k}"
                c["source_sentence"] = revised
                c["section"] = entry["section"]
                c["corrected_from"] = sentence
                new_claims.append(c)

        elif entry["removable"]:
            new_markdown = replace_sentence(markdown, sentence, "")
            if new_markdown is None:
                edit["note"] = "The sentence could not be located in the answer."
                continue
            markdown = new_markdown
            edit["action"] = "removed"
            edit["note"] = (edit["note"] + " " if edit["note"] else "") + \
                "Removed because it was contradicted and no verified correction was available."
            removed_ids.update(entry["claims"])

        else:
            edit["note"] = edit["note"] or "Kept and flagged: no safe rewrite was available."

    if not removed_ids:
        log["after"] = log["before"]
        log["latency_ms"] = round((time.perf_counter() - started) * 1000)
        return log

    # ---- check again ------------------------------------------
    kept = [c for c in claims if c["id"] not in removed_ids]
    final_claims = []
    for c in kept:
        c = copy.copy(c)
        c.pop("conflicts_with", None)
        final_claims.append(c)
    final_claims.extend(new_claims)

    final_conflicts = check_consistency(final_claims, nli)
    after = summary(final_claims, final_conflicts)

    # Safety net: a correction must not leave more contradicted claims
    # than before.
    before_bad = log["before"]["counts"].get("CONTRADICTED", 0)
    after_bad = after["counts"].get("CONTRADICTED", 0)

    if after_bad > before_bad:
        for edit in log["edits"]:
            if edit["action"] != "kept":
                edit["action"] = "kept"
                edit["note"] = "Reverted: the corrected answer had more contradicted claims."
        log["after"] = log["before"]
        log["latency_ms"] = round((time.perf_counter() - started) * 1000)
        return log

    log["original_content"] = original_markdown
    log["applied"] = True
    log["after"] = after

    result["content"] = markdown
    result["claims"] = {**claim_data, "claims": final_claims}
    result["consistency"] = final_conflicts
    result["verification"] = {**verification, "counts": after["counts"]}

    log["latency_ms"] = round((time.perf_counter() - started) * 1000)
    return log
