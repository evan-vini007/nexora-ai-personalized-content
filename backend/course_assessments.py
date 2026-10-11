# ============================================================
# NEXORA - COURSE ASSESSMENTS (module and final)
# ============================================================
#
# A module assessment tests the objectives of the module's lessons; the
# final assessment covers every module of the course. Both are built
# from what the learner actually studied, aligned with the curriculum:
#
#   1. scope       the completed lessons of the module (or of the course),
#                  each with its learning objectives and the AI lesson the
#                  learner read (every ready level of it)
#   2. facts       the lesson's distinct facts (quiz.knowledge_targets);
#                  for each objective the fact that matches it best comes
#                  first, so every objective is asked about before any
#                  lesson gets a second question
#   3. blueprint   the course's question count (rules) plus spares,
#                  spread over the lessons (module) or the modules
#                  (final, each module at least once), extra questions on
#                  the lessons the learner is weakest in; facts asked in
#                  earlier attempts are used last
#   4. write       the existing quiz pipeline, a few slots per round:
#                  validation, duplicates, NLI key check, blind re-answer;
#                  then one replacement round on other facts of the same
#                  lessons. Bounded by BUDGET_S, never more rounds.
#   5. grade       on the server (quiz.submit); the attempt is recorded in
#                  progress (pass mark, attempts, wait), and every lesson
#                  tested gets a mastery score of its own
#
# A complete assessment needs the course's full question count: with
# fewer verified questions it is not shortened, it fails with a plain
# message and can be prepared again.
#
# Preparation takes one to a few minutes with a 3B model, so it runs in
# the background: the page asks for it, then follows its status.

import random
import threading
import time
import uuid

import courses
import history
import identity
import learner_store as store
import learning
import mastery
import progress
import quiz as engine
from llm import LLMUnavailable

SPARE = {"module": 2, "final": 4}
ROUND_SIZE = 6                    # slots per writing call
BUDGET_S = {"module": 180, "final": 420}
REPLACE_WITHIN = 0.6              # the replacement round only within this share of the budget
FACTS_PER_LESSON_IN_PROMPT = 6

FAILED_MESSAGE = ("The assessment could not be prepared completely this time. Your lessons and attempts are "
                  "unaffected; prepare it again in a moment.")

_lock = threading.Lock()
_running = set()


class AssessmentError(Exception):
    def __init__(self, message, status=409, reason="unavailable"):
        super().__init__(message)
        self.status, self.reason = status, reason


def now():
    return store.now()


def lesson_topic_id(course_id, module_id, lesson_id):
    return f"lesson:{course_id}/{module_id}/{lesson_id}"


# ------------------------------------------------------------
# RECORDS
# ------------------------------------------------------------

def _row(assessment_id, learner):
    with store.connect() as db:
        row = db.execute("SELECT * FROM course_assessments WHERE assessment_id = ? AND learner_id = ?",
                         (assessment_id, learner)).fetchone()
    return dict(row) if row else None


def _update(assessment_id, **fields):
    fields["updated_at"] = now()
    with store.connect() as db:
        db.execute(f"UPDATE course_assessments SET {', '.join(f'{k} = ?' for k in fields)} WHERE assessment_id = ?",
                   (*fields.values(), assessment_id))


def _open(learner, course_id, kind, module_id):
    """The newest assessment of this kind that is being prepared or waiting to be taken."""

    with store.connect() as db:
        row = db.execute("SELECT * FROM course_assessments WHERE learner_id = ? AND course_id = ? AND kind = ? "
                         "AND IFNULL(module_id, '') = ? AND status IN ('preparing', 'ready') "
                         "ORDER BY created_at DESC LIMIT 1",
                         (learner, course_id, kind, module_id or "")).fetchone()
    return dict(row) if row else None


