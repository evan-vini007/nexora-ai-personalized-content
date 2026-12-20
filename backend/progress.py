# ============================================================
# NEXORA - COURSE PROGRESS
# ============================================================
#
# Enrollment, lesson progress, module and course completion, milestones
# and the next activity - all derived from records in the learner store,
# never from what the page claims.
#
#   enroll -> the first modules (those that require nothing) open
#   a lesson opens when the lesson before it in its module is completed
#   a course can be enrolled in and its lessons opened only once it is
#   published: every lesson prepared and verified in advance
#   (course_prep.py; config.REQUIRE_PREPARED_COURSES)
#   a lesson is STARTED when its lesson is in the learner's history,
#   linked to the lesson (a copy of the prepared lesson, or one generated
#   on request), and COMPLETED when the learner marks it done after that,
#   having gone through its slides when it has a deck - never by opening
#   or clicking alone. Completion is not mastery: mastery comes from quiz and
#   assessment scores (mastery.py), completion only from studying.
#   a module is COMPLETED when all its lessons are completed AND its module
#   assessment is passed (course_assessment_attempts, kind "module")
#   a module opens when every module it requires is completed
#   the final assessment opens when every module is completed; the course
#   is completed when it is passed, within the attempt and wait rules
#
# Overall progress counts every requirement of the course: each lesson,
# each module assessment and the final assessment.
#
# learner_id(): the local learner for now; accounts and guest sessions
# (Phase 4) replace only this function.

import copy
import json
import uuid
from datetime import datetime, timedelta, timezone

import config
import course_prep
import curated
import identity
import courses
import history
import learner_store as store
import quiz as quiz_engine
import quiz_prep
import slides


class ProgressError(Exception):
    """A request the learner's progress does not allow. status: HTTP status to answer with."""

    def __init__(self, message, status=409, reason="locked"):
        super().__init__(message)
        self.status = status
        self.reason = reason


def learner_id():
    return identity.current()


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _parse(stamp):
    return datetime.fromisoformat(stamp) if stamp else None


# ------------------------------------------------------------
# RECORDS
# ------------------------------------------------------------

def enrollment(learner, course_id):
    with store.connect() as db:
        row = db.execute("SELECT * FROM enrollments WHERE learner_id = ? AND course_id = ?",
                         (learner, course_id)).fetchone()
    return dict(row) if row else None


def enroll(learner, course_id):
    """(enrollment, created). Raises ProgressError(404) for an unknown course."""

    if courses.get_course(course_id) is None:
        raise ProgressError("There is no such course.", 404, "unknown_course")
    existing = enrollment(learner, course_id)
    if not existing:
        _require_published(course_id)
    if existing:
        return existing, False
    with store.connect() as db:
        db.execute("INSERT OR IGNORE INTO enrollments (learner_id, course_id, enrolled_at) VALUES (?, ?, ?)",
                   (learner, course_id, now()))
    return enrollment(learner, course_id), True


def _lesson_rows(learner, course_id):
    with store.connect() as db:
        rows = db.execute("SELECT * FROM lesson_progress WHERE learner_id = ? AND course_id = ?",
                          (learner, course_id)).fetchall()
    return {(r["module_id"], r["lesson_id"]): dict(r) for r in rows}


def attempts(learner, course_id, kind=None, module_id=None):
    sql = "SELECT * FROM course_assessment_attempts WHERE learner_id = ? AND course_id = ?"
    args = [learner, course_id]
    if kind:
        sql += " AND kind = ?"
        args.append(kind)
    if module_id:
        sql += " AND module_id = ?"
        args.append(module_id)
    with store.connect() as db:
        return [dict(r) for r in db.execute(sql + " ORDER BY submitted_at", args)]


def record_attempt(learner, course_id, kind, correct, total, module_id=None, ref=None, submitted_at=None):
    """
    A graded module or final assessment (written by the assessment engine
    on the server, never from a client's claim). Idempotent by ref.
    """

    if kind not in ("module", "final"):
        raise ValueError("kind must be module or final")
    course = courses.get_course(course_id)
    if course is None:
        raise ProgressError("There is no such course.", 404, "unknown_course")
    if kind == "module" and module_id not in {m["id"] for m in course["modules_detail"]}:
        raise ValueError("unknown module")
    rules = course["rules"]["module_assessment" if kind == "module" else "final_assessment"]
    percent = round(100 * correct / total, 1) if total else 0.0
    with store.connect() as db:
        db.execute("INSERT OR IGNORE INTO course_assessment_attempts (attempt_id, learner_id, course_id, kind, "
                   "module_id, correct, total, percent, passed, submitted_at, ref) "
                   "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                   (uuid.uuid4().hex, learner, course_id, kind, module_id if kind == "module" else None,
                    int(correct), int(total), percent, int(percent >= rules["pass_percent"]),
                    submitted_at or now(), ref))
    _update_completion(learner, course_id)
    return percent >= rules["pass_percent"]


