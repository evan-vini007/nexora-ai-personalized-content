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
#   2. features     each 0-1, from the learner's data (see WEIGHTS)
#   3. score        weighted mean of the features, 0-1. The weights are
#                   fitted from logged interactions when there is enough
#                   data (ranking_model.py: logistic learning-to-rank with
#                   non-negative weights), else the hand-set WEIGHTS below,
#                   which are the documented prior. Then x 0.8 for a
#                   resource already started, x 0.7 for one the learner
#                   skipped, + 0.15 for a weak prerequisite of the current
#                   topic; every part is returned in `factors`
#   4. diversity    at most MAX_PER_TOPIC resources per topic in the top-k;
#                   a weak topic's resources come before those of the weak
#                   topics that build on it (foundations first)
#   5. kind         next_lesson / practice / revision / supplementary /
#                   advanced, from the resource's format and the learner's
#                   state on its topic (see _kind)
#   6. reason       every recommendation states, with the learner's own
#                   numbers, the strongest factors behind it
#
# Content signals (I-EMB, content_embedding.py) are optional: without the
# module, or when it fails, "similarity" and "novelty" are 0 for every
# resource and the ranking is unchanged. Behaviour signals: the format
# preference is learned from completions, re-reads and skips
# (store.engagement_summary, else computed here from the events) and a
# topic re-read several times counts as a sign of struggle.
#
# A learning path (prerequisites in order, with mastery) is returned for
# the current topic, or for the learner's weakest topic.

import time

import content_index
import learner_store as store
import mastery as mastery_model
import ranking_model

try:                                 # I-EMB (optional; see the header)
    import content_embedding
except ImportError:                  # pragma: no cover - depends on the installation
    content_embedding = None

READY_AT = 0.5          # prerequisite mastery at which a topic can be started
BLOCKED_BELOW = 0.35    # readiness under this: the resource is not offered yet
REDUNDANT_MARGIN = 0.15
MAX_PER_TOPIC = 2
MIN_ENGAGEMENT_EVENTS = 3   # behaviour-based format preference needs at least this many events
REREADS_STRUGGLE = 2        # re-reads on a topic (not mastered) that count as struggling
STARTED_FACTOR = 0.8
SKIPPED_FACTOR = 0.7
PREREQUISITE_BOOST = 0.15
UNASSESSED_GAP_SHARE = 0.6  # an assumed gap (no assessment yet) counts this share of a shown one

# The prior (hand-set, documented): used when no fitted weights exist
# (ranking_model.active_weights). The original nine weights keep their
# proportions (x 0.9); the three newer signals get 0.10 in total, small
# because they are not validated on real learners yet. Sum 1.
WEIGHTS = {
    "gap": 0.252,             # 1 - mastery of the resource's topic
    "relevance": 0.198,       # closeness to the current topic on the prerequisite graph
    "difficulty_fit": 0.126,  # difficulty near mastery + 0.1 (just above the current level)
    "readiness": 0.108,       # prerequisite topics mastered
    "reinforcement": 0.072,   # the last assessment on the topic was failed (or the topic is re-read)
    "format_fit": 0.054,      # the learner's declared preferred format
    "time_fit": 0.036,        # fits the learner's available minutes
    "goal": 0.027,            # the topic or subject is one of the learner's goals
    "popularity": 0.027,      # completed by many other learners
    "similarity": 0.05,       # content close to the current topic / a struggled topic (I-EMB)
    "engagement_fit": 0.03,   # format the learner completes rather than skips (behaviour)
    "novelty": 0.02,          # content unlike what the learner already completed (I-EMB)
}
assert abs(sum(WEIGHTS.values()) - 1) < 1e-9
FEATURES = tuple(WEIGHTS)

KINDS = ("next_lesson", "practice", "revision", "supplementary", "advanced")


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

    context = context or {}
    if context.get("topic_id") in store.topics():
        return context["topic_id"], "requested"
    text = context.get("current_topic")
    if text:
        topic_id, score = content_index.match_topic(str(text))
        if topic_id:
            return topic_id, "requested"
    for event in reversed(history):
        if event.get("topic_id") in store.topics():
            return event["topic_id"], "latest activity"
    return None, None