def _previous_sources(learner, course_id, kind, module_id, attempts=2):
    """The questions and facts of the last attempts (their facts are asked last this time)."""

    with store.connect() as db:
        rows = db.execute("SELECT quiz_id FROM course_assessments WHERE learner_id = ? AND course_id = ? "
                          "AND kind = ? AND IFNULL(module_id, '') = ? AND quiz_id IS NOT NULL "
                          "ORDER BY created_at DESC LIMIT ?",
                          (learner, course_id, kind, module_id or "", attempts)).fetchall()
    sources = []
    for row in rows:
        found, _ = learning.get_quiz(row["quiz_id"])
        sources += [{"question": q["question"], "source": q.get("source")} for q in (found or {}).get("questions", [])]
    return sources


# ------------------------------------------------------------
# 1-3. SCOPE, FACTS, BLUEPRINT
# ------------------------------------------------------------

def scope(view, kind, module_id=None):
    """[unit]: the completed lessons the assessment covers, in course order."""

    units = []
    for module in view["modules"]:
        if kind == "module" and module["id"] != module_id:
            continue
        for lesson in module["lessons"]:
            if lesson["status"] == "completed" and lesson.get("interaction_id"):
                units.append({"key": f"{module['id']}/{lesson['id']}", "module_id": module["id"],
                              "module_title": module["title"], "lesson_id": lesson["id"],
                              "title": lesson["title"], "objectives": lesson.get("objectives") or [],
                              "interaction_id": lesson["interaction_id"]})
    return units


def lesson_texts(interaction):
    """The lesson's ready answers, the level the learner studied first."""

    if not interaction:
        return []
    studied = interaction.get("selected_level") or (interaction.get("preferences") or {}).get("level")
    order = [studied] + [lv for lv in learning.LEVELS if lv != studied]
    return [text for text in (engine.lesson_of(interaction, lv) for lv in order if lv) if text.strip()]


def aligned_facts(unit, texts):
    """
    [(fact, objective or None)]: for each objective the fact of the lesson
    that matches it best, then the lesson's other facts.
    """

    facts = []
    for text in texts:
        for fact in engine.knowledge_targets(text):
            if not any(engine._overlap(fact, kept) >= engine.SAME_FACT_AT for kept in facts):
                facts.append(fact)
    facts = [f for f in facts if not engine.is_analogy(f)] + [f for f in facts if engine.is_analogy(f)]
    chosen, used = [], set()
    title_words = engine._words(unit["title"])
    for objective in unit["objectives"]:
        wanted = engine._words(objective) | title_words
        best = max((f for f in facts if f not in used),
                   key=lambda f: (len(engine._words(f) & engine._words(objective)), len(engine._words(f) & wanted)),
                   default=None)
        if best is not None and engine._words(best) & engine._words(objective):
            chosen.append((best, objective))
            used.add(best)
    return chosen + [(f, None) for f in facts if f not in used]


def _fresh_first(pairs, avoid):
    used = [a.get("source") for a in avoid if a.get("source")]
    fresh = [p for p in pairs if not any(engine._overlap(p[0], u) >= engine.SAME_FACT_AT for u in used)]
    return fresh + [p for p in pairs if p not in fresh]


def blueprint(kind, units, facts, planned, weakness, avoid=()):
    """
    [(unit, fact, objective)] of `planned` slots. Module: round-robin over
    the lessons. Final: round-robin over the modules (each at least once),
    and within a module over its lessons. The weakest go first in each
    round after the first.
    """

    pools = {u["key"]: _fresh_first(facts.get(u["key"], []), avoid) for u in units}
    units = [u for u in units if pools[u["key"]]]
    if not units:
        return []
    groups = {}
    for unit in units:
        groups.setdefault(unit["module_id"] if kind == "final" else unit["key"], []).append(unit)
    order = list(groups)
    turn = {g: 0 for g in order}           # which lesson of the group asks next
    plan, round_no = [], 0
    while len(plan) < planned:
        keys = order if round_no == 0 else sorted(order, key=lambda g: min(weakness(u) for u in groups[g]))
        added = False
        for group in keys:
            members = groups[group]
            for _ in range(len(members)):
                unit = members[turn[group] % len(members)]
                turn[group] += 1
                if pools[unit["key"]]:
                    fact, objective = pools[unit["key"]].pop(0)
                    plan.append((unit, fact, objective))
                    added = True
                    break
            if len(plan) >= planned:
                break
        if not added:
            break
        round_no += 1
    return plan