# ------------------------------------------------------------
# THE LEARNER'S VIEW OF A COURSE
# ------------------------------------------------------------

def lesson_content(course_id):
    """{(module_id, lesson_id): "prepared" | "curated"}: the lessons that can be opened without the model."""
    found = {key: "curated" for key in curated.course_lessons(course_id)}
    for key, row in course_prep.lesson_states(course_id).items():
        if row.get("state") == course_prep.READY:
            found[key] = "prepared"
    return found


def event_rules(course_id):
    """True when event mode applies: not fully prepared, but some lessons have content."""
    return (config.EVENT_MODE and config.REQUIRE_PREPARED_COURSES and not course_prep.published(course_id)
            and bool(lesson_content(course_id)))


def course_view(learner, course_id, at=None):
    """
    The whole state of one course for one learner (see the header), or
    None for an unknown course. Unenrolled learners get the same shape
    with enrolled False and nothing open.
    """

    course = courses.get_course(course_id)
    if course is None:
        return None
    at = at or datetime.now(timezone.utc)
    enrolled = enrollment(learner, course_id)
    rows = _lesson_rows(learner, course_id) if enrolled else {}
    module_attempts = attempts(learner, course_id, "module") if enrolled else []
    final_attempts = attempts(learner, course_id, "final") if enrolled else []
    rules = course["rules"]
    event = event_rules(course_id)
    content = lesson_content(course_id) if event else {}

    passed_modules = {}
    best_module = {}
    for a in module_attempts:
        best_module[a["module_id"]] = max(best_module.get(a["module_id"], 0), a["percent"])
        if a["passed"] and a["module_id"] not in passed_modules:
            passed_modules[a["module_id"]] = a["submitted_at"]

    modules, completed_modules = [], {}
    for module in course["modules_detail"]:
        open_ = bool(enrolled) and (event or all(r["id"] in completed_modules for r in module["requires"]))
        lessons, previous_done = [], True
        for lesson in module["lessons"]:
            row = rows.get((module["id"], lesson["id"]))
            if row and row["status"] == "completed":
                status = "completed"
            elif event and (module["id"], lesson["id"]) not in content:
                status = "coming_soon"        # no prepared or curated content yet
            elif not open_ or (not previous_done and not event):
                status = "locked"
            elif row:
                status = "in_progress"
            else:
                status = "available"
            lessons.append({**lesson, "status": status, "interaction_id": (row or {}).get("interaction_id"),
                            "content_source": content.get((module["id"], lesson["id"])) if event else None,
                            "started_at": (row or {}).get("started_at"),
                            "completed_at": (row or {}).get("completed_at")})
            previous_done = status == "completed"
        done = sum(1 for l in lessons if l["status"] == "completed")
        lessons_done = done == len(lessons)
        passed_at = passed_modules.get(module["id"])
        if not open_:
            assessment = "locked"
        elif passed_at:
            assessment = "passed"
        elif lessons_done:
            assessment = "available"
        else:
            assessment = "locked"
        complete = lessons_done and bool(passed_at)
        if complete:
            last_lesson = max(l["completed_at"] for l in lessons)
            completed_modules[module["id"]] = max(last_lesson, passed_at)
        if complete:
            state = "completed"
        elif not open_:
            state = "locked"
        elif done or any(l["status"] == "in_progress" for l in lessons):
            state = "in_progress"
        else:
            state = "available"
        modules.append({
            "id": module["id"], "title": module["title"], "summary": module["summary"],
            "requires": module["requires"], "minutes": module["minutes"], "status": state,
            "lessons": lessons, "lessons_completed": done, "lessons_total": len(lessons),
            "assessment": {"status": assessment, "best_percent": best_module.get(module["id"]),
                           "attempts": sum(1 for a in module_attempts if a["module_id"] == module["id"]),
                           **rules["module_assessment"]},
            "completed_at": completed_modules.get(module["id"]),
        })

    # the final assessment: unlocked by every module, limited by attempts and the wait
    fa = rules["final_assessment"]
    all_modules = bool(modules) and len(completed_modules) == len(modules)
    final_passed = next((a for a in final_attempts if a["passed"]), None)
    used = len(final_attempts)
    next_allowed = None
    if final_attempts and not final_passed:
        next_allowed = _parse(final_attempts[-1]["submitted_at"]) + timedelta(hours=fa.get("retry_after_hours", 0))
    if final_passed:
        final_status = "passed"
    elif not all_modules:
        final_status = "locked"
    elif used >= fa["max_attempts"]:
        final_status = "no_attempts_left"
    elif next_allowed and next_allowed > at:
        final_status = "waiting"
    else:
        final_status = "available"
    final = {**fa, "status": final_status, "attempts_used": used,
             "attempts_left": max(0, fa["max_attempts"] - used),
             "best_percent": max((a["percent"] for a in final_attempts), default=None),
             "next_attempt_at": next_allowed.isoformat(timespec="seconds") if final_status == "waiting" else None,
             "passed_at": final_passed["submitted_at"] if final_passed else None}

    # progress: every requirement counts once
    lessons_total = sum(m["lessons_total"] for m in modules)
    lessons_done = sum(m["lessons_completed"] for m in modules)
    modules_passed = sum(1 for m in modules if m["assessment"]["status"] == "passed")
    requirements = lessons_total + len(modules) + 1
    met = lessons_done + modules_passed + (1 if final_passed else 0)

    milestones = []
    for s in course["milestones"]:
        if s["kind"] == "modules":
            ids = [m["id"] for m in s["modules"]]
            achieved = all(i in completed_modules for i in ids)
            at_ = max(completed_modules[i] for i in ids) if achieved else None
            done_n = sum(1 for i in ids if i in completed_modules)
            need = f"{done_n} of {len(ids)} modules completed"
        elif s["kind"] == "all_modules":
            achieved, at_ = all_modules, (max(completed_modules.values()) if all_modules else None)
            need = f"{len(completed_modules)} of {len(modules)} modules completed"
        else:
            achieved, at_ = bool(final_passed), final["passed_at"]
            need = "final assessment passed" if final_passed else "final assessment not passed yet"
        milestones.append({**s, "achieved": achieved, "achieved_at": at_, "progress": need})

    remaining_minutes = sum(l["minutes"] + courses.QUIZ_MINUTES for m in modules for l in m["lessons"]
                            if l["status"] != "completed")
    remaining_minutes += courses.MODULE_ASSESSMENT_MINUTES * (len(modules) - modules_passed)
    remaining_minutes += 0 if final_passed else courses.FINAL_ASSESSMENT_MINUTES

    view = {
        "course_id": course_id, "title": course["title"], "enrolled": bool(enrolled),
        "enrolled_at": (enrolled or {}).get("enrolled_at"),
        "completed": bool(final_passed), "completed_at": final["passed_at"],
        "progress": {"percent": round(100 * met / requirements) if requirements else 0,
                     "requirements_met": met, "requirements_total": requirements,
                     "lessons_completed": lessons_done, "lessons_total": lessons_total,
                     "modules_completed": len(completed_modules), "modules_total": len(modules),
                     "remaining_minutes": remaining_minutes if enrolled else None},
        "modules": modules, "final_assessment": final, "milestones": milestones,
        "event": {"active": event, "lessons_available": len(content),
                  "lessons_total": lessons_total} if event else {"active": False},
    }
    view["next"] = next_activity(view)
    view["current"] = _current(view)
    return view