# ------------------------------------------------------------
# BEHAVIOUR: ENGAGEMENT PER FORMAT AND RE-READS PER TOPIC
# ------------------------------------------------------------

def _engagement(student_id, events, by_id, before):
    """
    ({format: {"events", "time_spent_s", "completions", "skips", "rereads"}},
    {topic_id: rereads}). The store's summary (I-EMB) when available and no
    cutoff applies; else from the events (a re-read: a view of a resource
    already viewed or completed).
    """

    seen, per_format, rereads = set(), {}, {}
    for e in events:
        cid = e.get("content_id")
        item = by_id.get(cid)
        if not item:
            continue
        row = per_format.setdefault(item.get("format"), {"events": 0, "time_spent_s": 0.0, "completions": 0,
                                                         "skips": 0, "rereads": 0})
        row["events"] += 1
        row["time_spent_s"] += float(e.get("time_spent_s") or 0)
        if e["event_type"] == "complete":
            row["completions"] += 1
        elif e["event_type"] == "skip":
            row["skips"] += 1
        elif e["event_type"] == "view" and cid in seen:
            row["rereads"] += 1
            rereads[item["topic_id"]] = rereads.get(item["topic_id"], 0) + 1
        if e["event_type"] in ("view", "complete"):
            seen.add(cid)
    summary_fn = getattr(store, "engagement_summary", None)
    if before is None and callable(summary_fn):
        try:
            summary = summary_fn(student_id)
            if isinstance(summary, dict):
                per_format = {k: v for k, v in summary.items() if isinstance(v, dict)}
        except Exception:  # noqa: BLE001 - optional signal (I-EMB); the local count stands
            pass
    return per_format, rereads


def _format_affinity(per_format):
    """{format: 0-1}: smoothed share of positive outcomes (completions, re-reads) against skips."""

    total = sum(int(v.get("events") or 0) for v in per_format.values())
    if total < MIN_ENGAGEMENT_EVENTS:
        return {}
    affinity = {}
    for fmt, v in per_format.items():
        good = float(v.get("completions") or 0) + 0.5 * float(v.get("rereads") or 0)
        bad = float(v.get("skips") or 0)
        affinity[fmt] = round((good + 1) / (good + bad + 2), 3)
    return affinity


# ------------------------------------------------------------
# CONTENT SIGNALS (I-EMB, optional)
# ------------------------------------------------------------

def _content_signals(items, current_id, struggled, completed):
    """
    {content_id: (similarity, novelty, anchor)}: similarity to the current
    topic or a struggled topic (anchor = which), novelty = 1 - closeness to
    the most similar completed resource. {} when I-EMB is unavailable.
    """

    if content_embedding is None:
        return {}
    try:
        import numpy as np
        content_embedding.ensure()
        anchors = []
        for tid, label in ([(current_id, "current")] if current_id else []) + [(t, "struggled") for t in struggled]:
            vec = content_embedding.topic_vector(tid)
            if vec is not None:
                anchors.append((tid, label, np.asarray(vec, dtype=float)))
        done = [content_embedding.vector(cid) for cid in completed]
        done = np.array([np.asarray(v, dtype=float) for v in done if v is not None])
        signals = {}
        for item in items:
            vec = content_embedding.vector(item["content_id"])
            if vec is None:
                continue
            vec = np.asarray(vec, dtype=float)
            best, anchor = 0.0, None
            for tid, label, avec in anchors:
                sim = float(vec @ avec)
                if sim > best:
                    best, anchor = sim, (tid, label)
            novelty = 1.0 - _clamp(float((done @ vec).max())) if len(done) else 1.0
            signals[item["content_id"]] = (round(_clamp(best), 3), round(_clamp(novelty), 3), anchor)
        return signals
    except Exception:  # noqa: BLE001 - an optional signal never breaks a recommendation
        return {}


# ------------------------------------------------------------
# FEATURES, KIND, REASON
# ------------------------------------------------------------

