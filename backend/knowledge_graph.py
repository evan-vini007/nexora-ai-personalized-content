# ============================================================
# NEXORA - KNOWLEDGE GRAPH AND RECOMMENDATIONS
# ============================================================
#
# The graph is built from the course curricula (data/courses/*.json), so
# it grows with every course added; nothing in it is hand-wired.
#
#   nodes   course, module, lesson (objectives, minutes, difficulty, role),
#           concept (a lesson's topic tags), assessment (module, final)
#   edges   contains      course -> module -> lesson
#           prerequisite  lesson -> the next lesson of its module; the last
#                         lesson of a required module -> the first of the
#                         module that requires it; course -> course
#           covers        lesson -> concept
#           assesses      module assessment -> its lessons;
#                         final assessment -> the modules
#           applies       a module of the "applied" milestone -> each
#                         module it builds on
#           related       lesson <-> lesson of another course with similar
#                         title, objectives and concepts (TF-IDF cosine)
#
#   difficulty   from the course level and the module's place in it: a
#                beginner course starts basic, its second half is
#                intermediate; an intermediate course ends advanced
#   role         foundation / core / applied, from the course milestones
#
# Recommendations (recommend) for one learner come from this graph and the
# learner's records only: progress (course_view), mastery per lesson
# (lesson quizzes and course assessments, mastery.py), the learner's level
# and what was recommended before. Each carries a short reason built from
# that evidence. Mastered lessons are never recommended; a recommendation
# shown several times without being acted on moves down.

import math
import threading
from collections import Counter

import courses
import identity
import learner_store as store
import progress
from learning import words_of

LEVELS = ("basic", "intermediate", "advanced")
COURSE_LEVEL = {"beginner": 0, "intermediate": 1, "advanced": 2}
RELATED_AT = 0.22         # cosine at which two lessons of different courses are related
RELATED_PER_LESSON = 3
MASTERED_AT = 0.8
WEAK_AT = 0.6
REPEAT_FREE = 2           # a recommendation may be shown this often before it moves down
REPEAT_PENALTY = 6

_cache = {"key": None, "graph": None}
_cache_lock = threading.Lock()


def lesson_node_id(course_id, module_id, lesson_id):
    return f"lesson:{course_id}/{module_id}/{lesson_id}"


def _difficulty(course_level, position, total):
    base = COURSE_LEVEL.get(course_level, 0)
    return LEVELS[min(2, base + (1 if total and position / total >= 0.5 else 0))]


def _tokens(text):
    words = words_of(text)
    return words + [f"{a}_{b}" for a, b in zip(words, words[1:])]


def _vectors(docs):
    df = Counter(t for tokens in docs.values() for t in set(tokens))
    n = len(docs)
    vectors = {}
    for key, tokens in docs.items():
        counts = Counter(tokens)
        vec = {t: (1 + math.log(c)) * math.log((1 + n) / (1 + df[t])) for t, c in counts.items()}
        norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
        vectors[key] = {t: v / norm for t, v in vec.items()}
    return vectors


def _cosine(a, b):
    if len(a) > len(b):
        a, b = b, a
    return sum(v * b.get(t, 0.0) for t, v in a.items())


