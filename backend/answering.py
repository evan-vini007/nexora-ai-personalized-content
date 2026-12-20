# ============================================================
# NEXORA - ANSWER GENERATION
# ============================================================
#
# question -> understanding -> local model answer
#
# When the local model is unavailable, the rule-based generator
# (generator.py) answers instead, and the response says so.

import time
from collections import OrderedDict

import cancellation
import config
import evidence as evidence_layer
from claims import claim_signals, extract_claims
from correction import self_correct
import publication
from deterministic import run_checks
from visuals import build_visual
from nli import get_nli
from verification import check_consistency, verify_claims
from generator import generate_content as rule_based_generate
from llm import LLMUnavailable, get_backend
from prompts import (
    build_answer_messages,
    max_tokens_for,
    revision_message,
    strip_preamble,
    unmet_requirements
)
from understanding import understand_question


# ------------------------------------------------------------
# CACHE
# ------------------------------------------------------------

_cache = OrderedDict()


def _cache_key(question, preferences):
    learner = preferences.get("learner") or {}
    return (
        " ".join(question.lower().split()),
        preferences.get("level"),
        preferences.get("style"),
        tuple(sorted(i.lower() for i in preferences.get("interests", []))),
        # the learner's quiz record changes the prompt
        tuple(learner.get("weak_concepts") or ()),
        tuple(learner.get("strong_concepts") or ()),
        learner.get("state"),
    )


def _cache_get(key):
    if key in _cache:
        _cache.move_to_end(key)
        return _cache[key]
    return None


def _cache_put(key, value):
    _cache[key] = value
    _cache.move_to_end(key)

    while len(_cache) > config.ANSWER_CACHE_SIZE:
        _cache.popitem(last=False)


def clear_cache():
    _cache.clear()


def forget(question):
    """Drops every cached answer to this question (any preferences): the next one is written afresh."""
    plain = " ".join(question.lower().split())
    for key in [k for k in _cache if k[0] == plain]:
        _cache.pop(key, None)


# ------------------------------------------------------------
# EVIDENCE
# ------------------------------------------------------------

EVIDENCE_FIELDS = (
    "chunk_id", "doc_id", "title", "heading", "text", "source_label",
    "origin", "url", "license", "term_coverage", "matched_terms", "method"
)


def retrieve_evidence(question):
    """
    Passages relevant to the question, or an empty list.
    A broken index must not stop the answer, so failures are
    reported instead of raised.
    """

    try:
        hits = evidence_layer.search(
            question, k=config.EVIDENCE_PER_QUESTION
        )
    except Exception as error:  # noqa: BLE001 - reported to the client
        return [], f"Evidence retrieval failed: {error}"

    return [
        {field: hit.get(field) for field in EVIDENCE_FIELDS}
        for hit in hits
    ], None


# ------------------------------------------------------------
# ANSWER
# ------------------------------------------------------------

class ModelUnavailableError(RuntimeError):
    """
    No answer can be given: the local model cannot answer and nothing
    else can stand in for it. The message is shown to the learner as a
    status (never as an answer); it names the problem and the fix.
    """

    def __init__(self, message, kind):
        super().__init__(message)
        self.kind = kind


def unavailable_message(kind, detail="", model=None, host=None):
    """The learner-facing status for a model that cannot answer."""

    host, model = host or config.OLLAMA_HOST, model or config.LLM_MODEL
    if kind == "rules_mode":
        return ("NEXORA is running without its local AI model (NEXORA_LLM_BACKEND=rules), and its "
                "offline notes do not cover this question. Start NEXORA with the local model to answer it.")
    if kind == "service_unreachable":
        return (f"Local AI model is currently unavailable: no Ollama server answers at {host}. "
                f"Start Ollama (with the model {model}) and try again.")
    if kind == "model_missing":
        return (f"Local AI model '{model}' is not installed in Ollama. Run `ollama pull {model}`, "
                "or set NEXORA_LLM_MODEL to an installed model, and try again.")
    if kind in ("busy", "timeout"):
        return ("The local AI model did not answer in time (it may be busy with another request or still "
                "loading). Try again in a moment.")
    return "Local AI model is currently unavailable" + (f": {detail}" if detail else ".") + \
        " Start the configured local model and try again."