def _features(item, topics, mastery, profile, context, distances, completed_counts, top_count,
              completed, last_scores, by_id=None, affinity=None, signal=None, rereads=0):
    topic_id = item["topic_id"]
    topic = topics.get(topic_id, {})
    m = mastery.get(topic_id, {}).get("mastery", mastery_model.prior_for(profile.get("level")))
    by_id = by_id if by_id is not None else _content_by_id()

    prereqs = topic.get("prerequisites", [])
    readiness = min((_clamp(mastery[p]["mastery"] / READY_AT) for p in prereqs if p in mastery), default=1.0)
    # within a topic: the easier resource it builds on is done, or mastery is above it
    for pid in item.get("prerequisites", []):
        before = by_id.get(pid)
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

    reinforcement = _clamp((0.6 - last) / 0.6) if last is not None and last < 0.6 else 0.0
    if rereads >= REREADS_STRUGGLE and mastery.get(topic_id, {}).get("state") != "mastered":
        reinforcement = max(reinforcement, 0.3)
    similarity, novelty, _ = signal or (0.0, 0.0, None)
    affinity = affinity or {}
    # A gap shown by assessments outranks one assumed from the prior: an
    # unassessed topic's gap counts UNASSESSED_GAP_SHARE (otherwise a never
    # tested topic at the beginner prior 0.30 would look weaker than a
    # failed one at 0.33 and push the real weakness out of the top).
    gap = 1 - m if mastery.get(topic_id, {}).get("evidence") else UNASSESSED_GAP_SHARE * (1 - m)

    return {
        "gap": round(gap, 3),
        "relevance": relevance,
        "difficulty_fit": round(1 - min(1.0, abs(item["difficulty"] - target) / 0.5), 3),
        "readiness": round(readiness, 3),
        "reinforcement": round(reinforcement, 3),
        "format_fit": 0.5 if not preferred else (1.0 if item.get("format") == preferred else 0.3),
        "time_fit": 1.0 if not minutes or not item.get("duration_min") else
        round(_clamp(minutes / item["duration_min"]), 3),
        "goal": 1.0 if goals and (topic.get("name", "").lower() in goals or
                                  (topic.get("subject") or "").lower() in goals) else 0.0,
        "popularity": round(completed_counts.get(item["content_id"], 0) / top_count, 3) if top_count else 0.0,
        "similarity": similarity,
        # unknown format with a known history: neutral, like no history
        "engagement_fit": affinity.get(item.get("format"), 0.5) if affinity else 0.5,
        "novelty": novelty,
    }, m


def _kind(item, action, m, state):
    """
    What the resource is FOR this learner:
      advanced       the topic is mastered (easy material there is already
                     filtered out), or a project on a topic at least developing
      practice       an exercise (or a project for a beginner on the topic)
      revision       the learner is struggling on the topic (failed, gap,
                     re-reading) and the resource is at or below their level
      supplementary  struggling, and the resource adds depth or another angle
      next_lesson    the next thing to learn
    """

    practice = item.get("format") == "exercise" or str(item.get("subtopic") or "").startswith("practice")
    if action == "advance" or state == "mastered":
        return "advanced"
    if item.get("format") == "project":
        return "advanced" if m >= mastery_model.GAP_BELOW else "practice"
    struggling = action == "reinforce" or (action == "prerequisite" and state == "gap")
    if practice:
        return "practice"
    if struggling:
        return "revision" if item["difficulty"] <= m + 0.05 else "supplementary"
    return "next_lesson"


KIND_NOTES = {
    "practice": "Practice: it applies {name} with exercises.",
    "revision": "Revision: it goes back over {name} at your current level.",
    "supplementary": "Supplementary material: another explanation of {name} to fill the gap.",
    "advanced": "Advanced challenge: you are ready to go beyond the basics of {name}.",
}