# ------------------------------------------------------------
# 4. WRITE (in the background)
# ------------------------------------------------------------

def build(record, course, view, llm, nli, rng=None, deadline_s=None):
    """
    The assessment quiz (saved with learning.save_quiz), or raises
    AssessmentError. record: the course_assessments row.
    """

    started = time.monotonic()
    kind, module_id = record["kind"], record["module_id"]
    budget = deadline_s or BUDGET_S[kind]
    rules = course["rules"]["module_assessment" if kind == "module" else "final_assessment"]
    need = int(rules["questions"])
    if llm is None or not llm.is_available():
        raise AssessmentError("Assessments are written and checked by the local AI model, which is not "
                              "available right now. Start it and prepare the assessment again.", 422)

    units = scope(view, kind, module_id)
    facts = {u["key"]: aligned_facts(u, lesson_texts(history.get(u["interaction_id"]))) for u in units}
    mastery_rows = store.stored_mastery(record["learner_id"])

    def weakness(unit):
        row = mastery_rows.get(lesson_topic_id(course["id"], unit["module_id"], unit["lesson_id"]))
        return row["mastery"] if row and row.get("evidence") else 0.65

    avoid = _previous_sources(record["learner_id"], course["id"], kind, module_id)
    plan = blueprint(kind, units, facts, need + SPARE[kind], weakness, avoid)
    if len(plan) < need:
        raise AssessmentError("The lessons you studied do not give enough distinct points for this assessment. "
                              "Open each lesson once more at another level, then prepare it again.", 409, "too_few")

    level = (store.get_student(record["learner_id"]) or {}).get("level") or "intermediate"
    difficulties, _ = engine.difficulty_mix(level if level in learning.LEVELS else "intermediate", None)
    unit_of_fact = {fact: (unit, objective) for unit, fact, objective in plan}
    accepted, dropped, calls, latency, model, nli_used = [], [], 0, 0, None, False
    subject = course["title"]

    def run_round(slots):
        nonlocal calls, latency, model, nli_used
        keys = []
        for slot in slots:
            key = unit_of_fact[slot["target"]][0]["key"]
            if key not in keys:
                keys.append(key)
        sections = []
        for key in keys:
            unit = next(u for u in units if u["key"] == key)
            own = [s["target"] for s in slots if unit_of_fact[s["target"]][0]["key"] == key]
            more = [f for f, _ in facts[key] if f not in own][:max(0, FACTS_PER_LESSON_IN_PROMPT - len(own))]
            sections.append(f"## {unit['title']}\n" + "\n".join(f"- {f}" for f in own + more))
        run = engine._Run(subject, "\n\n".join(sections), level, llm, nli, avoid + accepted,
                          rng or random.Random())
        failed = run.round(slots)
        accepted.extend(run.accepted)
        dropped.extend(run.dropped)
        calls += run.calls
        latency += run.latency
        model = run.model or model
        nli_used = nli_used or run.nli_used
        return failed

    failed = []
    position = 0
    for start in range(0, len(plan), ROUND_SIZE):
        if len(accepted) >= need or time.monotonic() - started > budget:
            break
        chunk = [fact for _, fact, _ in plan[start:start + ROUND_SIZE]]
        failed += run_round(engine.make_slots(chunk, difficulties, start=position))
        position += len(chunk)
        _update(record["assessment_id"], progress=f"{min(len(accepted), need)} of {need} questions checked")

    if len(accepted) < need and failed and time.monotonic() - started < budget * REPLACE_WITHIN:
        # once more for the failed slots, on another fact of the same lesson
        replacements = []
        for slot in failed:
            unit, objective = unit_of_fact[slot["target"]]
            other = next((f for f, _ in facts[unit["key"]] if f not in unit_of_fact and f not in replacements), None)
            if other:
                unit_of_fact[other] = (unit, objective)
                replacements.append(other)
        for start in range(0, len(replacements), ROUND_SIZE):
            if len(accepted) >= need or time.monotonic() - started > budget:
                break
            run_round(engine.make_slots(replacements[start:start + ROUND_SIZE], difficulties, start=position))
            position += ROUND_SIZE

    if len(accepted) < need:
        print(f"COURSE ASSESSMENT: {len(accepted)} of {need} questions accepted; dropped: {dropped[:12]}")
        raise AssessmentError(FAILED_MESSAGE, 503, "unverified")

    # in course order, then by objective
    order = {u["key"]: i for i, u in enumerate(units)}
    questions = sorted(accepted[:need], key=lambda q: order[unit_of_fact[q["source"]][0]["key"]])
    topic_of, objective_of = {}, {}
    for number, question in enumerate(questions, 1):
        unit, objective = unit_of_fact[question["source"]]
        question["id"] = f"q{number}"
        question["concept"] = unit["title"]
        topic_of[question["id"]] = unit["key"]
        if objective:
            objective_of[question["id"]] = objective

    module = next((m for m in course["modules_detail"] if m["id"] == module_id), None)
    label = f"Module assessment · {module['title']}" if kind == "module" else "Final assessment"
    made = {
        "id": uuid.uuid4().hex,
        "created_at": learning.now(),
        "interaction_id": None,
        "level": level,
        "topic_key": learning.topic_key(course["title"]),
        "topic": course["title"],
        "domain": None, "area": None,
        "question_text": label,
        "adaptation": None,
        "topic_state_before": None,
        "questions": questions,
        "next_topics": [],
        "assessment_kind": kind,
        "assessment_label": label,
        "course_id": course["id"],
        "module_id": module_id,
        "course_assessment": record["assessment_id"],
        "topic_of": topic_of,
        "objective_of": objective_of,
        "blueprint": [{"lesson": u["title"], "objective": o, "target": f[:120]} for u, f, o in plan],
        "generator": {
            "model": model, "latency_ms": latency, "model_calls": calls,
            "seconds": round(time.monotonic() - started, 1), "planned": len(plan), "dropped": dropped[:12],
            "key_check": ("each key supported by your lessons (NLI model) and confirmed by a blind re-answer"
                          if nli_used else "each key confirmed by a blind re-answer; the NLI check was off"),
        },
    }
    learning.save_quiz(made)
    return made