def _current(view):
    """(module_id, lesson_id) of the lesson being worked on, or None."""

    for status in ("in_progress", "available"):
        for module in view["modules"]:
            for lesson in module["lessons"]:
                if lesson["status"] == status:
                    return {"module_id": module["id"], "lesson_id": lesson["id"], "title": lesson["title"],
                            "module_title": module["title"]}
    return None


def next_activity(view):
    """The one thing to do next, and why."""

    if not view["enrolled"]:
        return {"kind": "enroll", "reason": "Enroll to start the first module and track your progress."}
    if view["completed"]:
        return {"kind": "completed", "reason": f"You have completed {view['title']}."}
    for module in view["modules"]:
        for lesson in module["lessons"]:
            if lesson["status"] == "in_progress":
                return {"kind": "lesson", "module_id": module["id"], "lesson_id": lesson["id"],
                        "title": lesson["title"], "action": "continue",
                        "reason": f"You started “{lesson['title']}”; finish it to unlock the next lesson."}
    for module in view["modules"]:
        if module["assessment"]["status"] == "available":
            return {"kind": "module_assessment", "module_id": module["id"], "title": module["title"],
                    "reason": f"Every lesson of “{module['title']}” is done: pass its assessment to complete "
                              "the module and unlock what builds on it."}
    for module in view["modules"]:
        for lesson in module["lessons"]:
            if lesson["status"] == "available":
                return {"kind": "lesson", "module_id": module["id"], "lesson_id": lesson["id"],
                        "title": lesson["title"], "action": "start",
                        "reason": f"The next lesson of “{module['title']}”."}
    final = view["final_assessment"]
    if final["status"] == "available":
        return {"kind": "final_assessment", "reason": "Every module is complete: the final assessment is unlocked."}
    if final["status"] == "waiting":
        return {"kind": "wait", "reason": f"Your next final-assessment attempt opens at {final['next_attempt_at']}."}
    if final["status"] == "no_attempts_left":
        return {"kind": "no_attempts_left",
                "reason": "All final-assessment attempts are used; review the modules where you scored lowest."}
    return {"kind": "none", "reason": "Nothing is open right now."}