def _reason(item, topic, features, m, state, last, prereq_info, current, distances, profile, context, action,
            kind=None, signal=None, affinity_counts=None, rereads=0, topics=None):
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
    if rereads >= REREADS_STRUGGLE and features["reinforcement"] > 0:
        parts.append(f"you re-read {name} material {rereads} times")
    weak = [(n, v) for n, v in prereq_info if v < READY_AT]
    if weak:
        parts.append("it comes after its weaker prerequisite " + ", ".join(f"{n} ({v:.2f})" for n, v in weak))
    elif prereq_info:
        parts.append("you are ready for it: " + ", ".join(f"{n} {v:.2f}" for n, v in prereq_info))
    if features["difficulty_fit"] >= 0.8:
        parts.append(f"its difficulty ({item.get('level')}) suits your current level on this topic")
    preferred = (context or {}).get("preferred_format") or profile.get("preferred_format")
    if preferred and item.get("format") == preferred:
        article = "an" if str(item["format"])[:1] in "aeiou" else "a"
        parts.append(f"it is {article} {item['format']}, your preferred format")
    elif affinity_counts and features["engagement_fit"] >= 0.65:
        done, total = affinity_counts
        parts.append(f"you finish most {item['format']}s you open ({done} completed, "
                     f"{total} activities in that format)")
    minutes = (context or {}).get("minutes_available") or profile.get("minutes_per_day")
    if minutes and item.get("duration_min") and item["duration_min"] <= minutes:
        parts.append(f"it takes {item['duration_min']} min, within your {minutes} min")
    if signal and signal[2] and features["similarity"] >= 0.5:
        tid, label = signal[2]
        anchor = (topics or {}).get(tid, {}).get("name", tid)
        what = "the topic you are studying" if label == "current" else "a topic you found hard"
        parts.append(f"its content is close to {anchor}, {what} (similarity {features['similarity']:.2f})")
    reason = "Recommended because " + "; ".join(parts[:5]) + "."
    note = KIND_NOTES.get(kind)
    return reason + (" " + note.format(name=name) if note else "")


# ------------------------------------------------------------
# CANDIDATES AND RANKING
# ------------------------------------------------------------

def _context_state(student_id, context, before):
    """Everything about the learner the scoring needs, read once."""

    topics = store.topics()
    profile = _profile(student_id)
    mastery = mastery_model.compute(student_id, before=before, level=profile.get("level"))
    events = store.engagement(student_id, before=before)
    history = sorted(store.assessments(student_id, before=before) + events,
                     key=lambda e: e.get("taken_at") or e.get("at") or "")
    by_id = _content_by_id()
    current_id, current_how = _current_topic(context, history)
    per_format, rereads = _engagement(student_id, events, by_id, before)
    return {
        "topics": topics, "profile": profile, "mastery": mastery, "events": events, "by_id": by_id,
        "completed": {e["content_id"] for e in events if e["event_type"] == "complete" and e["content_id"]},
        "started": {e["content_id"] for e in events if e["event_type"] in ("start", "view") and e["content_id"]},
        "skipped": {e["content_id"] for e in events if e["event_type"] == "skip" and e["content_id"]},
        "last_scores": {tid: v["last_score"] for tid, v in mastery.items() if v["last_score"] is not None},
        "current_id": current_id, "current_how": current_how,
        "per_format": per_format, "affinity": _format_affinity(per_format), "rereads": rereads,
    }


def _blocked_by(current_id, mastery, topics):
    # Prerequisites of the current topic that are not ready come first
    # (the ones that can be started now: their own prerequisites are
    # ready). Not ready means clearly weak (assessed, below READY_AT); a
    # prerequisite never assessed counts only while no topic built on it has
    # been assessed: a learner with scores on a topic has shown where they
    # stand, so its unassessed foundations are not assumed weak.
    blocked_by = set()
    if not current_id:
        return blocked_by
    known = _shown_by_later(mastery, topics)
    for prereq in mastery_model.prerequisite_chain(current_id, topics)[:-1]:
        info = mastery.get(prereq, {})
        if info.get("mastery", 0) >= READY_AT:
            continue
        if not info.get("evidence") and prereq in known:
            continue
        if all(mastery.get(p, {}).get("mastery", 0) >= READY_AT or
               (p in known and not mastery.get(p, {}).get("evidence"))
               for p in topics[prereq]["prerequisites"]):
            blocked_by.add(prereq)
    return blocked_by


