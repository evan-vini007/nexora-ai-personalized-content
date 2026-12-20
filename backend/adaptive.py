# ============================================================
# NEXORA - ADAPTIVE LEARNING PLAN (PS4)
# ============================================================
#
# One plan per learner and goal, rebuilt from the learner's data on every
# call, so it adapts as soon as a new assessment or activity is recorded:
#
#   goal         the requested topic, else the first of the learner's
#                declared goals that names a catalog topic, else the topic
#                of the latest activity, else the weakest topic
#   diagnostic   needed when the learner has no assessment anywhere on the
#                goal's prerequisite chain: we do not know where they stand.
#                The topics to assess first are a placement sample of the
#                chain (its first topic, its last, and evenly spaced ones
#                between, at most MAX_DIAGNOSTIC), like a placement test
#                that probes the foundations and the target before teaching
#   gaps         topics on the chain the learner is struggling with: the
#                last score failed (< 60%), mastery in the gap band, or the
#                material re-read several times
#   sequence     the chain in prerequisite order (foundations first), one
#                action per topic:
#                  reinforce  struggling (see gaps): revision, practice and
#                             supplementary material before moving on
#                  skip       mastered, or not assessed while a topic built
#                             on it is already passed: redundant
#                  advance    the goal itself is mastered: harder material
#                  learn      everything else, in order
#                Each step names the learner's numbers and up to two
#                resources for that action (resource suggestions)
#   next         the ranked recommendations for the goal (recommender.py)
#
# Deterministic: the same data always gives the same plan.

import content_index
import learner_store as store
import mastery as mastery_model
import recommender

MAX_DIAGNOSTIC = 4
FAILED_BELOW = 0.6
ACTIONS = ("learn", "reinforce", "skip", "advance")
KINDS_FOR = {
    "reinforce": ("revision", "practice", "supplementary"),
    "advance": ("advanced", "practice"),
    "learn": ("next_lesson", "practice", "supplementary"),
}


def _placement(chain, assessed):
    """Evenly spaced unassessed topics of the chain, first and last included."""

    pool = [t for t in chain if t not in assessed]
    if len(pool) <= MAX_DIAGNOSTIC:
        return pool
    picks = sorted({round(i * (len(pool) - 1) / (MAX_DIAGNOSTIC - 1)) for i in range(MAX_DIAGNOSTIC)})
    return [pool[i] for i in picks]


def _goal(goal_topic, profile, mastery, topics, history):
    if goal_topic:
        topic_id, _ = content_index.match_topic(str(goal_topic))
        return (topic_id, "requested") if topic_id else (None, "unknown")
    for text in profile.get("goals") or []:
        topic_id, _ = content_index.match_topic(str(text))
        if topic_id:
            return topic_id, "learner goal"
    topic_id, how = recommender._current_topic(None, history)
    if topic_id:
        return topic_id, how
    weakest = recommender._weakest(mastery)
    return (weakest, "weakest topic") if weakest else (None, None)


def _rereads(events, by_id):
    seen, counts = set(), {}
    for e in events:
        item = by_id.get(e.get("content_id"))
        if not item:
            continue
        if e["event_type"] == "view" and e["content_id"] in seen:
            counts[item["topic_id"]] = counts.get(item["topic_id"], 0) + 1
        if e["event_type"] in ("view", "complete"):
            seen.add(e["content_id"])
    return counts


def _step(tid, chain, goal_id, mastery, topics, rereads, diagnostic):
    info = mastery.get(tid, {"mastery": None, "evidence": 0, "state": "not_assessed", "last_score": None})
    name = topics[tid]["name"]
    m, last, state = info["mastery"], info.get("last_score"), info["state"]
    if info["evidence"]:
        numbers = f"mastery {m:.2f}" + (f", last score {round(last * 100)}%" if last is not None else "")
        if (last is not None and last < FAILED_BELOW) or state == "gap":
            return "reinforce", (f"{name}: {numbers}. Below the {round(FAILED_BELOW * 100)}% pass mark, so it is "
                                 "reinforced with revision and practice before moving on.")
        if state == "mastered":
            if tid == goal_id:
                return "advance", (f"{name}: {numbers}, mastered. Go on to harder material and the topics "
                                   "that build on it.")
            return "skip", f"{name}: {numbers}, mastered. Its material is redundant for you and is skipped."
        if rereads.get(tid, 0) >= recommender.REREADS_STRUGGLE:
            return "reinforce", (f"{name}: {numbers}, but you re-read its material {rereads[tid]} times, so it "
                                 "is reinforced with practice.")
        return "learn", f"{name}: {numbers}, still developing. Continue with its next resources."
    # not assessed: is a topic built on it already passed?
    for later in chain[chain.index(tid) + 1:]:
        other = mastery.get(later, {})
        if other.get("evidence") and other.get("mastery", 0) >= recommender.READY_AT and \
                tid in mastery_model.prerequisite_chain(later, topics):
            return "skip", (f"{name}: not assessed, but your {topics[later]['name']} mastery "
                            f"({other['mastery']:.2f}) builds on it, so it is not repeated.")
    if tid in diagnostic:
        return "learn", f"{name}: not assessed yet. It is in the diagnostic: take it to place you on this path."
    return "learn", f"{name}: not assessed yet (starting estimate {m:.2f}). Learn it in order."