def _lesson_in(view, module_id, lesson_id):
    module = next((m for m in view["modules"] if m["id"] == module_id), None)
    lesson = next((l for l in (module or {}).get("lessons", []) if l["id"] == lesson_id), None)
    if lesson is None:
        raise ProgressError("There is no such lesson in this course.", 404, "unknown_lesson")
    return module, lesson


# ------------------------------------------------------------
# LESSON EVENTS
# ------------------------------------------------------------

def _studied(interaction_id):
    """The saved AI lesson behind a lesson, or None: an answer with content in the history."""

    if not interaction_id:
        return None
    key = curated.parse_id(interaction_id)
    if key:
        return curated.interaction(*key)
    item = history.get(interaction_id)
    if not item:
        return None
    # a ready answer with real content: a "no explanation available" fallback
    # (knowledge_available False) is not a lesson
    candidates = [item.get("content")] + [(v or {}).get("content") for v in (item.get("variants") or {}).values()
                                         if (v or {}).get("status") == "ready"]
    for content in candidates:
        if isinstance(content, dict):
            if content.get("knowledge_available") is False:
                continue
            content = content.get("content")
        if content and str(content).strip():
            return item
    return None


def _same_question(asked, question):
    """True when an answer was asked the lesson's question (spacing and case aside)."""
    return " ".join(str(asked or "").split()).casefold() == " ".join(str(question or "").split()).casefold()


def start_lesson(learner, course_id, module_id, lesson_id, interaction_id):
    """
    Links a generated AI lesson to a lesson the learner may open. Raises
    ProgressError when not enrolled, locked, or without a real lesson.
    """

    view = course_view(learner, course_id)
    if view is None:
        raise ProgressError("There is no such course.", 404, "unknown_course")
    if not view["enrolled"]:
        raise ProgressError("Enroll in the course first.", 409, "not_enrolled")
    _, lesson = _lesson_in(view, module_id, lesson_id)
    if lesson["status"] == "locked":
        raise ProgressError("This lesson is locked: complete the lessons and modules before it first.", 409)
    item = _studied(interaction_id)
    if item is None:
        raise ProgressError("The lesson has not been generated yet.", 422, "no_lesson_content")
    question = _question(course_id, module_id, lesson_id)
    if not _same_question(item.get("topic"), question):
        raise ProgressError("This answer is not the lesson: open the lesson to generate it.", 422, "other_question")
    remember_lesson(question, item)
    with store.connect() as db:
        if lesson["status"] == "completed":
            db.execute("UPDATE lesson_progress SET interaction_id = ? WHERE learner_id = ? AND course_id = ? "
                       "AND module_id = ? AND lesson_id = ?", (interaction_id, learner, course_id, module_id, lesson_id))
        else:
            db.execute("INSERT INTO lesson_progress (learner_id, course_id, module_id, lesson_id, status, "
                       "interaction_id, started_at) VALUES (?, ?, ?, ?, 'started', ?, ?) "
                       "ON CONFLICT (learner_id, course_id, module_id, lesson_id) "
                       "DO UPDATE SET interaction_id = excluded.interaction_id",
                       (learner, course_id, module_id, lesson_id, interaction_id, now()))
    return course_view(learner, course_id)


# ------------------------------------------------------------
# OPENING A LESSON, AND THE VERIFIED-LESSON CACHE
# ------------------------------------------------------------
# A lesson is the AI tutor's answer to the lesson's question at the
# learner's level, style and interests. Generating one takes minutes on a
# small local model, so a lesson that was fully generated by the model
# and verified is kept (courses.db, lesson_cache) and the next learner with
# the same preferences gets a copy of it in their own history at once.
# Never cached: offline fallbacks, unverified answers, answers in which the
# verifier found contradicted claims (misleading or fabricated), and
# answers adapted to one learner's quiz results (they could reveal that
# learner's mistakes). The cache is keyed by the exact question, so a course edit
# that changes a lesson's question or objectives makes its entry unused.

