# ============================================================
# NEXORA - RECOMMENDATION ENGINE (PS4)
# ============================================================
#
# Chooses WHAT a learner should study next. (The content generator
# writes HOW: a resource opened in NEXORA is explained by the answer
# pipeline and verified by PS2.)
#
#   1. candidates   every catalog resource the learner has not completed,
#                   minus those that are blocked (a prerequisite topic is
#                   clearly weak: the prerequisite comes first) and those
#                   that are redundant (an easy resource on a mastered topic)
#   2. features     each 0-1, from the learner's data (see FEATURES)
#   3. score        weighted sum of the features (WEIGHTS), x 0.8 for a
#                   resource already started; transparent and cheap
#                   (< 1 ms per resource)
#   4. diversity    at most MAX_PER_TOPIC resources per topic in the top-k
#   5. reason       every recommendation states, with the learner's own
#                   numbers, the strongest factors behind it
#
# A learning path (prerequisites in order, with mastery) is returned for
# the current topic, or for the learner's weakest topic.

import time

import content_index
import learner_store as store
import mastery as mastery_model

READY_AT = 0.5          # prerequisite mastery at which a topic can be started
BLOCKED_BELOW = 0.35    # readiness under this: the resource is not offered yet
REDUNDANT_MARGIN = 0.15
MAX_PER_TOPIC = 2

WEIGHTS = {
    "gap": 0.28,             # 1 - mastery of the resource's topic
    "relevance": 0.22,       # closeness to the current topic on the prerequisite graph
    "difficulty_fit": 0.14,  # difficulty near mastery + 0.1 (just above the current level)
    "readiness": 0.12,       # prerequisite topics mastered
    "reinforcement": 0.08,   # the last assessment on the topic was failed
    "format_fit": 0.06,      # the learner's preferred format
    "time_fit": 0.04,        # fits the learner's available minutes
    "goal": 0.03,            # the topic or subject is one of the learner's goals
    "popularity": 0.03,      # completed by many other learners
}
assert abs(sum(WEIGHTS.values()) - 1) < 1e-9


def _clamp(value, low=0.0, high=1.0):
    return max(low, min(high, value))


def _content_by_id():
    return {c["content_id"]: c for c in store.content()}


def _profile(student_id):
    student = store.get_student(student_id)
    return student or {"student_id": student_id, "level": None, "preferred_format": None,
                       "minutes_per_day": None, "goals": [], "interests": [], "new": True}


def _current_topic(context, history):
    """(topic_id, how it was chosen) from the request, else the latest activity."""

    text = (context or {}).get("current_topic")
    if text:
        topic_id, score = content_index.match_topic(str(text))
        if topic_id:
            return topic_id, "requested"
    for event in reversed(history):
        if event.get("topic_id") in store.topics():
            return event["topic_id"], "latest activity"
    return None, None


def _features(item, topics, mastery, profile, context, distances, completed_counts, top_count,
              completed, last_scores):
    topic_id = item["topic_id"]
    topic = topics.get(topic_id, {})
    m = mastery.get(topic_id, {}).get("mastery", mastery_model.prior_for(profile.get("level")))

    prereqs = topic.get("prerequisites", [])
    readiness = min((_clamp(mastery[p]["mastery"] / READY_AT) for p in prereqs if p in mastery), default=1.0)
    # within a topic: the easier resource it builds on is done, or mastery is above it
    for pid in item.get("prerequisites", []):
        before = _content_by_id().get(pid)
        if before and pid not in completed and m < before["difficulty"]:
            readiness *= 0.8

    target = _clamp(m + 0.1, 0.15, 0.9)
    minutes = (context or {}).get("minutes_available") or profile.get("minutes_per_day")
    preferred = (context or {}).get("preferred_format") or profile.get("preferred_format")
    goals = " ".join(profile.get("goals") or []).lower()
    last = last_scores.get(topic_id)

    if distances is None:
        relevance = 0.5
    else:
        relevance = {0: 1.0, 1: 0.6, 2: 0.3}.get(distances.get(topic_id), 0.0)

    return {
        "gap": round(1 - m, 3),
        "relevance": relevance,
        "difficulty_fit": round(1 - min(1.0, abs(item["difficulty"] - target) / 0.5), 3),
        "readiness": round(readiness, 3),
        "reinforcement": round(_clamp((0.6 - last) / 0.6), 3) if last is not None and last < 0.6 else 0.0,
        "format_fit": 0.5 if not preferred else (1.0 if item.get("format") == preferred else 0.3),
        "time_fit": 1.0 if not minutes or not item.get("duration_min") else
        round(_clamp(minutes / item["duration_min"]), 3),
        "goal": 1.0 if goals and (topic.get("name", "").lower() in goals or
                                  (topic.get("subject") or "").lower() in goals) else 0.0,
        "popularity": round(completed_counts.get(item["content_id"], 0) / top_count, 3) if top_count else 0.0,
    }, m