def build():
    """{"nodes": {id: node}, "edges": [{"from", "to", "kind", ...}]} (cached per course catalogue)."""

    listed = courses.list_courses()
    key = tuple((c["id"], c.get("lessons"), c.get("modules")) for c in listed)
    with _cache_lock:
        if _cache["key"] == key:
            return _cache["graph"]

    nodes, edges = {}, []
    docs = {}
    for summary in listed:
        course = courses.get_course(summary["id"])
        if course is None:
            continue
        cid = course["id"]
        nodes[f"course:{cid}"] = {"id": f"course:{cid}", "type": "course", "title": course["title"],
                                  "level": course["level"], "category": course.get("category")}
        for prereq in course["prerequisites"]["courses"]:
            edges.append({"from": f"course:{prereq}", "to": f"course:{cid}", "kind": "prerequisite"})
        role_of = {m["id"]: s["id"] for s in course["milestones"] if s["kind"] == "modules" for m in s["modules"]}
        modules = course["modules_detail"]
        total_lessons = sum(len(m["lessons"]) for m in modules)
        position = 0
        first, last = {}, {}
        for module in modules:
            mid = f"module:{cid}/{module['id']}"
            nodes[mid] = {"id": mid, "type": "module", "title": module["title"], "course_id": cid,
                          "role": role_of.get(module["id"])}
            edges.append({"from": f"course:{cid}", "to": mid, "kind": "contains"})
            aid = f"assessment:{cid}/{module['id']}"
            nodes[aid] = {"id": aid, "type": "assessment", "title": f"Module assessment · {module['title']}",
                          "course_id": cid, "kind": "module", **course["rules"]["module_assessment"]}
            previous = None
            for lesson in module["lessons"]:
                lid = lesson_node_id(cid, module["id"], lesson["id"])
                nodes[lid] = {
                    "id": lid, "type": "lesson", "title": lesson["title"], "course_id": cid,
                    "course_title": course["title"], "module_id": module["id"], "module_title": module["title"],
                    "lesson_id": lesson["id"], "objectives": lesson["objectives"], "minutes": lesson["minutes"],
                    "concepts": lesson["topics"], "difficulty": _difficulty(course["level"], position, total_lessons),
                    "role": role_of.get(module["id"]),
                    "href": f"#/lesson?c={cid}&m={module['id']}&l={lesson['id']}",
                }
                position += 1
                edges.append({"from": mid, "to": lid, "kind": "contains"})
                edges.append({"from": aid, "to": lid, "kind": "assesses"})
                if previous:
                    edges.append({"from": previous, "to": lid, "kind": "prerequisite"})
                previous = lid
                first.setdefault(module["id"], lid)
                for concept in lesson["topics"]:
                    cnode = f"concept:{concept}"
                    nodes.setdefault(cnode, {"id": cnode, "type": "concept", "title": concept})
                    edges.append({"from": lid, "to": cnode, "kind": "covers"})
                docs[lid] = _tokens(" ".join([lesson["title"], *lesson["objectives"], *lesson["topics"],
                                              module["title"]]))
            last[module["id"]] = previous
        for module in modules:
            for required in module["requires"]:
                if last.get(required["id"]) and first.get(module["id"]):
                    edges.append({"from": last[required["id"]], "to": first[module["id"]], "kind": "prerequisite"})
                if role_of.get(module["id"]) == "applied":
                    edges.append({"from": f"module:{cid}/{module['id']}", "to": f"module:{cid}/{required['id']}",
                                  "kind": "applies"})
        fid = f"assessment:{cid}/final"
        nodes[fid] = {"id": fid, "type": "assessment", "title": "Final assessment", "course_id": cid,
                      "kind": "final", **course["rules"]["final_assessment"]}
        for module in modules:
            edges.append({"from": fid, "to": f"module:{cid}/{module['id']}", "kind": "assesses"})

    # related lessons across courses
    vectors = _vectors(docs)
    ids = list(vectors)
    related = {lid: [] for lid in ids}
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            if nodes[a]["course_id"] == nodes[b]["course_id"]:
                continue
            score = _cosine(vectors[a], vectors[b])
            if score >= RELATED_AT:
                related[a].append((score, b))
                related[b].append((score, a))
    seen = set()
    for a, found in related.items():
        for score, b in sorted(found, reverse=True)[:RELATED_PER_LESSON]:
            pair = tuple(sorted((a, b)))
            if pair not in seen:
                seen.add(pair)
                shared = sorted(set(nodes[a]["concepts"]) & set(nodes[b]["concepts"]))
                edges.append({"from": pair[0], "to": pair[1], "kind": "related", "score": round(score, 3),
                              "shared": shared})

    graph = {"nodes": nodes, "edges": edges}
    with _cache_lock:
        _cache.update(key=key, graph=graph)
    return graph


def neighbours(graph, node_id, kind, direction="out"):
    if direction == "out":
        return [e for e in graph["edges"] if e["kind"] == kind and e["from"] == node_id]
    if direction == "in":
        return [e for e in graph["edges"] if e["kind"] == kind and e["to"] == node_id]
    return [e for e in graph["edges"] if e["kind"] == kind and node_id in (e["from"], e["to"])]


def course_graph(course_id, learner=None):
    """The part of the graph for one course (plus related lessons elsewhere), with the learner's state."""

    graph = build()
    if f"course:{course_id}" not in graph["nodes"]:
        return None
    inside = {nid for nid, n in graph["nodes"].items() if n.get("course_id") == course_id}
    inside.add(f"course:{course_id}")
    edges = [e for e in graph["edges"] if e["from"] in inside or e["to"] in inside]
    ids = inside | {e["from"] for e in edges} | {e["to"] for e in edges}
    nodes = {nid: dict(graph["nodes"][nid]) for nid in ids if nid in graph["nodes"]}
    if learner:
        states = _lesson_states(learner)
        rows = store.stored_mastery(learner)
        for nid, node in nodes.items():
            if node["type"] == "lesson":
                node["status"] = states.get(nid, "not_enrolled")
                row = rows.get(nid)
                node["mastery"] = round(row["mastery"], 2) if row and row.get("evidence") else None
    return {"course_id": course_id, "nodes": list(nodes.values()), "edges": edges}