# An answer assembled from evidence needs at least this much: two
# passages that cover most of the question's words, or one that covers
# nearly all of them.
EVIDENCE_ANSWER_COVERAGE = 0.6
EVIDENCE_ANSWER_PASSAGES = 2
EVIDENCE_ANSWER_STRONG = 0.9


def _evidence_answer(question, preferences, understanding, evidence, reason):
    """
    An answer made only of retrieved reference passages (quoted, with
    their sources), when the model cannot answer. None if the evidence
    is too thin to answer from.
    """

    useful = [p for p in evidence or []
              if (p.get("term_coverage") or 0) >= EVIDENCE_ANSWER_COVERAGE and p.get("text")]
    strong = any((p.get("term_coverage") or 0) >= EVIDENCE_ANSWER_STRONG for p in useful)
    if len(useful) < EVIDENCE_ANSWER_PASSAGES and not strong:
        return None
    parts = [f"### {understanding.get('subject') or question}",
             "*The local AI model is unavailable, so this answer is made only of NEXORA's reference "
             "sources, quoted below. It is not personalized.*"]
    for passage in useful[:4]:
        source = passage.get("source_label") or passage.get("title") or "Reference"
        heading = passage.get("heading") or passage.get("title") or ""
        parts.append(f"**{heading}** ({source})\n\n{passage['text'].strip()}")
    return {
        "success": True,
        "knowledge_available": True,
        "content": "\n\n".join(parts),
        "topic": understanding.get("subject") or question,
        "level": preferences.get("level"),
        "style": preferences.get("style"),
        "interests": preferences.get("interests", []),
        "question_type": understanding.get("intent"),
        "understanding": understanding,
        "generator": {"backend": "evidence", "model": None, "latency_ms": 0,
                      "fallback_reason": reason, "offline_source": "reference passages"},
    }


def _offline_answer(question, preferences, understanding, evidence, reason, kind, llm=None):
    """
    The last resort when the local model cannot answer: NEXORA's own
    curated notes, else an answer quoted from strong evidence, else a
    clear status (ModelUnavailableError) instead of a placeholder.
    """

    result = _rule_based_answer(question, preferences, understanding, reason)
    if result.get("knowledge_available"):
        result["generator"]["offline_source"] = "curated notes"
        return result
    found = _evidence_answer(question, preferences, understanding, evidence, reason)
    if found is not None:
        return found
    raise ModelUnavailableError(unavailable_message(kind, reason, getattr(llm, "model", None),
                                                    getattr(llm, "host", None)), kind)


def _rule_based_answer(question, preferences, understanding, reason):

    started = time.perf_counter()

    result = rule_based_generate(question, preferences)

    result["understanding"] = understanding
    result["generator"] = {
        "backend": "rules",
        "model": None,
        "latency_ms": round((time.perf_counter() - started) * 1000),
        "fallback_reason": reason
    }

    if result.get("knowledge_available"):
        # Keep the specific intent detected by the understanding
        # layer rather than the generator's coarser label.
        result["question_type"] = understanding["intent"]

    return result


# Pipeline stages, in order. Each is reported through progress() as
# "active" when it starts and "done" when it finishes, with a short
# human-readable detail built from the actual result.
STAGES = (
    "understanding", "evidence", "generation", "claims",
    "verification", "correction", "checks",
)


def _describe_counts(counts):
    parts = []
    for status, label in (("SUPPORTED", "supported"),
                          ("LIKELY_SUPPORTED", "likely supported"),
                          ("UNCERTAIN", "uncertain"),
                          ("CONTRADICTED", "contradicted"),
                          ("NOT_VERIFIED", "not verified")):
        if counts.get(status):
            parts.append(f"{counts[status]} {label}")
    return " · ".join(parts) or "no claims"


def _describe_checks(checks):
    if not checks["ran"]:
        return "no code or calculation to check"
    parts = []
    for block in checks["code"]:
        parts.append({"ran": "code ran", "failed": "code failed", "compiled": "code compiles",
                      "syntax_ok": "code parses", "not_run": "code not run"}[block["status"]])
    final = (checks.get("math") or {}).get("final")
    if final:
        parts.append({"correct": "result correct", "wrong": "result wrong",
                      "missing": "no result found"}[final["status"]])
    if (checks.get("math") or {}).get("steps_checked"):
        wrong = len(checks["math"]["wrong_steps"])
        parts.append(f"{checks['math']['steps_checked']} steps recomputed"
                     + (f", {wrong} wrong" if wrong else ""))
    return " · ".join(parts) or "nothing checkable found"