def _shown_by_later(mastery, topics):
    """Topics some assessed topic builds on (their foundations are not assumed weak)."""

    shown = set()
    for tid, info in mastery.items():
        if info.get("evidence") and tid in topics:
            shown.update(mastery_model.prerequisite_chain(tid, topics)[:-1])
    return shown


def _score(student_id, context, before, weights):
    s = _context_state(student_id, context, before)
    topics, mastery, profile = s["topics"], s["mastery"], s["profile"]
    current_id = s["current_id"]
    current = topics.get(current_id)
    distances = mastery_model.distances(current_id, topics) if current_id else None
    counts = store.completions_by_content(before=before)
    top_count = max(counts.values(), default=0)
    blocked_by = _blocked_by(current_id, mastery, topics)
    # a NEW topic (never assessed) is not started on a foundation that
    # assessments showed to be weak; a topic already assessed stays on offer
    # (to reinforce it), and a foundation only assumed weak (never assessed)
    # does not hide anything
    shown_weak = {p for p in blocked_by if mastery.get(p, {}).get("evidence")}
    built_on_blocked = {tid for tid in topics if tid not in blocked_by
                        and not mastery.get(tid, {}).get("evidence")
                        and shown_weak & set(mastery_model.prerequisite_chain(tid, topics)[:-1])}
    total_weight = sum(weights.values()) or 1.0

    open_items = [c for c in store.content() if c["content_id"] not in s["completed"] and c["topic_id"] in topics]
    struggled = sorted(tid for tid, v in s["last_scores"].items() if v < 0.6)
    signals = _content_signals(open_items, current_id, struggled, sorted(s["completed"]))

    scored = []
    for item in open_items:
        info = mastery.get(item["topic_id"], {})
        rereads = s["rereads"].get(item["topic_id"], 0)
        signal = signals.get(item["content_id"])
        features, m = _features(item, topics, mastery, profile, context, distances, counts, top_count,
                                s["completed"], s["last_scores"], s["by_id"], s["affinity"], signal, rereads)
        if features["readiness"] < BLOCKED_BELOW:
            continue
        # a new topic built (further down the chain) on a prerequisite that
        # comes first: not offered until that prerequisite is ready
        # (readiness above sees only the direct prerequisites)
        if item["topic_id"] in built_on_blocked:
            continue
        if info.get("state") == "mastered" and item["difficulty"] <= m - REDUNDANT_MARGIN:
            continue
        factors = {k: round(weights.get(k, 0.0) * features[k] / total_weight, 4) for k in FEATURES}
        base = sum(weights.get(k, 0.0) * features[k] for k in FEATURES) / total_weight
        score = base
        if item["content_id"] in s["started"]:
            score *= STARTED_FACTOR
        if item["content_id"] in s["skipped"]:
            score *= SKIPPED_FACTOR
        if item["topic_id"] in blocked_by:
            score = min(1.0, score + PREREQUISITE_BOOST)
        elif item["topic_id"] == current_id and blocked_by:
            score *= 0.85        # its prerequisites first
        factors["adjustment"] = round(score - base, 4)

        state = info.get("state", "not_assessed")
        if item["topic_id"] in blocked_by:
            action = "prerequisite"
        elif state in ("gap",) or features["reinforcement"] > 0:
            action = "reinforce"
        elif state == "mastered":
            action = "advance"
        else:
            action = "learn_next"
        kind = _kind(item, action, m, state)
        prereq_info = [(topics[p]["name"], mastery[p]["mastery"])
                       for p in topics[item["topic_id"]]["prerequisites"]
                       if p in mastery and mastery[p]["evidence"]]
        fmt_stats = s["per_format"].get(item.get("format")) or {}
        affinity_counts = (int(fmt_stats.get("completions") or 0), int(fmt_stats.get("events") or 0)) \
            if fmt_stats else None
        scored.append({
            "content_id": item["content_id"], "title": item["title"], "topic_id": item["topic_id"],
            "topic": topics[item["topic_id"]]["name"], "subject": topics[item["topic_id"]].get("subject"),
            "format": item.get("format"), "difficulty": item["difficulty"], "level": item.get("level"),
            "duration_min": item.get("duration_min"), "learning_outcome": item.get("learning_outcome"),
            "score": round(_clamp(score), 4), "action": action, "kind": kind,
            "topic_mastery": m, "topic_state": state,
            "features": features, "factors": factors,
            "reason": _reason(item, topics[item["topic_id"]], features, m, state,
                              s["last_scores"].get(item["topic_id"]), prereq_info, current, distances, profile,
                              context, action, kind, signal, affinity_counts, rereads, topics),
        })
    return scored, s