# ------------------------------------------------------------
# RECOMMENDATIONS
# ------------------------------------------------------------

def _lesson_states(learner, views=None):
    states = {}
    for view in views or _views(learner):
        for module in view["modules"]:
            for lesson in module["lessons"]:
                states[lesson_node_id(view["course_id"], module["id"], lesson["id"])] = lesson["status"]
    return states


def _views(learner):
    with store.connect() as db:
        ids = [r["course_id"] for r in db.execute("SELECT course_id FROM enrollments WHERE learner_id = ?",
                                                  (learner,))]
    return [v for v in (progress.course_view(learner, cid) for cid in ids) if v]


def _shown(learner):
    with store.connect() as db:
        return {r["rec_key"]: r["shown"] for r in db.execute(
            "SELECT rec_key, shown FROM recommendations_shown WHERE learner_id = ?", (learner,))}


def log_shown(learner, items):
    stamp = store.now()
    with store.connect() as db:
        for item in items:
            db.execute("INSERT INTO recommendations_shown (learner_id, rec_key, shown, first_shown, last_shown) "
                       "VALUES (?, ?, 1, ?, ?) ON CONFLICT (learner_id, rec_key) DO UPDATE SET shown = shown + 1, "
                       "last_shown = excluded.last_shown", (learner, item["key"], stamp, stamp))


def _pct(row):
    return f"{round(100 * row['mastery'])}%"