VISUAL_NAMES = {"flowchart": "flowchart", "concept": "concept map", "table_split": "table split",
                "key_ideas": "key ideas"}


def _describe_diagram(diagram):
    if not diagram["available"]:
        return diagram["error"]
    kind = VISUAL_NAMES.get(diagram["kind"], diagram["kind"])
    source = "drafted by the model" if diagram.get("method") == "model" else "from the answer's structure"
    size = f" · {len(diagram['nodes'])} boxes" if "nodes" in diagram else ""
    return f"{kind}{size} · {source}"


def _chat(llm, messages, **kwargs):
    """llm.chat, passing on_token only to backends that accept it."""

    try:
        return llm.chat(messages, **kwargs)
    except TypeError as error:
        if "on_token" not in str(error):
            raise
        kwargs.pop("on_token", None)
        return llm.chat(messages, **kwargs)


def _short_problem(problem):
    if "too short" in problem:
        return "too short for the level"
    if "comparison table" in problem:
        return "adding the comparison table"
    if "no code" in problem:
        return "adding the code"
    if "framed around" in problem:
        return "answering the question directly"
    if "no story" in problem:
        return "adding the story"
    return problem[:60]


def answer_question(question, preferences, llm="default", progress=None,
                    shared=None, check_input=True, min_words=0):
    """
    progress: optional callable(stage, status, detail) receiving live
    pipeline progress (see STAGES).

    shared: {"understanding", "evidence", "evidence_error"} from an earlier
    call for the same question (another learning level). They do not
    depend on the level, so they are reused instead of recomputed.

    check_input: verify the user's own statement (claim_assessment). Done
    once per question, so later levels pass False.

    min_words: the answer must be longer than this (a lower level of the
    same question already is this long); see prompts.minimum_words.

    Returns the generated answer and how it was produced:

    {
      "success", "content" (Markdown), "topic", "level", "style",
      "interests", "question_type", "understanding", "generator",
      "evidence", "evidence_error", "claims", "verification",
      "consistency", "input_claim", "cached"
    }
    """

    if llm == "default":
        llm = get_backend()

    key = _cache_key(question, preferences)
    cached = _cache_get(key)

    def emit(stage, status, detail=""):
        # every progress report (and every streamed token) is a point
        # where a stopped generation ends
        cancellation.check()
        if progress is not None:
            progress(stage, status, detail)

    if cached is not None:
        for stage in STAGES:
            emit(stage, "done", "reused from an identical earlier question")
        if cached.get("diagram"):
            emit("diagram", "done", "reused from an identical earlier question")
        return {**cached, "cached": True}

    started = time.perf_counter()

    model_ready = llm is not None and llm.is_available()

    if shared is not None:
        understanding = shared["understanding"]
        evidence, evidence_error = shared["evidence"], shared["evidence_error"]
        emit("understanding", "done", "shared with the first level")
        emit("evidence", "done", "shared with the first level")

    else:
        emit("understanding", "active")
        understanding = understand_question(question, llm if model_ready else None)
        emit("understanding", "done", " · ".join(
            part for part in (understanding["domain"] if understanding["domain"] != "Unclassified" else "",
                              understanding["intent"].replace("_", " ")) if part
        ))

        emit("evidence", "active")
        evidence, evidence_error = retrieve_evidence(question)
        emit("evidence", "done",
             evidence_error or f"{len(evidence)} passage{'s' if len(evidence) != 1 else ''} found")

    emit("generation", "active")

    if llm is None:
        result = _offline_answer(
            question, preferences, understanding, evidence,
            "Rule-based generation selected in configuration.", "rules_mode"
        )

    elif not model_ready:
        health = llm.health() if hasattr(llm, "health") else {"state": "service_unreachable", "detail": ""}
        result = _offline_answer(
            question, preferences, understanding, evidence,
            health.get("detail") or f"Local model '{llm.model}' is not available.",
            health.get("state") if health.get("state") not in ("ready", "busy") else "timeout",
            llm
        )

    else:
        messages = build_answer_messages(
            question, understanding, preferences, evidence
        )
        retried = False

        # Each piece of the answer goes to the page as it is written.
        def on_token(piece):
            emit("generation", "token", piece)

        try:
            generation = _chat(llm,
                messages,
                temperature=0.3,
                max_tokens=max_tokens_for(preferences),
                on_token=on_token
            )

            # Small models often ignore instructions (length, comparison
            # table, code); an answer that misses one is revised once.
            problems = unmet_requirements(generation.text, understanding, preferences,
                                          floor=min_words)

            if problems:
                first = generation
                first_latency = generation.latency_ms
                emit("generation", "revising",
                     "revising: " + "; ".join(_short_problem(p) for p in problems))
                try:
                    generation = _chat(llm,
                        messages + [
                            {"role": "assistant", "content": generation.text},
                            {"role": "user", "content": revision_message(problems)}
                        ],
                        temperature=0.3,
                        max_tokens=max_tokens_for(preferences),
                        on_token=on_token
                    )
                    generation.latency_ms += first_latency
                    retried = True
                except LLMUnavailable:
                    # the revision is optional: a failed one keeps the
                    # first answer instead of throwing it away
                    cancellation.check()
                    generation = first
                    emit("answer", "ready", generation.text)

                # A revision for length only that came back even shorter
                # is worse than the first answer: keep the first.
                if (all(p.startswith("That answer has only") for p in problems)
                        and len(generation.text.split()) < len(first.text.split())):
                    first.latency_ms = generation.latency_ms
                    generation = first
                    emit("answer", "ready", generation.text)

        except LLMUnavailable as error:
            # a stopped generation never falls back
            cancellation.check()
            result = _offline_answer(
                question, preferences, understanding, evidence, str(error),
                getattr(error, "kind", "generation_failed"), llm
            )

        else:
            result = {
                "success": True,
                # never the model's talk about its own revision
                "content": strip_preamble(generation.text),
                "topic": understanding["subject"] or question,
                "level": preferences.get("level"),
                "style": preferences.get("style"),
                "interests": preferences.get("interests", []),
                "question_type": understanding["intent"],
                "understanding": understanding,
                "generator": {
                    "backend": llm.name,
                    "model": generation.model,
                    "latency_ms": generation.latency_ms,
                    "output_tokens": generation.output_tokens,
                    "truncated": generation.metadata.get("done_reason") == "length",
                    "fallback_reason": None,
                    "evidence_in_prompt": len(evidence),
                    "revised_for_requirements": retried
                }
            }

    result["evidence"] = evidence
    result["evidence_error"] = evidence_error

    # The finished answer is shown before it is checked; claim checking
    # then runs while the reader starts reading.
    emit("answer", "ready", result.get("content", ""))

    generator = result["generator"]
    words = len(str(result.get("content", "")).split())
    if generator["backend"] in ("rules", "evidence"):
        emit("generation", "done", f"local model unavailable · offline answer from "
                                   f"{generator.get('offline_source', 'curated notes')} · {words} words")
    else:
        emit("generation", "done",
             f"{generator['model']} · {words} words · "
             f"{generator['latency_ms'] / 1000:.1f} s")

    emit("claims", "active")

    # Claims are extracted from whatever was actually shown. The model
    # refines them only if it is the one that wrote the answer; for
    # fallback text the deterministic rules are enough.
    used_model = result["generator"]["backend"] not in ("rules", "evidence")

    if result.get("knowledge_available") is False:
        # The fallback's "no built-in explanation" message is not
        # content; there is nothing in it to verify.
        result["claims"] = {
            "claims": [], "skipped": [], "sentences_considered": 0,
            "method": "rules", "model_error": None, "truncated": False,
        }
    else:
        result["claims"] = extract_claims(
            result.get("content", ""),
            subject=understanding.get("subject", ""),
            llm=llm if used_model else None
        )

    n_claims = len(result["claims"]["claims"])
    emit("claims", "done", f"{n_claims} claim{'s' if n_claims != 1 else ''} found · "
                           f"{len(result['claims']['skipped'])} sentences set aside")

    # Every claim is checked against the knowledge base; the verdicts
    # are written onto the claims themselves.
    emit("verification", "active")
    result["verification"] = verify_claims(
        result["claims"], evidence, get_nli()
    )

    # Claims of the same answer that contradict each other.
    result["consistency"] = check_consistency(
        result["claims"]["claims"], get_nli()
    )

    if result["verification"]["available"]:
        conflicts = len(result["consistency"])
        emit("verification", "done",
             _describe_counts(result["verification"]["counts"])
             + (f" · {conflicts} self-contradiction{'s' if conflicts != 1 else ''}"
                if conflicts else ""))
    else:
        emit("verification", "skipped",
             result["verification"].get("error") or "verification unavailable")

    emit("correction", "active")

    # Self-correction: contradicted, self-contradictory and unsupported
    # absolute sentences are rewritten (or removed) and re-checked.
    result["correction"] = self_correct(
        result,
        subject=understanding.get("subject", ""),
        question_evidence=evidence,
        llm=llm if used_model else None,
        nli=get_nli(),
    )

    # Publication decision: a claim still contradicted after the sentence
    # corrections is repaired with its section or held back from the
    # published text, never shown inside NEXORA's own answer (publication.py).
    result["publication"] = publication.decide(
        result,
        subject=understanding.get("subject", ""),
        question_evidence=evidence,
        llm=llm if used_model else None,
        nli=get_nli(),
    )

    log = result["correction"]
    held = len(result["publication"]["held_back"])
    repaired = len(result["publication"]["sections_repaired"])
    extra = (f"{repaired} section{'s' if repaired != 1 else ''} repaired" if repaired else "") +         (f"{', ' if repaired else ''}{held} statement{'s' if held != 1 else ''} held back" if held else "")
    if not log["attempted"] and not extra:
        emit("correction", "done", "no corrections needed")
    else:
        actions = [e["action"] for e in log["edits"]]
        done = ", ".join(f"{actions.count(a)} {a}" for a in ("rewritten", "removed", "kept") if actions.count(a))
        emit("correction", "done", ", ".join(part for part in (done, extra) if part))

    # Code is compiled and run, maths recomputed, on the final answer.
    emit("checks", "active")
    result["checks"] = run_checks(
        question, understanding, result.get("content", ""),
        result["claims"]["claims"], execute=config.CODE_EXECUTION,
    )
    result["claims"]["claims"].extend(result["checks"]["claims"])
    result["checks"].pop("claims")
    emit("checks", "done" if result["checks"]["ran"] else "skipped",
         _describe_checks(result["checks"]))

    # Visual style: the final answer (after correction) drawn in the format
    # that explains it best (visuals.py). A failure leaves the answer untouched.
    result["diagram"] = None
    if preferences.get("style") == "visual":
        emit("diagram", "active")
        result["diagram"] = build_visual(
            result.get("content", ""), question,
            subject=understanding.get("subject", ""),
            understanding=understanding,
            llm=llm if used_model else None,
        )
        emit("diagram", "done" if result["diagram"]["available"] else "skipped",
             _describe_diagram(result["diagram"]))

    # When the user wrote a statement rather than a question, the
    # statement itself is checked against the evidence too.
    result["input_claim"] = None

    if check_input and understanding.get("intent") == "claim_assessment":
        # the statement itself ("X" of "X. Is that true?"), not the question
        text = understanding.get("statement") or question
        statement = {"claims": [{
            "id": "input",
            "text": text,
            "signals": claim_signals(text),
        }]}
        verify_claims(statement, evidence, get_nli())
        result["input_claim"] = statement["claims"][0]

    result["total_latency_ms"] = round((time.perf_counter() - started) * 1000)
    result["cached"] = False

    # Do not cache fallbacks (the model may be back next time), nor an answer
    # the verifier found problems in: asking again should give a new attempt.
    flawed = (any(c.get("status") == "CONTRADICTED" for c in result["claims"]["claims"])
              or result.get("consistency")
              or (result.get("publication") or {}).get("held_back"))
    if (result["generator"]["backend"] not in ("rules", "evidence") or llm is None) and not flawed:
        _cache_put(key, result)

    return result