def _question(course_id, module_id, lesson_id):
    course = courses.get_course(course_id) or {"modules_detail": []}
    for module in course["modules_detail"]:
        if module["id"] == module_id:
            for lesson in module["lessons"]:
                if lesson["id"] == lesson_id:
                    return lesson["question"]
    return None


def pref_key(preferences):
    preferences = preferences or {}
    return json.dumps({"level": preferences.get("level") or "beginner",
                       "style": preferences.get("style") or "",
                       "interests": sorted(preferences.get("interests") or [])}, sort_keys=True)


def cacheable(item, question):
    """True for a lesson that every learner with its preferences may reuse (see above)."""

    if not item or not question or str(item.get("topic") or "").strip() != question.strip():
        return False
    if (item.get("preferences") or {}).get("learner") or not item.get("variants_complete"):
        return False
    ready = [v for v in (item.get("variants") or {}).values() if (v or {}).get("status") == "ready"]
    if not ready:
        return False
    for variant in ready:
        if ((variant.get("generator") or {}).get("backend") in (None, "rules", "evidence")
                or not (variant.get("verification") or {}).get("available")):
            return False
        if (variant.get("content") or {}).get("knowledge_available") is False:
            return False
        # a lesson the verifier found contradicted claims in is not handed on:
        # another generation may well come out clean
        verdict = ((variant.get("reliability") or {}).get("validation") or {}).get("verdict")
        if verdict in ("misleading", "fabricated"):
            return False
    return True


def remember_lesson(question, item):
    if not cacheable(item, question):
        return False
    shared = {k: v for k, v in item.items() if k not in ("interaction_id", "created_at", "history_error")}
    with courses.connect() as db:
        db.execute("INSERT OR REPLACE INTO lesson_cache (question, pref_key, result, created_at) VALUES (?, ?, ?, ?)",
                   (question, pref_key(item.get("preferences")), json.dumps(shared, ensure_ascii=False), now()))
    return True


def cached_lesson(question, preferences):
    with courses.connect() as db:
        row = db.execute("SELECT result FROM lesson_cache WHERE question = ? AND pref_key = ?",
                         (question, pref_key(preferences))).fetchone()
    return json.loads(row["result"]) if row else None


def open_lesson(learner, course_id, module_id, lesson_id, preferences, save, personalize=False):
    """
    The lesson to show: the learner's own linked lesson, else a copy of a
    verified cached one (saved to their history with save(body) and
    linked), else {"status": "generate"} with the question to ask.
    """

    view = course_view(learner, course_id)
    if view is None:
        raise ProgressError("There is no such course.", 404, "unknown_course")
    if not view["enrolled"]:
        raise ProgressError("Enroll in the course first.", 409, "not_enrolled")
    module, lesson = _lesson_in(view, module_id, lesson_id)
    if lesson["status"] == "locked":
        raise ProgressError("This lesson is locked: complete the lessons and modules before it first.", 409)
    if lesson["status"] == "coming_soon":
        raise ProgressError("This lesson has not been prepared yet: it is coming soon.", 409, "coming_soon")
    question = _question(course_id, module_id, lesson_id)
    own = _studied(lesson.get("interaction_id"))
    if personalize:
        # asked for: a version adapted to the learner's interests and style,
        # from the cache when another learner with the same preferences got one,
        # else written now (the page generates it, as for any question)
        _require_published(course_id)
        cached = cached_lesson(question, preferences)
        if cached is not None:
            saved = save(copy.deepcopy(cached))
            if saved.get("interaction_id"):
                start_lesson(learner, course_id, module_id, lesson_id, saved["interaction_id"])
                interaction = history.get(saved["interaction_id"])
                return {"status": "ready", "source": "cache", "interaction": interaction, "question": question,
                        "slides": deck_for(learner, course_id, module_id, lesson_id, interaction)}
        return {"status": "generate", "question": question}
    if own is not None:
        return {"status": "ready", "source": "yours", "interaction": own, "question": question,
                "slides": deck_for(learner, course_id, module_id, lesson_id, own)}
    if config.REQUIRE_PREPARED_COURSES:
        if (event_rules(course_id) and course_prep.prepared_lesson(course_id, module_id, lesson_id) is None
                and curated.lesson(course_id, module_id, lesson_id)):
            return _open_curated(learner, course_id, module_id, lesson_id, question)
        return _open_prepared(learner, course_id, module_id, lesson_id, question, preferences, save)
    cached = cached_lesson(question, preferences)
    if cached is not None:
        body = copy.deepcopy(cached)
        body["preferences"] = {**(body.get("preferences") or {}), **{k: v for k, v in (preferences or {}).items()
                                                                     if k in ("level", "style", "interests")}}
        saved = save(body)
        if saved.get("interaction_id"):
            start_lesson(learner, course_id, module_id, lesson_id, saved["interaction_id"])
            return {"status": "ready", "source": "cache", "interaction": history.get(saved["interaction_id"]),
                    "question": question}
    return {"status": "generate", "question": question}