def recommend(learner=None, limit=6, log=False):
    """
    [{key, kind, title, course, reason, href, score}], best first. kinds:
    revise, assessment, final, continue, explore, start_course.
    """

    learner = learner or identity.current()
    graph = build()
    nodes = graph["nodes"]
    views = _views(learner)
    states = _lesson_states(learner, views)
    rows = store.stored_mastery(learner)
    lesson_mastery = {nid: row for nid, row in rows.items() if nid.startswith("lesson:") and row.get("evidence")}
    level = (store.get_student(learner) or {}).get("level") or "beginner"
    ready_up_to = {"beginner": 1, "intermediate": 2, "advanced": 2}.get(level, 1)
    items = []

    def add(key, kind, title, reason, href, score, course=None, extra=None):
        items.append({"key": key, "kind": kind, "title": title, "reason": reason, "href": href,
                      "score": score, "course": course, **(extra or {})})

    for view in views:
        cid = view["course_id"]
        nxt = view.get("next") or {}
        current = view.get("current")
        current_id = lesson_node_id(cid, current["module_id"], current["lesson_id"]) if current else None

        # 1. revise: a studied lesson the results say is weak; first if what comes next builds on it
        for nid, row in lesson_mastery.items():
            node = nodes.get(nid)
            if not node or node["course_id"] != cid or row["mastery"] >= WEAK_AT:
                continue
            dependents = [e["to"] for e in neighbours(graph, nid, "prerequisite")]
            blocking = current_id in dependents or any(states.get(d) in ("available", "in_progress")
                                                        for d in dependents)
            then = nodes[dependents[0]]["title"] if dependents else None
            add(f"revise:{nid}", "revise", node["title"],
                f"Your results on this lesson are at {_pct(row)}"
                + (f"; “{then}” builds on it, so revise it first." if then and blocking else
                   "; revising it will make the rest of the course easier."),
                node["href"], 95 if blocking else 70, view["title"], {"mastery": round(row["mastery"], 2)})

        # 2. an assessment that is ready
        for module in view["modules"]:
            if module["assessment"]["status"] == "available":
                ma = module["assessment"]
                later = next((m["title"] for m in view["modules"] if any(r["id"] == module["id"] for r in m["requires"])),
                             None)
                add(f"assessment:{cid}/{module['id']}", "assessment", f"Module assessment · {module['title']}",
                    f"You completed all {module['lessons_total']} lessons of this module. The assessment "
                    f"({ma['questions']} questions, pass mark {ma['pass_percent']}%) completes it"
                    + (f" and opens “{later}”." if later else "."),
                    f"#/assessment?c={cid}&m={module['id']}", 90, view["title"])
        if view["final_assessment"]["status"] == "available":
            fa = view["final_assessment"]
            add(f"assessment:{cid}/final", "final", f"Final assessment · {view['title']}",
                f"Every module is complete. The final assessment covers the whole course: {fa['questions']} "
                f"questions, pass mark {fa['pass_percent']}%, {fa['attempts_left']} attempt"
                f"{'s' if fa['attempts_left'] != 1 else ''} left.",
                f"#/assessment?c={cid}&final=1", 92, view["title"])

        # 3. continue: the next lesson of the course
        if nxt.get("kind") == "lesson" and nxt.get("lesson_id"):
            nid = lesson_node_id(cid, nxt["module_id"], nxt["lesson_id"])
            node = nodes.get(nid)
            before = [nodes[e["from"]] for e in neighbours(graph, nid, "prerequisite", "in") if e["from"] in nodes]
            weak_before = [b for b in before if b["id"] in lesson_mastery and lesson_mastery[b["id"]]["mastery"] < WEAK_AT]
            if node:
                reason = (f"Next in {view['title']}" + (f", after “{before[0]['title']}”" if before else "")
                          + f": {node['objectives'][0][0].lower() + node['objectives'][0][1:]}." if node["objectives"]
                          else f"Next in {view['title']}.")
                add(f"continue:{nid}", "continue", node["title"], reason, node["href"],
                    60 if weak_before else 80, view["title"], {"minutes": node["minutes"]})

    # 4. explore: a lesson of another course related to one the learner has mastered
    mastered = [nid for nid, row in lesson_mastery.items() if row["mastery"] >= MASTERED_AT]
    enrolled = {v["course_id"] for v in views}
    offered = set()
    for nid in mastered:
        for edge in neighbours(graph, nid, "related", "both"):
            other = edge["to"] if edge["from"] == nid else edge["from"]
            target = nodes.get(other)
            if not target or other in offered or states.get(other) == "completed" or other in lesson_mastery:
                continue
            if LEVELS.index(target["difficulty"]) > ready_up_to:
                continue
            course_node = nodes[f"course:{target['course_id']}"]
            prereqs = [e["from"].split(":", 1)[1] for e in neighbours(graph, course_node["id"], "prerequisite", "in")]
            if target["course_id"] not in enrolled and any(p not in enrolled for p in prereqs):
                continue
            offered.add(other)
            shared = ", ".join(edge.get("shared") or []) or "the same ideas"
            source = nodes[nid]
            if target["course_id"] in enrolled and states.get(other) in ("available", "in_progress"):
                href, kind = target["href"], "explore"
            else:
                href, kind = f"#/course?c={target['course_id']}", "explore"
            add(f"explore:{other}", kind, target["title"],
                f"You mastered “{source['title']}” ({_pct(lesson_mastery[nid])}); this {target['course_title']} "
                f"lesson takes {shared} further.", href, 50 + round(20 * edge["score"]), target["course_title"])

    # 5. courses to start: first those whose earlier courses the learner has
    # completed, then those that need nothing before them, for the
    # learner's level, while no course is in progress. (Offered only before
    # the first enrollment, a learner who had completed a course was
    # recommended nothing at all.)
    completed = {v["course_id"] for v in views if v.get("completed")}
    studying = any(not v.get("completed") for v in views)
    for nid, node in nodes.items():
        if node["type"] != "course" or nid.split(":", 1)[1] in enrolled:
            continue
        needs = [e["from"].split(":", 1)[1] for e in neighbours(graph, nid, "prerequisite", "in")]
        if needs:
            if not all(c in completed for c in needs):
                continue
            names = " and ".join(nodes[f"course:{c}"]["title"] for c in needs)
            add(f"start:{nid}", "start_course", node["title"],
                f"It builds on {names}, which you have completed.",
                f"#/course?c={nid.split(':', 1)[1]}", 75, node["title"])
            continue
        if studying:
            continue
        fits = COURSE_LEVEL.get(node["level"], 0) <= (0 if level == "beginner" else 1)
        add(f"start:{nid}", "start_course", node["title"],
            f"No earlier course is needed, and it starts at a {node['level']} level"
            + (" that suits you." if fits else "."),
            f"#/course?c={nid.split(':', 1)[1]}", 40 if fits else 30, node["title"])

    # recommended many times without being acted on: lower
    shown = _shown(learner)
    for item in items:
        times = shown.get(item["key"], 0)
        if times > REPEAT_FREE and item["kind"] not in ("assessment", "final"):
            item["score"] -= REPEAT_PENALTY * (times - REPEAT_FREE)
            item["shown_before"] = times
    items.sort(key=lambda i: -i["score"])
    unique, seen = [], set()
    for item in items:
        if item["key"] not in seen:
            seen.add(item["key"])
            unique.append(item)
    result = unique[:limit]
    if log and result:
        log_shown(learner, result)
    return result
