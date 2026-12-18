# ============================================================
# NEXORA - TOPIC MASTERY (PS4)
# ============================================================
#
# Mastery of a topic, 0-1, from the learner's assessments on it:
# a recency-weighted mean of the scores (score / max_score), shrunk
# towards a prior while there is little evidence.
#
#   mastery = (PRIOR_WEIGHT * prior + sum(w_i * s_i)) / (PRIOR_WEIGHT + sum(w_i))
#   w_i     = DECAY ** (number of later attempts)     (the latest counts 1)
#   prior   = from the declared level: beginner 0.3, intermediate 0.5,
#             advanced 0.7 (no level: 0.3)
#
# Deterministic and explainable: the same events always give the same
# mastery, and every value can be traced to its scores. Engagement
# without a score (reading, watching) does not change mastery; it is a
# ranking signal (recommender.py).
#
# States:   gap          mastery < GAP_BELOW, assessed at least once
#           developing   between the two
#           mastered     mastery >= MASTERED_AT, assessed at least once
#           not_assessed no assessment yet (mastery is the prior)

import learner_store as store

DECAY = 0.7
PRIOR_WEIGHT = 0.5
PRIORS = {"beginner": 0.3, "intermediate": 0.5, "advanced": 0.7}
DEFAULT_PRIOR = 0.3
GAP_BELOW = 0.6
MASTERED_AT = 0.8


def prior_for(level):
    return PRIORS.get(str(level or "").lower(), DEFAULT_PRIOR)


def state_of(mastery, evidence):
    if not evidence:
        return "not_assessed"
    if mastery >= MASTERED_AT:
        return "mastered"
    if mastery < GAP_BELOW:
        return "gap"
    return "developing"


def topic_mastery(scores, prior):
    """scores: [score share 0-1] in time order. (mastery, evidence)."""

    weights = [DECAY ** (len(scores) - 1 - i) for i in range(len(scores))]
    total = PRIOR_WEIGHT + sum(weights)
    value = (PRIOR_WEIGHT * prior + sum(w * s for w, s in zip(weights, scores))) / total
    return round(value, 3), len(scores)


def compute(student_id, before=None, level=None):
    """
    {topic_id: {"topic_id", "mastery", "evidence", "last_score", "scores",
    "state", "updated_at"}} for every catalog topic; assessed topics from
    their scores, the others at the prior.
    """

    if level is None:
        student = store.get_student(student_id) or {}
        level = student.get("level")
    prior = prior_for(level)

    by_topic = {}
    for row in store.assessments(student_id, before=before):
        by_topic.setdefault(row["topic_id"], []).append(row)

    result = {}
    for topic_id in set(store.topics()) | set(by_topic):
        rows = by_topic.get(topic_id, [])
        scores = [r["score"] / r["max_score"] for r in rows]
        value, evidence = topic_mastery(scores, prior) if rows else (prior, 0)
        result[topic_id] = {
            "topic_id": topic_id, "mastery": value, "evidence": evidence,
            "last_score": round(scores[-1], 3) if scores else None,
            "scores": [round(s, 3) for s in scores[-5:]],
            "state": state_of(value, evidence),
            "updated_at": rows[-1]["taken_at"] if rows else None,
        }
    return result


def refresh(student_id):
    """Recomputes and stores a learner's mastery (after new assessments)."""

    values = compute(student_id)
    store.save_mastery(student_id, [
        {**v, "updated_at": v["updated_at"] or store.now()} for v in values.values() if v["evidence"]])
    return values


# ------------------------------------------------------------
# PREREQUISITE GRAPH
# ------------------------------------------------------------

def prerequisite_chain(topic_id, topics=None):
    """The topic and everything it builds on, in learning order (prerequisites first)."""

    topics = topics or store.topics()
    order, seen = [], set()

    def visit(tid):
        if tid in seen or tid not in topics:
            return
        seen.add(tid)
        for prereq in topics[tid]["prerequisites"]:
            visit(prereq)
        order.append(tid)

    visit(topic_id)
    return order


def distances(topic_id, topics=None, limit=3):
    """{topic_id: steps} on the prerequisite graph, in either direction."""

    topics = topics or store.topics()
    neighbours = {tid: set(t["prerequisites"]) for tid, t in topics.items()}
    for tid, t in topics.items():
        for prereq in t["prerequisites"]:
            neighbours.setdefault(prereq, set()).add(tid)
    found, frontier = {topic_id: 0}, [topic_id]
    for step in range(1, limit + 1):
        nxt = []
        for tid in frontier:
            for other in neighbours.get(tid, ()):
                if other not in found:
                    found[other] = step
                    nxt.append(other)
        frontier = nxt
    return found