def _require_published(course_id):
    if event_rules(course_id):
        return                  # event mode: the lessons with content can be studied
    if config.REQUIRE_PREPARED_COURSES and not course_prep.published(course_id):
        state = course_prep.course_state(course_id)
        raise ProgressError(f"This course is still being prepared ({state['lessons_ready']} of "
                            f"{state['lessons_total']} lessons ready). It opens when every lesson has been "
                            "written and verified.", 409, "preparing")


def _open_prepared(learner, course_id, module_id, lesson_id, question, preferences, save):
    """
    A copy of the prepared lesson, saved to the learner's history and linked
    (no model call), at the learner's level; its prepared quiz is handed to
    the learner's quiz record when it was made for that level.
    """

    _require_published(course_id)
    prepared = course_prep.prepared_lesson(course_id, module_id, lesson_id)
    if prepared is None:
        raise ProgressError("This lesson is being prepared again after a change; it opens when it has been "
                            "written and verified.", 409, "preparing")
    body = copy.deepcopy(prepared["result"])
    level = (preferences or {}).get("level")
    if level not in ("beginner", "intermediate", "advanced"):
        level = body["preferences"]["level"]
    # the learner's level picks the prepared version; style and interests
    # stay those it was written with ("Personalize" writes another on request)
    body["preferences"] = {**body["preferences"], "level": level}
    body["selected_level"] = level
    body["prepared_lesson"] = {"course_id": course_id, "module_id": module_id, "lesson_id": lesson_id,
                               "version": prepared["version"], "ready_at": prepared["ready_at"],
                               "checks": prepared["checks"]}
    saved = save(body)
    if not saved.get("interaction_id"):
        raise ProgressError("The lesson could not be saved to your history; try again.", 500, "history")
    start_lesson(learner, course_id, module_id, lesson_id, saved["interaction_id"])
    interaction = history.get(saved["interaction_id"])
    if prepared["quiz"] and prepared["quiz_level"] == level:
        quiz_prep.seed(interaction, level, prepared["quiz"])
    else:
        quiz_prep.status(interaction, level)       # prepared for this learner in the background
    return {"status": "ready", "source": "prepared", "interaction": interaction, "question": question,
            "slides": deck_for(learner, course_id, module_id, lesson_id, interaction)}


def _open_curated(learner, course_id, module_id, lesson_id, question):
    """
    A curated lesson (curated.py): built from the local file, linked to the
    learner's progress by its own id (not saved to the history); no model
    call, no quiz prepared for it.
    """

    interaction = curated.interaction(course_id, module_id, lesson_id)
    with store.connect() as db:
        db.execute("INSERT INTO lesson_progress (learner_id, course_id, module_id, lesson_id, status, "
                   "interaction_id, started_at) VALUES (?, ?, ?, ?, 'started', ?, ?) "
                   "ON CONFLICT (learner_id, course_id, module_id, lesson_id) "
                   "DO UPDATE SET interaction_id = excluded.interaction_id",
                   (learner, course_id, module_id, lesson_id, interaction["interaction_id"], now()))
    return {"status": "ready", "source": "curated", "interaction": interaction, "question": question,
            "slides": deck_for(learner, course_id, module_id, lesson_id, interaction)}


# ------------------------------------------------------------
# LEARNING ACTIVITIES
# ------------------------------------------------------------

def _activity(course_id, module_id, lesson_id):
    prepared = course_prep.prepared_lesson(course_id, module_id, lesson_id)
    return curated.activity(course_id, module_id, lesson_id, (prepared or {}).get("quiz"))


def activity_for(learner, course_id, module_id, lesson_id):
    """The lesson's learning activity without its answer, with the learner's progress, or None."""
    found = _activity(course_id, module_id, lesson_id)
    if found is None:
        return None
    with store.connect() as db:
        row = db.execute("SELECT attempts, completed_at FROM activity_progress WHERE learner_id = ? AND course_id = ? "
                         "AND module_id = ? AND lesson_id = ?", (learner, course_id, module_id, lesson_id)).fetchone()
    done = bool(row and row["completed_at"])
    shown = curated.public(found)
    if done:
        shown = {**shown, "answer_index": found["answer_index"], "explanation": found.get("explanation", "")}
    # required: completing the lesson waits for it (event rules only)
    return {**shown, "attempts": row["attempts"] if row else 0, "completed": done,
            "completed_at": row["completed_at"] if row else None, "required": event_rules(course_id)}


