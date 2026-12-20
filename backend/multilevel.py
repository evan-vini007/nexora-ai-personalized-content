# ============================================================
# NEXORA - MULTI-LEVEL ANSWERS
# ============================================================
#
# One question is answered at all three learning levels in a single
# request, so the reader can switch between depths without asking
# again.
#
#   - The level the reader chose is generated first (and streamed), so
#     it appears as quickly as a single answer did before.
#   - The other two follow one after another with the same loaded
#     model. They are never generated in parallel: the answer model and
#     the verifier share a 4 GB GPU on the reference machine.
#   - Understanding and evidence retrieval do not depend on the level
#     and are done once; each level gets its own answer, claims,
#     verification, self-correction, code/maths checks and reliability.
#
# The response keeps its previous top-level shape (the fields describe
# the selected level) and adds:
#
#   "preferred_level": the level the reader chose
#   "selected_level":  the level the top-level fields describe (the
#                      preferred one, unless it failed)
#   "levels":          generation order
#   "variants":        {level: {"status": "ready" | "failed" | "pending" | "cancelled",
#                               "error", "content", "generator", "claims",
#                               "verification", "consistency",
#                               "correction", "checks", "reliability",
#                               "reliability_score",
#                               "verification_confidence", "risk_level",
#                               "diagram" (Visual style, else None)}}
#   "variants_complete": every level has finished (ready, failed or cancelled)
#   "cancelled":       the reader stopped the generation; the levels that
#                      were not finished are "cancelled"

LEVELS = ("beginner", "intermediate", "advanced")

# What a variant keeps of the answer itself (the rest of the generator's
# result is stored once, at the top level or in the variant's own keys).
CONTENT_KEYS = (
    "content", "topic", "level", "style", "interests", "question_type",
    "cached", "knowledge_available",
)

PER_LEVEL_KEYS = (
    "generator", "claims", "verification", "consistency", "correction", "checks",
    "diagram", "publication",
)


def level_order(preferred, levels=None):
    """The preferred level first, then the others in their usual order."""

    levels = tuple(levels or LEVELS)
    if preferred not in levels:
        preferred = levels[0]
    return [preferred] + [level for level in levels if level != preferred]


def ready_variant(level, generated, reliability):

    variant = {
        "level": level,
        "status": "ready",
        "error": None,
        "content": {k: generated.get(k) for k in CONTENT_KEYS if k in generated},
        "reliability": reliability,
        "reliability_score": reliability.get("reliability_score"),
        "verification_confidence": reliability.get("verification_confidence"),
        "risk_level": reliability.get("risk_level", "UNVERIFIED"),
    }
    for key in PER_LEVEL_KEYS:
        variant[key] = generated.get(key)
    return variant


def failed_variant(level, error):
    """
    A level that could not be written. Its message is shown to the
    learner: a message written for them (the local model is not running),
    otherwise a plain sentence; the details stay in the server log.
    """

    from answering import ModelUnavailableError
    public = isinstance(error, ModelUnavailableError)
    return {"level": level, "status": "failed", "public": public, "kind": getattr(error, "kind", None),
            "error": str(error) if public else "This level could not be written. Please try again."}


def pending_variant(level):
    return {"level": level, "status": "pending", "error": None}


def cancelled_variant(level):
    return {"level": level, "status": "cancelled", "error": None}


def compose(order, variants, generated, shared, input_claim, cancelled=False):
    """
    The response body (without status/topic/preferences) for the levels
    finished so far, or None while no level has succeeded.

    generated: {level: full answer_question result} for ready levels.
    """

    ready = [level for level in order if variants.get(level, {}).get("status") == "ready"]
    if not ready:
        return None

    selected = ready[0]
    chosen = variants[selected]

    return {
        "content": generated[selected],
        "understanding": shared["understanding"],
        "generator": chosen["generator"],
        "evidence": shared["evidence"],
        "evidence_error": shared["evidence_error"],
        "claims": chosen["claims"],
        "verification": chosen["verification"],
        "consistency": chosen["consistency"] or [],
        "correction": chosen["correction"],
        "publication": chosen.get("publication"),
        "checks": chosen["checks"],
        "diagram": chosen.get("diagram"),
        "input_claim_analysis": input_claim,
        "reliability": chosen["reliability"],
        "reliability_score": chosen["reliability_score"],
        "verification_confidence": chosen["verification_confidence"],
        "risk_level": chosen["risk_level"],
        "preferred_level": order[0],
        "selected_level": selected,
        "levels": list(order),
        "variants": {level: variants.get(level) or pending_variant(level) for level in order},
        "variants_complete": all(
            (variants.get(level) or {}).get("status") in ("ready", "failed", "cancelled")
            for level in order
        ),
        "cancelled": cancelled,
    }
