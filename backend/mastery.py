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
# ranking signal (recommender.py). compute() also reports attempts and
# time spent per topic, and profile() the learner's activity, assignment
# results and progress; none of these enters the mastery value.
# The dataset's topic_mastery.csv (learner_store.reference_mastery) is a
# reference for evaluation and is never read here.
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
    # time spent is reported beside mastery, never mixed into it
    time_spent = topic_time_spent(student_id, before=before)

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
            "attempts": len(rows),
            "time_spent_s": time_spent.get(topic_id, 0.0),
        }
    return result


def topic_time_spent(student_id, before=None):
    """{topic_id: seconds} from engagement events (reading, watching, exercises)."""

    totals = {}
    for event in store.engagement(student_id, before=before):
        if event["topic_id"] and event["time_spent_s"]:
            totals[event["topic_id"]] = round(totals.get(event["topic_id"], 0.0) + float(event["time_spent_s"]), 1)
    return totals


def refresh(student_id):
    """Recomputes and stores a learner's mastery (after new assessments)."""

    values = compute(student_id)
    store.save_mastery(student_id, [
        {**v, "updated_at": v["updated_at"] or store.now()} for v in values.values() if v["evidence"]])
    return values


# ------------------------------------------------------------
# LEARNER PROFILE
# ------------------------------------------------------------
# What the tracker knows about a learner besides mastery: activity,
# attempts, time spent and progress through each topic's content.
# Progress = share of the topic's catalog resources the learner has
# completed; it describes coverage, not skill (only scores move mastery).

def is_quiz(kind):
    return "quiz" in str(kind or "")


def profile(student_id, before=None):
    """
    {"student_id", "last_activity", "quizzes_taken", "assessments_by_kind",
     "assignments": {"count", "mean_score", "last_score"}, "time_spent_s",
     "progress", "topics": {topic_id: {mastery, state, evidence, attempts,
     time_spent_s, completed, content_total, progress}}, "engagement"}
    Topics are those with any assessment, engagement or completion.
    """

    values = compute(student_id, before=before)
    rows = store.assessments(student_id, before=before)
    events = store.engagement(student_id, before=before)

    by_kind = {}
    for row in rows:
        by_kind[row["kind"]] = by_kind.get(row["kind"], 0) + 1
    assignment_scores = [r["score"] / r["max_score"] for r in rows if r["kind"] == "assignment"]

    per_topic_total, item_topic = {}, {}
    for item in store.content():
        per_topic_total[item["topic_id"]] = per_topic_total.get(item["topic_id"], 0) + 1
        item_topic[item["content_id"]] = item["topic_id"]
    completed = {}
    for event in events:
        if event["event_type"] == "complete" and event["content_id"] in item_topic:
            completed.setdefault(item_topic[event["content_id"]], set()).add(event["content_id"])

    active = {r["topic_id"] for r in rows} | {e["topic_id"] for e in events if e["topic_id"]} | set(completed)
    topics = {}
    for topic_id in sorted(active):
        info = values.get(topic_id, {})
        total = per_topic_total.get(topic_id, 0)
        done = len(completed.get(topic_id, ()))
        topics[topic_id] = {
            "mastery": info.get("mastery"), "state": info.get("state"), "evidence": info.get("evidence", 0),
            "attempts": info.get("attempts", 0), "time_spent_s": info.get("time_spent_s", 0.0),
            "completed": done, "content_total": total,
            "progress": round(done / total, 3) if total else None,
        }

    times = [r["taken_at"] for r in rows] + [e["at"] for e in events]
    all_done = sum(len(v) for v in completed.values())
    return {
        "student_id": student_id,
        "last_activity": max(times) if times else None,
        "quizzes_taken": sum(n for kind, n in by_kind.items() if is_quiz(kind)),
        "assessments_by_kind": by_kind,
        "assignments": {
            "count": len(assignment_scores),
            "mean_score": round(sum(assignment_scores) / len(assignment_scores), 3) if assignment_scores else None,
            "last_score": round(assignment_scores[-1], 3) if assignment_scores else None,
        },
        "time_spent_s": round(sum(float(e["time_spent_s"] or 0) for e in events), 1),
        "progress": round(all_done / len(item_topic), 3) if item_topic else None,
        "topics": topics,
        "engagement": store.engagement_summary(student_id, before=before),
    }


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