def _prepare(assessment_id, learner, llm_factory, nli_factory):
    try:
        record = _row(assessment_id, learner)
        course = courses.get_course(record["course_id"])
        view = progress.course_view(learner, record["course_id"])
        made = build(record, course, view, llm_factory(), nli_factory())
        _update(assessment_id, status="ready", quiz_id=made["id"], error=None,
                progress=f"{len(made['questions'])} of {len(made['questions'])} questions checked")
    except AssessmentError as error:
        _update(assessment_id, status="failed", error=str(error))
    except (LLMUnavailable, Exception) as error:  # noqa: BLE001 - never an internal error to the learner
        print("COURSE ASSESSMENT ERROR:", repr(error))
        _update(assessment_id, status="failed", error=FAILED_MESSAGE)
    finally:
        with _lock:
            _running.discard(assessment_id)


def _launch(record, llm_factory, nli_factory):
    with _lock:
        if record["assessment_id"] in _running:
            return
        _running.add(record["assessment_id"])
    identity.start_thread(lambda: _prepare(record["assessment_id"], record["learner_id"], llm_factory, nli_factory),
                          name="course-assessment")


# ------------------------------------------------------------
# REQUESTS
# ------------------------------------------------------------

def eligibility(view, kind, module_id=None):
    """(allowed, reason shown to the learner)."""

    if not view["enrolled"]:
        return False, "Enroll in the course first."
    if kind == "module":
        module = next((m for m in view["modules"] if m["id"] == module_id), None)
        if module is None:
            raise AssessmentError("There is no such module.", 404, "unknown_module")
        status = module["assessment"]["status"]
        if status == "passed":
            return False, "You have already passed this module assessment."
        if status != "available":
            left = module["lessons_total"] - module["lessons_completed"]
            return False, (f"Complete the module's lessons first ({left} left)." if left
                           else "This module is not open yet.")
        return True, ""
    if kind != "final":
        raise AssessmentError("Unknown assessment.", 400, "unknown_kind")
    final = view["final_assessment"]
    reasons = {
        "passed": "You have already passed the final assessment.",
        "locked": "The final assessment opens when every module is completed.",
        "no_attempts_left": f"You have used all {final['max_attempts']} attempts of the final assessment.",
        "waiting": f"Your next attempt opens at {final.get('next_attempt_at')} (UTC).",
    }
    if final["status"] != "available":
        return False, reasons.get(final["status"], "The final assessment is not open.")
    return True, ""