def answer_activity(learner, course_id, module_id, lesson_id, choice):
    """Grades an answer to the lesson's activity on the server; correct once = done."""
    view = course_view(learner, course_id)
    if view is None:
        raise ProgressError("There is no such course.", 404, "unknown_course")
    if not view["enrolled"]:
        raise ProgressError("Enroll in the course first.", 409, "not_enrolled")
    _, lesson = _lesson_in(view, module_id, lesson_id)
    if lesson["status"] not in ("in_progress", "completed"):
        raise ProgressError("Open the lesson before its activity.", 409, "not_studied")
    found = _activity(course_id, module_id, lesson_id)
    if found is None:
        raise ProgressError("This lesson has no learning activity.", 404, "no_activity")
    if isinstance(choice, bool) or not isinstance(choice, int) or not 0 <= choice < len(found["options"]):
        raise ProgressError(f"Choose one of the {len(found['options'])} options.", 400, "bad_choice")
    correct = choice == found["answer_index"]
    with store.connect() as db:
        db.execute("INSERT INTO activity_progress (learner_id, course_id, module_id, lesson_id, attempts, "
                   "completed_at, updated_at) VALUES (?, ?, ?, ?, 1, ?, ?) "
                   "ON CONFLICT (learner_id, course_id, module_id, lesson_id) DO UPDATE SET "
                   "attempts = activity_progress.attempts + 1, "
                   "completed_at = COALESCE(activity_progress.completed_at, excluded.completed_at), "
                   "updated_at = excluded.updated_at",
                   (learner, course_id, module_id, lesson_id, now() if correct else None, now()))
    return {"correct": correct, "activity": activity_for(learner, course_id, module_id, lesson_id)}


# ------------------------------------------------------------
# SLIDES
# ------------------------------------------------------------

def deck_for(learner, course_id, module_id, lesson_id, interaction):
    """
    The prepared slide deck of a lesson (made from its prepared, verified
    text), with the learner's progress through it; None when the lesson has
    none or the learner has not opened it. It belongs to the lesson, so a
    copy personalized on request keeps it and its requirement.
    """

    if not interaction:
        return None
    prepared = course_prep.prepared_lesson(course_id, module_id, lesson_id)
    if not prepared or not prepared["slides"]:
        if not curated.parse_id(interaction.get("interaction_id")):
            return None
        course = courses.get_course(course_id) or {}
        deck = curated.deck(course_id, module_id, lesson_id, course.get("title", ""))
        if deck is None:
            return None
        return {**deck, "level": "beginner",
                "progress": slide_progress(learner, course_id, module_id, lesson_id, deck)}
    deck = prepared["slides"]
    level = prepared["result"]["preferences"]["level"]
    return {**deck, "level": level, "progress": slide_progress(learner, course_id, module_id, lesson_id, deck)}


def slide_progress(learner, course_id, module_id, lesson_id, deck):
    with store.connect() as db:
        row = db.execute("SELECT * FROM slide_progress WHERE learner_id = ? AND course_id = ? AND module_id = ? "
                         "AND lesson_id = ? AND deck_version = ?",
                         (learner, course_id, module_id, lesson_id, deck["version"])).fetchone()
    seen = sorted(json.loads(row["seen"])) if row else []
    return {"seen": seen, "total": deck["count"], "completed": len(seen) >= deck["count"],
            "completed_at": row["completed_at"] if row else None}


