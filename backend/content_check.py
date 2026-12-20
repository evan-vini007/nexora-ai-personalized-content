# ============================================================
# NEXORA - CONTENT VERIFICATION (TEXT FROM ANYWHERE)
# ============================================================
#
# A student pastes text from another AI tool, a website, notes or a
# textbook; NEXORA checks it on its own, independently of the course
# generator, and trusts nothing because of where it came from:
#
#   1. claims       the text's factual claims (claims.extract_claims, rules)
#   2. evidence     each claim against NEXORA's local knowledge base
#                   (verification.verify_claims: retrieval + the NLI model)
#   3. consistency  claims of the text that contradict each other
#   4. a status per claim, explained (STATUS_MEANINGS):
#        VERIFIED               strong supporting evidence
#        SUPPORTED              supporting evidence, less strong
#        MISLEADING             absolute wording ("always", "100%") the
#                               evidence does not back
#        CONTRADICTED           the evidence says otherwise
#        INSUFFICIENT_EVIDENCE  nothing decisive found: NOT a sign that
#                               it is false
#   5. the report    trust.report: verdict, reliability score (not a
#                    calibrated probability), limitations
#   6. corrections   for contradicted and misleading sentences only, and
#                    only from evidence: the local model rewrites the
#                    sentence using words of the sentence and the evidence
#                    (correction.rewrite_sentence + grounded_enough), and
#                    the rewrite is verified again; accepted only when none
#                    of its claims is contradicted and, for a contradicted
#                    sentence, all are supported. Otherwise the suggestion
#                    is the evidence passage itself, quoted with its source;
#                    nothing is invented and no reference is made up.
#
# Checks are stored per learner (history.db, content_checks) and only
# their owner can read them. At most MAX_RUNNING checks run at once and
# MAX_WAITING wait (each up to WAIT_S); more are refused as busy.

import json
import threading
import time
import uuid
from contextlib import contextmanager

import config
import correction
import evidence as evidence_layer
import identity
import learning
import priority
import trust
from claims import extract_claims
from llm import LLMUnavailable
from reliability import calculate_reliability
from verification import check_consistency, verify_claims

MIN_CHARS = 20
MAX_CHARS = 20000
MAX_CORRECTIONS = 5
VERIFIED_AT = 0.85            # support probability for VERIFIED rather than SUPPORTED
MAX_RUNNING = 1               # the NLI model checks one text at a time
MAX_WAITING = 3
WAIT_S = 120
HISTORY_LIMIT = 50