def _reason(item, topic, features, m, state, last, prereq_info, current, distances, profile, context, action):
    """The strongest factors behind a recommendation, with the learner's numbers."""

    name = topic.get("name", item["topic_id"])
    parts = []
    if state == "not_assessed":
        parts.append(f"you have not been assessed on {name} yet (starting estimate {m:.2f})")
    else:
        text = f"your {name} mastery is {m:.2f}"
        if last is not None:
            text += f" and your last assessment score was {round(last * 100)}%"
        parts.append(text)
    if action == "prerequisite":
        parts.append(f"{name} is a prerequisite of {current['name']}, which you are working towards")
    elif distances is not None and features["relevance"] >= 0.6 and current and current["topic_id"] != item["topic_id"]:
        parts.append(f"it is directly connected to {current['name']}")
    elif current and current["topic_id"] == item["topic_id"]:
        parts.append("it is the topic you are studying now")
    if prereq_info:
        parts.append("you are ready for it: " + ", ".join(f"{n} {v:.2f}" for n, v in prereq_info))
    if features["difficulty_fit"] >= 0.8:
        parts.append(f"its difficulty ({item.get('level')}) suits your current level on this topic")
    preferred = (context or {}).get("preferred_format") or profile.get("preferred_format")
    if preferred and item.get("format") == preferred:
        article = "an" if str(item["format"])[:1] in "aeiou" else "a"
        parts.append(f"it is {article} {item['format']}, your preferred format")
    minutes = (context or {}).get("minutes_available") or profile.get("minutes_per_day")
    if minutes and item.get("duration_min") and item["duration_min"] <= minutes:
        parts.append(f"it takes {item['duration_min']} min, within your {minutes} min")
    return "Recommended because " + "; ".join(parts[:4]) + "."


def recommend(student_id, top_k=5, context=None, before=None, log=True):
    """
    Ranked next resources for a learner. `before` (ISO time) hides later
    events, for evaluation. Returns {"student_id", "generated_at",
    "recommendations", "current_topic", "learning_path", "cold_start", "latency_ms"}.
    """

    started = time.perf_counter()
    top_k = max(1, min(int(top_k or 5), 50))
    topics = store.topics()
    profile = _profile(student_id)
    mastery = mastery_model.compute(student_id, before=before, level=profile.get("level"))
    events = store.engagement(student_id, before=before)
    history = sorted(store.assessments(student_id, before=before) + events,
                     key=lambda e: e.get("taken_at") or e.get("at") or "")
    completed = {e["content_id"] for e in events if e["event_type"] == "complete" and e["content_id"]}
    started_ids = {e["content_id"] for e in events if e["event_type"] in ("start", "view") and e["content_id"]}
    last_scores = {tid: v["last_score"] for tid, v in mastery.items() if v["last_score"] is not None}

    current_id, current_how = _current_topic(context, history)
    current = topics.get(current_id)
    distances = mastery_model.distances(current_id, topics) if current_id else None
    counts = store.completions_by_content(before=before)
    top_count = max(counts.values(), default=0)

    # Prerequisites of the current topic that are not ready come first
    # (the ones that can be started now: their own prerequisites are
    # ready). Not ready means clearly weak (assessed, below READY_AT); a
    # prerequisite never assessed counts only while the current topic has
    # not been assessed either: a learner with scores on a topic has shown
    # where they stand, so its unassessed foundations are not assumed weak.
    blocked_by = set()
    if current_id:
        current_assessed = bool(mastery.get(current_id, {}).get("evidence"))
        for prereq in mastery_model.prerequisite_chain(current_id, topics)[:-1]:
            info = mastery.get(prereq, {})
            if info.get("mastery", 0) >= READY_AT:
                continue
            if not info.get("evidence") and current_assessed:
                continue
            if all(mastery.get(p, {}).get("mastery", 0) >= READY_AT or
                   (current_assessed and not mastery.get(p, {}).get("evidence"))
                   for p in topics[prereq]["prerequisites"]):
                blocked_by.add(prereq)

    scored = []
    for item in store.content():
        if item["content_id"] in completed or item["topic_id"] not in topics:
            continue
        info = mastery.get(item["topic_id"], {})
        features, m = _features(item, topics, mastery, profile, context, distances, counts, top_count,
                                completed, last_scores)
        if features["readiness"] < BLOCKED_BELOW:
            continue
        if info.get("state") == "mastered" and item["difficulty"] <= m - REDUNDANT_MARGIN:
            continue
        score = sum(WEIGHTS[k] * v for k, v in features.items())
        if item["content_id"] in started_ids:
            score *= 0.8
        if item["topic_id"] in blocked_by:
            score = min(1.0, score + 0.15)
        elif item["topic_id"] == current_id and blocked_by:
            score *= 0.85        # its prerequisites first

        state = info.get("state", "not_assessed")
        if item["topic_id"] in blocked_by:
            action = "prerequisite"
        elif state in ("gap",) or features["reinforcement"] > 0:
            action = "reinforce"
        elif state == "mastered":
            action = "advance"
        else:
            action = "learn_next"
        prereq_info = [(topics[p]["name"], mastery[p]["mastery"])
                       for p in topics[item["topic_id"]]["prerequisites"]
                       if p in mastery and mastery[p]["evidence"]]
        scored.append({
            "content_id": item["content_id"], "title": item["title"], "topic_id": item["topic_id"],
            "topic": topics[item["topic_id"]]["name"], "subject": topics[item["topic_id"]].get("subject"),
            "format": item.get("format"), "difficulty": item["difficulty"], "level": item.get("level"),
            "duration_min": item.get("duration_min"), "learning_outcome": item.get("learning_outcome"),
            "score": round(score, 4), "action": action,
            "topic_mastery": m, "topic_state": state,
            "features": features,
            "reason": _reason(item, topics[item["topic_id"]], features, m, state, last_scores.get(item["topic_id"]),
                              prereq_info, current, distances, profile, context, action),
        })

    # A goal the learner named comes first: resources on topics connected to
    # it (relevance > 0, within 2 steps on the prerequisite graph) and the
    # prerequisites on the way to it rank before unrelated ones, which only
    # fill the remaining places.
    requested = current_how == "requested"
    scored.sort(key=lambda r: (requested and r["features"]["relevance"] == 0
                               and r["action"] != "prerequisite",
                               -r["score"], r["difficulty"], r["content_id"]))
    picked, per_topic = [], {}
    for row in scored:
        if per_topic.get(row["topic_id"], 0) >= MAX_PER_TOPIC:
            continue
        per_topic[row["topic_id"]] = per_topic.get(row["topic_id"], 0) + 1
        picked.append(row)
        if len(picked) == top_k:
            break
    for rank, row in enumerate(picked, 1):
        row["rank"] = rank

    path_topic = current_id or _weakest(mastery)
    result = {
        "student_id": student_id,
        "generated_at": store.now(),
        "recommendations": picked,
        "current_topic": {"topic_id": current_id, "name": current["name"], "chosen_from": current_how}
        if current else None,
        "learning_path": learning_path(path_topic, mastery, topics) if path_topic else [],
        "cold_start": not any(v["evidence"] for v in mastery.values()),
        "candidates": len(scored),
        "latency_ms": round((time.perf_counter() - started) * 1000, 1),
    }
    if log and before is None:
        try:
            store.log_recommendations(student_id, {"top_k": top_k, "context": context or {}}, picked)
        except Exception:  # noqa: BLE001 - logging never blocks a recommendation
            pass
    return result