def candidates(student_id, before=None, context=None):
    """Every scored candidate (no top-k, no diversity): training data for ranking_model."""

    weights, _ = ranking_model.active_weights(WEIGHTS)
    return _score(student_id, context, before, weights)[0]


def _foundations_first(picked, mastery, topics):
    """
    Stable reorder: a resource on a weak topic (assessed, below READY_AT)
    moves before the resources of topics that build on it, so a learner
    weak on Loops and Arrays sees Loops first.
    """

    def weak(tid):
        info = mastery.get(tid, {})
        return bool(info.get("evidence")) and info.get("mastery", 1) < READY_AT

    chains = {r["topic_id"]: set(mastery_model.prerequisite_chain(r["topic_id"], topics)[:-1]) for r in picked}
    ordered = []
    for row in picked:
        position = len(ordered)
        for i, earlier in enumerate(ordered):
            if weak(row["topic_id"]) and row["topic_id"] in chains[earlier["topic_id"]]:
                position = i
                break
        ordered.insert(position, row)
    return ordered


def recommend(student_id, top_k=5, context=None, before=None, log=True):
    """
    Ranked next resources for a learner. `before` (ISO time) hides later
    events, for evaluation. Returns {"student_id", "generated_at",
    "recommendations", "ranking", "current_topic", "learning_path",
    "cold_start", "latency_ms"} (I-REC).
    """

    started = time.perf_counter()
    top_k = max(1, min(int(top_k or 5), 50))
    weights, ranking = ranking_model.active_weights(WEIGHTS)
    scored, s = _score(student_id, context, before, weights)
    topics, mastery = s["topics"], s["mastery"]
    current_id, current_how = s["current_id"], s["current_how"]
    current = topics.get(current_id)

    # A goal the learner named comes first: resources on topics connected to
    # it (relevance > 0, within 2 steps on the prerequisite graph) and the
    # prerequisites on the way to it rank before unrelated ones, which only
    # fill the remaining places.
    requested = current_how == "requested"

    def unrelated(r):
        return requested and r["features"]["relevance"] == 0 and r["action"] != "prerequisite"

    scored.sort(key=lambda r: (unrelated(r), -r["score"], r["difficulty"], r["content_id"]))
    picked, per_topic = [], {}
    for row in scored:
        if per_topic.get(row["topic_id"], 0) >= MAX_PER_TOPIC:
            continue
        per_topic[row["topic_id"]] = per_topic.get(row["topic_id"], 0) + 1
        picked.append(row)
        if len(picked) == top_k:
            break
    related = [r for r in picked if not unrelated(r)]
    picked = _foundations_first(related, mastery, topics) + _foundations_first(
        [r for r in picked if unrelated(r)], mastery, topics)
    for rank, row in enumerate(picked, 1):
        row["rank"] = rank

    path_topic = current_id or _weakest(mastery)
    result = {
        "student_id": student_id,
        "generated_at": store.now(),
        "recommendations": picked,
        "ranking": {**ranking, "content_similarity": content_embedding is not None,
                    "learned_format_preference": bool(s["affinity"])},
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
    known = _shown_by_later(mastery, topics)
    for tid in chain:
        info = mastery.get(tid, {"mastery": None, "evidence": 0, "state": "not_assessed"})
        done = info["state"] == "mastered" or (info["evidence"] and info["mastery"] >= READY_AT
                                               and tid != topic_id)
        if done:
            step = "done"
        elif tid != topic_id and not info["evidence"] and tid in known:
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