def start(learner, course_id, kind, module_id, llm_factory, nli_factory):
    """
    An assessment being prepared or ready to take. An unfinished one of the
    same kind is returned again (never re-rolled before it is submitted).
    """

    view = progress.course_view(learner, course_id)
    if view is None:
        raise AssessmentError("There is no such course.", 404, "unknown_course")
    module_id = module_id if kind == "module" else None
    existing = _open(learner, course_id, kind, module_id)
    if existing:
        if existing["status"] == "preparing":
            _launch(existing, llm_factory, nli_factory)        # e.g. after a server restart
        return existing
    allowed, reason = eligibility(view, kind, module_id)
    if not allowed:
        raise AssessmentError(reason, 409, "locked")
    record = {"assessment_id": uuid.uuid4().hex, "learner_id": learner, "course_id": course_id, "kind": kind,
              "module_id": module_id, "status": "preparing", "quiz_id": None, "created_at": now(),
              "updated_at": now(), "progress": "Planning the questions", "error": None}
    with store.connect() as db:
        db.execute("INSERT INTO course_assessments (assessment_id, learner_id, course_id, kind, module_id, status, "
                   "quiz_id, created_at, updated_at, progress, error) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                   tuple(record[k] for k in ("assessment_id", "learner_id", "course_id", "kind", "module_id",
                                             "status", "quiz_id", "created_at", "updated_at", "progress", "error")))
    _launch(record, llm_factory, nli_factory)
    return record


def state(learner, assessment_id):
    """The assessment as the page sees it: status, rules, the questions (no key) or the result."""

    record = _row(assessment_id, learner)
    if record is None:
        return None
    course = courses.get_course(record["course_id"])
    rules = course["rules"]["module_assessment" if record["kind"] == "module" else "final_assessment"]
    body = {"assessment": {k: record[k] for k in ("assessment_id", "course_id", "kind", "module_id", "status",
                                                  "created_at", "progress", "error")},
            "rules": rules, "quiz": None, "result": None}
    if record["quiz_id"]:
        found, result = learning.get_quiz(record["quiz_id"])
        if found:
            body["quiz"] = engine.public(found)
            body["quiz"]["objectives"] = sorted({o for o in (found.get("objective_of") or {}).values()})
        if result:
            body["result"] = {**result, **outcome(found, result)}
    return body


# ------------------------------------------------------------
# 5. AFTER GRADING
# ------------------------------------------------------------