def _weakest(mastery):
    gaps = [v for v in mastery.values() if v["state"] == "gap"]
    return min(gaps, key=lambda v: v["mastery"])["topic_id"] if gaps else None


def learning_path(topic_id, mastery, topics=None):
    """The topic's prerequisite chain in order, each with mastery and what to do."""

    topics = topics or store.topics()
    path = []
    next_marked = False
    chain = mastery_model.prerequisite_chain(topic_id, topics)
    target_assessed = bool(mastery.get(topic_id, {}).get("evidence"))
    for tid in chain:
        info = mastery.get(tid, {"mastery": None, "evidence": 0, "state": "not_assessed"})
        done = info["state"] == "mastered" or (info["evidence"] and info["mastery"] >= READY_AT
                                               and tid != topic_id)
        if done:
            step = "done"
        elif tid != topic_id and not info["evidence"] and target_assessed:
            step = "unassessed"         # not assumed weak (see recommend)
        else:
            step = "next" if not next_marked else "later"
        next_marked = next_marked or step == "next"
        path.append({"topic_id": tid, "name": topics[tid]["name"], "mastery": info["mastery"],
                     "evidence": info["evidence"], "state": info["state"], "step": step})
    return path


def student_mastery(student_id):
    """GET /api/v1/students/{id}/mastery."""

    topics = store.topics()
    profile = store.get_student(student_id)
    values = mastery_model.compute(student_id, level=(profile or {}).get("level"))
    rows = sorted(({**v, "name": topics.get(v["topic_id"], {}).get("name", v["topic_id"]),
                    "subject": topics.get(v["topic_id"], {}).get("subject")} for v in values.values()
                   if not v["topic_id"].startswith("path:")),        # learning-path topics: see paths.py
                  key=lambda r: (r["subject"] or "", r["name"]))
    return {
        "student_id": student_id,
        "known_student": profile is not None,
        "level": (profile or {}).get("level"),
        "generated_at": store.now(),
        "method": (f"recency-weighted mean of assessment scores (decay {mastery_model.DECAY}), "
                   f"shrunk towards a prior from the learner's level (weight {mastery_model.PRIOR_WEIGHT})"),
        "thresholds": {"gap_below": mastery_model.GAP_BELOW, "mastered_at": mastery_model.MASTERED_AT},
        "topics": rows,
        "gaps": [r["name"] for r in sorted(rows, key=lambda r: r["mastery"]) if r["state"] == "gap"],
        "mastered": [r["name"] for r in rows if r["state"] == "mastered"],
    }