STATUS_MEANINGS = {
    "VERIFIED": "Strong supporting evidence was found for this claim.",
    "SUPPORTED": "Supporting evidence was found, though it is less direct.",
    "MISLEADING": "The claim uses absolute wording (such as always, never or 100%) that the evidence does not back.",
    "CONTRADICTED": "The evidence found states something different.",
    "INSUFFICIENT_EVIDENCE": "No decisive evidence was found either way. This does not mean the claim is false.",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS content_checks (
    id TEXT PRIMARY KEY, owner TEXT NOT NULL, created_at TEXT NOT NULL,
    excerpt TEXT NOT NULL, chars INTEGER NOT NULL, verdict TEXT, result TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS content_checks_owner ON content_checks (owner, created_at);
"""


class CheckError(Exception):
    def __init__(self, message, status=400, reason="invalid"):
        super().__init__(message)
        self.status = status
        self.reason = reason


_slots = threading.BoundedSemaphore(MAX_RUNNING)
_waiting = {"n": 0}
_waiting_lock = threading.Lock()


@contextmanager
def _turn():
    """A place in the bounded queue of checks (see the header)."""
    with _waiting_lock:
        if _waiting["n"] >= MAX_WAITING:
            raise CheckError("NEXORA is checking other texts right now. Try again in a minute.", 503, "busy")
        _waiting["n"] += 1
    try:
        if not _slots.acquire(timeout=WAIT_S):
            raise CheckError("The check waited too long for its turn. Try again in a minute.", 503, "busy")
    finally:
        with _waiting_lock:
            _waiting["n"] -= 1
    try:
        yield
    finally:
        _slots.release()


@contextmanager
def connect():
    with learning._connect() as db:
        db.executescript(SCHEMA)
        yield db


def validate(text):
    if not isinstance(text, str) or not text.strip():
        raise CheckError("Paste the text you want to check.", 400, "empty")
    text = text.strip()
    if len(text) < MIN_CHARS:
        raise CheckError(f"The text is too short to check: at least {MIN_CHARS} characters.", 400, "too_short")
    if len(text) > MAX_CHARS:
        raise CheckError(f"The text is too long: at most {MAX_CHARS:,} characters ({len(text):,} pasted). "
                         "Check it in parts.", 413, "too_long")
    return text


def status_of(claim):
    """The student-facing status of a verified claim (see the header)."""
    status = claim.get("status")
    if status == "CONTRADICTED":
        return "CONTRADICTED"
    if status in ("SUPPORTED", "LIKELY_SUPPORTED"):
        return "VERIFIED" if status == "SUPPORTED" and (claim.get("support_score") or 0) >= VERIFIED_AT \
            else "SUPPORTED"
    if (claim.get("signals") or {}).get("absolute_terms"):
        return "MISLEADING"
    return "INSUFFICIENT_EVIDENCE"


def _evidence(claim):
    found = claim.get("evidence") or {}
    if not found.get("text"):
        return None
    return {"text": found.get("text"), "source": found.get("source_label") or found.get("title"),
            "title": found.get("title"), "url": found.get("url")}


def suggest(sentence, entry, subject, llm, nli, search):
    """
    A correction for one flagged sentence: a verified rewrite, or the
    evidence quoted, or None when there is no evidence to correct it with.
    """

    evidence = entry["evidence"]
    if llm is not None and evidence:
        try:
            with priority.foreground():               # a learner is waiting for this check (P1)
                rewrite = correction.rewrite_sentence(sentence, entry, subject, llm)
        except (LLMUnavailable, Exception):  # noqa: BLE001 - fall back to quoting the evidence
            rewrite = ""
        if rewrite and rewrite != sentence and correction.grounded_enough(rewrite, sentence, entry, subject) \
                and not (correction._content_words(rewrite) & correction.META_WORDS):
            rechecked = correction._recheck_sentence(rewrite, subject, [], nli, search)
            contradicted = any(c.get("status") == "CONTRADICTED" for c in rechecked)
            must_support = any(p["kind"] == "contradicted" for p in entry["problems"])
            supported = rechecked and all(c.get("status") in correction.POSITIVE for c in rechecked)
            if not contradicted and (supported or not must_support):
                return {"kind": "rewrite", "text": rewrite, "verified": bool(supported),
                        "basis": evidence[0]}
    if evidence:
        return {"kind": "evidence", "text": None, "verified": False, "basis": evidence[0]}
    return None


def check(text, subject="", llm=None, nli=None, corrections=True, store=True):
    """The full check of one pasted text (see the header); stored for the current learner."""

    text = validate(text)
    if nli is None or not nli.is_installed():
        raise CheckError("The verification model is not available on this server, so nothing can be checked.",
                         503, "verifier_unavailable")
    with _turn():
        started = time.perf_counter()
        claim_data = extract_claims(text, subject=subject, llm=None)
        claims = claim_data["claims"]
        search = evidence_layer.search
        verification = verify_claims(claim_data, [], nli, search=search, title_search=evidence_layer.title_passages)
        conflicts = check_consistency(claims, nli)
        reliability = calculate_reliability(claims, verification=verification, conflicts=conflicts)
        verified_at = time.perf_counter()

        problems = correction.find_problems(claims, conflicts)
        suggestions = {}
        if corrections:
            for sentence, entry in list(problems.items())[:MAX_CORRECTIONS]:
                suggestions[sentence] = suggest(sentence, entry, subject, llm, nli, search)
        finished = time.perf_counter()

    by_id = {c.get("id"): c.get("text") for c in claims}
    statuses = {"VERIFIED": 0, "SUPPORTED": 0, "MISLEADING": 0, "CONTRADICTED": 0, "INSUFFICIENT_EVIDENCE": 0}
    listed = []
    for claim in claims:
        status = status_of(claim)
        statuses[status] += 1
        sentence = claim.get("source_sentence") or claim.get("text")
        listed.append({
            "id": claim.get("id"), "text": claim.get("text"), "sentence": sentence, "status": status,
            "verifier_status": claim.get("status"), "meaning": STATUS_MEANINGS[status],
            "reason": claim.get("reason"),
            "support_probability": trust._round(claim.get("support_score")),
            "contradiction_probability": trust._round(claim.get("contradiction_score")),
            "absolute_terms": (claim.get("signals") or {}).get("absolute_terms") or [],
            "evidence": _evidence(claim),
            "correction": suggestions.get(sentence) if status in ("CONTRADICTED", "MISLEADING") else None,
        })
    result = {
        **trust.report(claims, reliability, conflicts, verification, text),
        "summary": {"claims": len(claims), "statuses": statuses,
                    "supported": statuses["VERIFIED"] + statuses["SUPPORTED"],
                    "contradicted": statuses["CONTRADICTED"], "misleading": statuses["MISLEADING"],
                    "insufficient_evidence": statuses["INSUFFICIENT_EVIDENCE"]},
        "claims": listed,
        "self_contradictions": [{"first": by_id.get(c["a"]), "second": by_id.get(c["b"]),
                                 "contradiction": c.get("contradiction")} for c in conflicts][:10],
        "status_meanings": STATUS_MEANINGS,
        "skipped_sentences": [s.get("text") for s in claim_data.get("skipped", [])][:20],
        "model": {"verifier": verification.get("model"), "device": verification.get("device"),
                  "corrections": getattr(llm, "model", None) if corrections and llm is not None else None},
        "timing_ms": {"verification": round((verified_at - started) * 1000),
                      "corrections": round((finished - verified_at) * 1000),
                      "total": round((finished - started) * 1000)},
        "chars": len(text),
    }
    if store:
        result["id"] = save(text, result)
    return result


def save(text, result):
    check_id = uuid.uuid4().hex
    with connect() as db:
        db.execute("INSERT INTO content_checks (id, owner, created_at, excerpt, chars, verdict, result) "
                   "VALUES (?, ?, ?, ?, ?, ?, ?)",
                   (check_id, identity.current(), learning.now(), text[:240], len(text), result.get("verdict"),
                    json.dumps({**result, "text": text}, ensure_ascii=False)))
        # keep the latest HISTORY_LIMIT checks of each learner
        db.execute("DELETE FROM content_checks WHERE owner = ? AND id NOT IN (SELECT id FROM content_checks "
                   "WHERE owner = ? ORDER BY created_at DESC LIMIT ?)",
                   (identity.current(), identity.current(), HISTORY_LIMIT))
    return check_id


def history(limit=20):
    with connect() as db:
        rows = db.execute("SELECT id, created_at, excerpt, chars, verdict FROM content_checks WHERE owner = ? "
                          "ORDER BY created_at DESC LIMIT ?", (identity.current(), limit)).fetchall()
    return [dict(r) for r in rows]


def get(check_id):
    """The stored check, for its owner only; None otherwise."""
    with connect() as db:
        row = db.execute("SELECT result FROM content_checks WHERE id = ? AND owner = ?",
                         (check_id, identity.current())).fetchone()
    return json.loads(row["result"]) if row else None


def delete(check_id):
    with connect() as db:
        return db.execute("DELETE FROM content_checks WHERE id = ? AND owner = ?",
                          (check_id, identity.current())).rowcount == 1