def per_lesson(quiz, result):
    """[{key, title, module_id, lesson_id, correct, total}] in course order."""

    scores = {}
    for answer in result.get("answers", []):
        key = (quiz.get("topic_of") or {}).get(answer["id"])
        if key:
            entry = scores.setdefault(key, {"key": key, "title": answer["concept"], "correct": 0, "total": 0})
            entry["total"] += 1
            entry["correct"] += 1 if answer["is_correct"] else 0
    for entry in scores.values():
        entry["module_id"], entry["lesson_id"] = entry["key"].split("/", 1)
    return list(scores.values())


def outcome(quiz, result):
    """Pass or not, per-lesson scores and what to revise (no writes)."""

    course = courses.get_course(quiz["course_id"])
    kind = quiz["assessment_kind"]
    rules = course["rules"]["module_assessment" if kind == "module" else "final_assessment"]
    lessons = per_lesson(quiz, result)
    weak = [l for l in lessons if l["correct"] / l["total"] < 0.6]
    return {
        "course_id": course["id"], "kind": kind, "module_id": quiz.get("module_id"),
        "pass_percent": rules["pass_percent"], "passed": result["accuracy"] >= rules["pass_percent"],
        "lessons": lessons,
        "revise": [{**l, "href": f"#/lesson?c={course['id']}&m={l['module_id']}&l={l['lesson_id']}"} for l in weak],
    }


def record_result(quiz, result, learner=None):
    """
    A graded course assessment: the attempt (pass mark, attempts and wait
    are progress.py's), a mastery score per lesson tested, and the record
    marked submitted. Idempotent: every write carries the quiz id.
    """

    learner = learner or identity.current()
    course = courses.get_course(quiz["course_id"])
    progress.record_attempt(learner, quiz["course_id"], quiz["assessment_kind"], result["correct"], result["total"],
                            module_id=quiz.get("module_id"), ref=f"quiz:{quiz['id']}",
                            submitted_at=result.get("submitted_at"))
    store.upsert_student(learner)
    for lesson in per_lesson(quiz, result):
        topic_id = lesson_topic_id(quiz["course_id"], lesson["module_id"], lesson["lesson_id"])
        store.ensure_topic(topic_id, lesson["title"], course["title"])
        store.add_assessment(learner, topic_id, lesson["correct"], lesson["total"],
                             kind=f"course_{quiz['assessment_kind']}", taken_at=result.get("submitted_at"),
                             source="app", ref=f"quiz:{quiz['id']}:{lesson['key']}")
    mastery.refresh(learner)
    if quiz.get("course_assessment"):
        _update(quiz["course_assessment"], status="submitted")
    out = outcome(quiz, result)
    out["progress"] = progress.course_view(learner, quiz["course_id"])
    return out


def record_lesson_quiz(quiz, result, learner=None):
    """A lesson's own quiz (on its AI lesson) is evidence on that lesson too."""

    learner = learner or identity.current()
    if not quiz.get("interaction_id") or not result.get("total"):
        return None
    with store.connect() as db:
        row = db.execute("SELECT course_id, module_id, lesson_id FROM lesson_progress WHERE learner_id = ? "
                         "AND interaction_id = ?", (learner, quiz["interaction_id"])).fetchone()
    if row is None:
        return None
    course = courses.get_course(row["course_id"])
    lesson = next((l for m in course["modules_detail"] if m["id"] == row["module_id"]
                   for l in m["lessons"] if l["id"] == row["lesson_id"]), None) if course else None
    if lesson is None:
        return None
    topic_id = lesson_topic_id(row["course_id"], row["module_id"], row["lesson_id"])
    store.ensure_topic(topic_id, lesson["title"], course["title"])
    store.add_assessment(learner, topic_id, result["correct"], result["total"], kind="lesson_quiz",
                         taken_at=result.get("submitted_at"), source="app", ref=f"quiz:{quiz['id']}:lesson")
    mastery.refresh(learner)
    return topic_id