def plan(student_id, goal_topic=None, before=None, top_k=5):
    """
    I-REC: {student_id, generated_at, goal, diagnostic_needed, diagnostic,
    gaps, sequence, next, ranking}. See the header.
    """

    topics = store.topics()
    profile = recommender._profile(student_id)
    mastery = mastery_model.compute(student_id, before=before, level=profile.get("level"))
    events = store.engagement(student_id, before=before)
    history = sorted(store.assessments(student_id, before=before) + events,
                     key=lambda e: e.get("taken_at") or e.get("at") or "")
    by_id = recommender._content_by_id()
    rereads = _rereads(events, by_id)
    goal_id, chosen = _goal(goal_topic, profile, mastery, topics, history)

    if goal_id:
        chain = mastery_model.prerequisite_chain(goal_id, topics)
    elif chosen == "unknown":   # a goal the catalog does not have: no path is invented
        chain = []
    else:   # nothing to go on: the entry points of every subject
        chain = sorted((t for t, v in topics.items() if not v["prerequisites"] and not t.startswith("path:")),
                       key=lambda t: (topics[t].get("subject") or "", topics[t]["name"]))
    assessed = {t for t in chain if mastery.get(t, {}).get("evidence")}
    diagnostic_needed = not assessed and chosen != "unknown"
    diagnostic = (_placement(chain, assessed) if goal_id else chain) if diagnostic_needed else []

    context = {"topic_id": goal_id} if goal_id else {}
    resources = {}
    if goal_id:
        for row in sorted(recommender.candidates(student_id, before=before, context=context),
                          key=lambda r: (-r["score"], r["difficulty"], r["content_id"])):
            resources.setdefault(row["topic_id"], []).append(row)

    sequence, gaps = [], []
    for tid in chain:
        action, reason = _step(tid, chain, goal_id, mastery, topics, rereads, diagnostic)
        info = mastery.get(tid, {})
        wanted = KINDS_FOR.get(action, ())
        options = sorted((r for r in resources.get(tid, []) if r["kind"] in wanted),
                         key=lambda r: wanted.index(r["kind"]))[:2] if wanted else []
        step = {"topic_id": tid, "name": topics[tid]["name"], "action": action, "reason": reason,
                "mastery": info.get("mastery"), "evidence": info.get("evidence", 0),
                "last_score": info.get("last_score"), "state": info.get("state", "not_assessed"),
                "resources": [{"content_id": r["content_id"], "title": r["title"], "kind": r["kind"],
                               "format": r["format"], "difficulty": r["difficulty"]} for r in options]}
        sequence.append(step)
        if action == "reinforce":
            gaps.append({k: step[k] for k in ("topic_id", "name", "mastery", "last_score", "state", "reason")})
    # priority: gaps first (foundations first among them), then the rest in order
    todo = [s for s in sequence if s["action"] == "reinforce"] + \
           [s for s in sequence if s["action"] in ("learn", "advance")]
    for priority, step in enumerate(todo, 1):
        step["priority"] = priority

    rec = recommender.recommend(student_id, top_k, context, before=before, log=False)
    return {
        "student_id": student_id,
        "generated_at": store.now(),
        "goal": {"topic_id": goal_id, "name": topics[goal_id]["name"] if goal_id else None,
                 "chosen_from": chosen, "requested": goal_topic},
        "diagnostic_needed": diagnostic_needed,
        "diagnostic": diagnostic,
        "diagnostic_reason": ((f"no assessment yet on {topics[goal_id]['name']} or its prerequisites: these "
                               "topics place you on the path" if goal_id else
                               "no activity yet: one short check per subject entry point")
                              if diagnostic_needed else None),
        "gaps": gaps,
        "sequence": sequence,
        "next": rec["recommendations"],
        "ranking": rec["ranking"],
    }