def see_slide(learner, course_id, module_id, lesson_id, number):
    """Records that the learner viewed slide `number` (1-based) of the lesson's deck; the progress."""

    view = course_view(learner, course_id)
    if view is None:
        raise ProgressError("There is no such course.", 404, "unknown_course")
    _, lesson = _lesson_in(view, module_id, lesson_id)
    deck = deck_for(learner, course_id, module_id, lesson_id, _studied(lesson.get("interaction_id")))
    if deck is None:
        raise ProgressError("This lesson has no slides for your copy of it.", 404, "no_slides")
    if not isinstance(number, int) or not 1 <= number <= deck["count"]:
        raise ProgressError(f"Slide numbers run from 1 to {deck['count']}.", 400, "bad_slide")
    with store.connect() as db:
        # read and write in one connection (store.connect holds the store's lock
        # for it): two slides recorded at once cannot overwrite each other
        row = db.execute("SELECT seen FROM slide_progress WHERE learner_id = ? AND course_id = ? AND module_id = ? "
                         "AND lesson_id = ? AND deck_version = ?",
                         (learner, course_id, module_id, lesson_id, deck["version"])).fetchone()
        seen = set(json.loads(row["seen"]) if row else []) | {number}
        completed = now() if len(seen) >= deck["count"] else None
        db.execute("INSERT INTO slide_progress (learner_id, course_id, module_id, lesson_id, deck_version, total, "
                   "seen, completed_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
                   "ON CONFLICT (learner_id, course_id, module_id, lesson_id, deck_version) DO UPDATE SET "
                   "seen = excluded.seen, completed_at = COALESCE(slide_progress.completed_at, excluded.completed_at), "
                   "updated_at = excluded.updated_at",
                   (learner, course_id, module_id, lesson_id, deck["version"], deck["count"],
                    json.dumps(sorted(seen)), completed, now()))
    return slide_progress(learner, course_id, module_id, lesson_id, deck)


def complete_lesson(learner, course_id, module_id, lesson_id):
    """
    Marks a started lesson completed (once; a repeat changes nothing).
    Raises ProgressError unless its AI lesson was generated and linked.
    """

    view = course_view(learner, course_id)
    if view is None:
        raise ProgressError("There is no such course.", 404, "unknown_course")
    if not view["enrolled"]:
        raise ProgressError("Enroll in the course first.", 409, "not_enrolled")
    _, lesson = _lesson_in(view, module_id, lesson_id)
    if lesson["status"] == "completed":
        return view, False
    if lesson["status"] == "locked":
        raise ProgressError("This lesson is locked.", 409)
    if lesson["status"] != "in_progress" or _studied(lesson["interaction_id"]) is None:
        raise ProgressError("Open and study the lesson before marking it complete.", 409, "not_studied")
    deck = deck_for(learner, course_id, module_id, lesson_id, _studied(lesson["interaction_id"]))
    if deck and not deck["progress"]["completed"]:
        raise ProgressError(f"Go through all {deck['count']} slides of this lesson before marking it complete "
                            f"({len(deck['progress']['seen'])} seen so far).", 409, "slides_not_seen")
    activity = activity_for(learner, course_id, module_id, lesson_id) if event_rules(course_id) else None
    if activity and not activity["completed"]:
        raise ProgressError("Complete this lesson's learning activity before marking it complete.", 409,
                            "activity_not_done")
    with store.connect() as db:
        db.execute("UPDATE lesson_progress SET status = 'completed', completed_at = ? WHERE learner_id = ? "
                   "AND course_id = ? AND module_id = ? AND lesson_id = ? AND status != 'completed'",
                   (now(), learner, course_id, module_id, lesson_id))
    _update_completion(learner, course_id)
    return course_view(learner, course_id), True


def _update_completion(learner, course_id):
    view = course_view(learner, course_id)
    if view and view["enrolled"]:
        with store.connect() as db:
            db.execute("UPDATE enrollments SET completed_at = ? WHERE learner_id = ? AND course_id = ?",
                       (view["completed_at"], learner, course_id))


# ------------------------------------------------------------
# ALL OF A LEARNER'S COURSES
# ------------------------------------------------------------

def my_courses(learner):
    """Enrolled courses with their progress and next step, most recently active first."""

    with store.connect() as db:
        rows = db.execute("SELECT e.course_id, e.enrolled_at, MAX(COALESCE(p.completed_at, p.started_at)) AS active "
                          "FROM enrollments e LEFT JOIN lesson_progress p "
                          "ON p.learner_id = e.learner_id AND p.course_id = e.course_id "
                          "WHERE e.learner_id = ? GROUP BY e.course_id", (learner,)).fetchall()
    found = []
    for row in rows:
        view = course_view(learner, row["course_id"])
        if view is None:
            continue            # the course left the catalogue; its records stay
        found.append({"course_id": view["course_id"], "title": view["title"], "progress": view["progress"],
                      "completed": view["completed"], "current": view["current"], "next": view["next"],
                      "enrolled_at": row["enrolled_at"], "last_active": row["active"] or row["enrolled_at"],
                      "studied": row["active"] is not None,
                      "milestones": [{"title": s["title"], "achieved": s["achieved"]} for s in view["milestones"]]})
    # times are to the second: at a tie, a course with lessons studied comes first
    found.sort(key=lambda c: (c["last_active"], c.pop("studied")), reverse=True)
    return found
