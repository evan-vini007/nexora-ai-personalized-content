# ============================================================
# NEXORA - PUBLIC API v1 (PS2 + PS4)
# ============================================================
#
#   GET  /api/v1/health                        components and their state
#   POST /api/v1/verify                        PS2: verify a response (trust.verify_text)
#   POST /api/v1/recommend                     PS4: ranked next resources (recommender)
#   GET  /api/v1/students/<id>/mastery         PS4: topic mastery and gaps
#   GET  /api/v1/students/<id>/adaptive-plan?goal=   PS4: diagnostic, gaps, sequence (adaptive.py)
#   PUT  /api/v1/students/<id>                 PS4: create / update a learner profile
#   POST /api/v1/students/<id>/assessments     PS4: record a score (mastery is recomputed)
#   POST /api/v1/students/<id>/engagement      PS4: record content accessed
#   GET  /api/v1/content                       PS4: the content catalog
#   GET  /api/v1/courses?q=&category=&level=   the course catalogue (search and filters)
#   GET  /api/v1/courses/<course_id>           one course: modules, lessons, milestones, rules
#   POST /api/v1/courses/<course_id>/enroll    enroll the current learner (idempotent)
#   GET  /api/v1/courses/<course_id>/progress  the learner's progress: lesson states, modules,
#                                              milestones, final assessment, next activity
#   POST /api/v1/courses/<id>/lessons/<module>/<lesson>/start     {interaction_id}: the AI lesson
#   POST /api/v1/courses/<id>/lessons/<module>/<lesson>/complete  after studying it
#   POST /api/v1/courses/<id>/assessments      {kind: module|final, module_id}: prepare (in the
#                                              background) or reopen an unfinished one
#   GET  /api/v1/courses/<id>/assessments/<aid>          its status, questions (no key) or result
#   POST /api/v1/courses/<id>/assessments/<aid>/submit   {answers}: graded on the server
#   GET  /api/v1/graph?course=<id>             the knowledge graph (one course, with your state)
#   GET  /api/v1/me/recommendations?limit=&log=1   what to learn next, each with its reason
#   GET  /api/v1/me/streak?tz=                 the streak chip: current, longest, today
#   GET  /api/v1/me/achievements?tz=           streaks, calendar, daily goal, badges, recent activity
#   GET  /api/v1/me/courses                    the learner's enrolled courses
#   GET  /api/v1/courses/<id>/certificate      whether the certificate can be issued, or it
#   POST /api/v1/courses/<id>/certificate      issue it (completed course, registered learner)
#   GET  /api/v1/me/certificates               the learner's certificates
#   GET  /api/v1/me/certificates/<cid>/pdf     download one (its owner only)
#   GET  /api/v1/certificates/<cid>            public verification: name, course, date
#
# Specified in docs/openapi.yaml. All processing is local.
#
# The official PS2/PS4 contracts are held here, at the edge, whatever the
# modules underneath return: the verdict of /verify is one of the four
# official values (the five-way value, with "unverifiable", is kept in
# `classification`), its scores are numbers, and a recommendation without
# a reason or with a score outside 0-1 is an error (500), never sent.

import json
import logging
import math
import time
from datetime import datetime, timezone

from flask import Blueprint, jsonify, request

import achievements
import certificates
import config
import content_check
import course_assessments
import course_prep
import courses
import curated
import identity
import evidence
import progress
import knowledge_graph
import learner_store as store
import learning
import mastery
import quiz as quiz_engine
import recommender
import trust
from llm import get_backend
from nli import get_nli

api = Blueprint("api_v1", __name__, url_prefix="/api/v1")
log = logging.getLogger("nexora.api_v1")

MAX_RESPONSE_CHARS = 20000
MAX_CONTEXT_ITEMS = 50
MAX_STUDENT_ID_CHARS = 200
MAX_TOPIC_CHARS = 200
TOP_K_DEFAULT, TOP_K_MAX = 5, 50

# PS2: the only values `verdict` may take (the official enum)
OFFICIAL_VERDICTS = ("trustworthy", "partially_reliable", "misleading", "fabricated")


def error(message, status=400):
    return jsonify({"error": message}), status


class Forbidden(Exception):
    pass


def guard_student(student_id):
    """
    A learner of this app (account, guest or the pre-account data on this
    computer) is readable and writable only by that learner; the synthetic
    and imported demo learners of PS4 stay open to the API.
    """

    if identity.is_account_learner(student_id) and student_id != identity.current():
        raise Forbidden()
    return student_id


def body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ValueError("The request body must be a JSON object.")
    return data


@api.errorhandler(ValueError)
def bad_request(exc):
    return error(str(exc), 400)


@api.errorhandler(Forbidden)
def forbidden(exc):
    return error("That learner's data belongs to someone else.", 403)


class ContractError(Exception):
    """A module returned something the official contract does not allow."""


@api.errorhandler(ContractError)
def contract_broken(exc):
    # never sent half-right: the problem is logged and named in the reply
    log.error("API contract violation: %s", exc)
    return jsonify({"error": "The server produced a response that breaks the API contract.",
                    "reason": "contract_violation", "detail": str(exc)}), 500


# ------------------------------------------------------------
# THE OFFICIAL CONTRACTS (PS2 /verify, PS4 /recommend)
# ------------------------------------------------------------

def _iso_utc(value):
    """generated_at as ISO-8601 with a time zone: kept when it is one, else now (UTC)."""
    try:
        parsed = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return store.now()
    if parsed.tzinfo is None:             # a naive time from the store is UTC
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.isoformat(timespec="seconds")


def _probability(value):
    """A float 0-1, or None when it is missing or not a number."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or math.isnan(value):
        return None
    return float(min(1.0, max(0.0, value)))


def official_verify(result):
    """
    The PS2 contract on top of trust's report, extra fields kept:
      verdict          one of OFFICIAL_VERDICTS; any other value (the old
                       "unverifiable") becomes partially_reliable, with the
                       original kept in classification
      classification   the five-way value (trust's, else the verdict)
      reliability_score, hallucination_probability   floats 0-1. When the
                       report has none (nothing could be checked), an
                       explicit stand-in: no claims at all -> 1.0 / 0.0
                       (nothing was asserted that could be false); claims
                       that could not be checked -> 0.5 / 0.5 (no
                       information either way); scores_available says so
      flagged_spans    a list, each span with text and reason strings
    """

    report = dict(result)
    verdict = report.get("verdict")
    if not report.get("classification"):
        report["classification"] = verdict
    if verdict not in OFFICIAL_VERDICTS:
        report["verdict"] = "partially_reliable"

    reliability = _probability(report.get("reliability_score"))
    hallucination = _probability(report.get("hallucination_probability"))
    report["scores_available"] = reliability is not None and hallucination is not None
    if not report["scores_available"]:
        nothing_claimed = not report.get("claims_total")
        if reliability is None:
            reliability = 1.0 if nothing_claimed else 0.5
        if hallucination is None:
            hallucination = 0.0 if nothing_claimed else 0.5
        report["score_note"] = (
            "No factual claim was found, so nothing could be false: the scores are 1.0 / 0.0 by definition."
            if nothing_claimed else
            "The claims could not be checked against evidence: 0.5 stands for no information either way, "
            "not a measured probability.")
    report["reliability_score"], report["hallucination_probability"] = reliability, hallucination

    spans = report.get("flagged_spans")
    report["flagged_spans"] = [{**span, "text": str(span.get("text") or ""), "reason": str(span.get("reason") or "")}
                               for span in (spans if isinstance(spans, list) else []) if isinstance(span, dict)]
    return report


def official_recommendations(result, student_id):
    """
    The PS4 contract checked on recommender's result: every item has a
    content_id, a title, a float score 0-1 and a non-empty reason. A broken
    item is not dropped or patched: the whole reply is a ContractError.
    """

    result = dict(result)
    result["student_id"] = student_id
    result["generated_at"] = _iso_utc(result.get("generated_at"))
    items = result.get("recommendations")
    if not isinstance(items, list):
        raise ContractError("recommendations is not a list")
    checked = []
    for position, item in enumerate(items):
        where = f"recommendations[{position}] ({item.get('content_id') if isinstance(item, dict) else item!r})"
        if not isinstance(item, dict):
            raise ContractError(f"{where} is not an object")
        if not isinstance(item.get("content_id"), str) or not item["content_id"]:
            raise ContractError(f"{where} has no content_id")
        if not isinstance(item.get("title"), str) or not item["title"].strip():
            raise ContractError(f"{where} has no title")
        if not isinstance(item.get("reason"), str) or not item["reason"].strip():
            raise ContractError(f"{where} has no reason")
        score = item.get("score")
        if (isinstance(score, bool) or not isinstance(score, (int, float)) or math.isnan(score)
                or not 0 <= score <= 1):
            raise ContractError(f"{where} has score {score!r}, not a number from 0 to 1")
        checked.append({**item, "score": float(score)})
    result["recommendations"] = checked
    return result


def _student_id(value):
    """The student_id of a request body: a non-empty string (a number is taken as its text)."""
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise ValueError("student_id must be a non-empty string.")
    value = str(value).strip()
    if not value:
        raise ValueError("student_id is required.")
    if len(value) > MAX_STUDENT_ID_CHARS:
        raise ValueError(f"student_id is limited to {MAX_STUDENT_ID_CHARS} characters.")
    return value


def _top_k(value):
    """top_k: an integer 1-50 (absent or null: 5). "5" and 5.0 are accepted; 5.5, true, "a" are not."""
    if value is None:
        return TOP_K_DEFAULT
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    elif isinstance(value, str) and value.strip().isdigit():
        value = int(value.strip())
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("top_k must be an integer.")
    if not 1 <= value <= TOP_K_MAX:
        raise ValueError(f"top_k must be between 1 and {TOP_K_MAX}.")
    return value


def _recommend_context(value):
    """context: an object, absent or null; its current_topic a string, absent or null."""
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError("context must be an object.")
    topic = value.get("current_topic")
    if topic is not None and not isinstance(topic, str):
        raise ValueError("context.current_topic must be a string.")
    if topic is not None and len(topic) > MAX_TOPIC_CHARS:
        raise ValueError(f"context.current_topic is limited to {MAX_TOPIC_CHARS} characters.")
    context = dict(value)
    if topic is None or not topic.strip():
        context.pop("current_topic", None)
    return context


@api.route("/health", methods=["GET"])
def health():
    components = {}
    try:
        nli = get_nli()
        components["verifier"] = {"status": "ok" if nli and nli.is_installed() else "unavailable",
                                  "model": nli.model_name if nli else None,
                                  "loaded": bool(nli and nli.loaded), "warm": bool(getattr(nli, "warm", False)),
                                  "device": getattr(nli, "device", None)}
    except Exception as exc:  # noqa: BLE001
        components["verifier"] = {"status": "error", "detail": str(exc)}
    try:
        llm = get_backend()
        if llm is None:
            components["generator"] = {"status": "unavailable", "state": "rules_mode",
                                       "detail": "NEXORA_LLM_BACKEND=rules: no local model configured"}
        else:
            # ?deep=1 also checks that the model can generate (one token, cached)
            state = llm.health(deep=request.args.get("deep") == "1")
            components["generator"] = {
                "status": "ok" if state["state"] in ("ready", "busy") else "unavailable",
                "state": state["state"], "detail": state["detail"], "model": llm.model,
                "host": state["host"], "generation": state["generation"],
                "installed_models": state.get("installed")}
    except Exception as exc:  # noqa: BLE001
        components["generator"] = {"status": "error", "detail": str(exc)}
    try:
        stats = evidence.get_store().stats()
        components["knowledge_base"] = {"status": "ok", "documents": stats.get("documents"),
                                        "chunks": stats.get("chunks")}
    except Exception as exc:  # noqa: BLE001
        components["knowledge_base"] = {"status": "error", "detail": str(exc)}
    try:
        store.ensure_catalog()
        components["learner_store"] = {"status": "ok", **store.counts()}
    except Exception as exc:  # noqa: BLE001
        components["learner_store"] = {"status": "error", "detail": str(exc)}

    try:
        courses.ensure_synced()
        components["courses"] = {"status": "ok" if not courses.catalog_errors() else "degraded",
                                 "courses": len(courses.list_courses()), "errors": courses.catalog_errors()}
    except Exception as exc:  # noqa: BLE001
        components["courses"] = {"status": "error", "detail": str(exc)}

    # verify and recommend work without the generator; verify needs the verifier
    essential = ("verifier", "knowledge_base", "learner_store")
    status = "ok" if all(components[c]["status"] == "ok" for c in essential) else "degraded"
    return jsonify({"status": status, "service": "nexora", "version": "1.0",
                    "time": store.now(), "components": components})


@api.route("/verify", methods=["POST"])
def verify():
    data = body()
    text = data.get("response_text")
    if not isinstance(text, str) or not text.strip():
        return error("response_text must be a non-empty string.")
    if len(text) > MAX_RESPONSE_CHARS:
        return error(f"response_text is limited to {MAX_RESPONSE_CHARS} characters.")
    context = data.get("source_context")
    if context is None:                  # optional: absent or null
        context = []
    if isinstance(context, str):
        context = [context]
    if not isinstance(context, list) or not all(isinstance(c, str) for c in context):
        return error("source_context must be a list of strings.")
    if len(context) > MAX_CONTEXT_ITEMS:
        return error(f"source_context is limited to {MAX_CONTEXT_ITEMS} passages.")
    use_kb = data.get("use_knowledge_base", True) is not False
    subject = data.get("subject")
    if subject is not None and not isinstance(subject, str):
        return error("subject must be a string.")
    nli = get_nli()
    if nli is None or not nli.is_installed():
        return error("The verification model is not installed on this server.", 503)
    result = trust.verify_text(text, context, use_knowledge_base=use_kb, nli=nli,
                               subject=(subject or "")[:120])
    return jsonify(official_verify(result))


@api.route("/recommend", methods=["POST"])
def recommend():
    data = body()
    student_id = _student_id(data.get("student_id"))
    top_k = _top_k(data.get("top_k"))
    context = _recommend_context(data.get("context"))
    guard_student(student_id)
    store.ensure_catalog()
    result = official_recommendations(recommender.recommend(student_id, top_k, context), student_id)
    result["known_student"] = store.get_student(student_id) is not None
    return jsonify(result)


@api.route("/students", methods=["GET"])
def students():
    """Learners in the store (ids and where their data comes from), for choosing one."""
    me = identity.current()
    with store.connect() as db:
        rows = db.execute("SELECT student_id, source, level FROM students ORDER BY "
                          "CASE WHEN student_id = ? THEN 0 WHEN student_id LIKE 'demo-%' THEN 1 ELSE 2 END, "
                          "student_id LIMIT 500", (me,)).fetchall()
    # the other app learners (accounts, guests) are never listed
    visible = [dict(r) for r in rows if r["student_id"] == me or not identity.is_account_learner(r["student_id"])]
    return jsonify({"local_student_id": me, "students": visible})


@api.route("/students/<student_id>/mastery", methods=["GET"])
def student_mastery(student_id):
    guard_student(student_id)
    store.ensure_catalog()
    return jsonify(recommender.student_mastery(student_id))


@api.route("/students/<student_id>/adaptive-plan", methods=["GET"])
def student_adaptive_plan(student_id):
    """
    The adaptive plan (adaptive.plan): diagnostic topics, gaps and the
    sequence learn / reinforce / skip / advance towards ?goal= (a topic id,
    or free text matched to the catalogue). adaptive.py is imported here,
    not at the top: without it this route answers 501 and the rest of the
    API is unaffected.
    """

    guard_student(student_id)
    goal = (request.args.get("goal") or "").strip()
    if len(goal) > MAX_TOPIC_CHARS:
        return error(f"goal is limited to {MAX_TOPIC_CHARS} characters.")
    try:
        import adaptive
    except ImportError as exc:
        if getattr(exc, "name", None) != "adaptive":
            raise                          # adaptive.py exists but is broken: a real error
        return jsonify({"error": "The adaptive planner is not installed on this server.",
                        "reason": "not_implemented"}), 501
    store.ensure_catalog()
    goal_topic = None
    if goal:
        if goal in store.topics():
            goal_topic = goal
        else:
            import content_index
            goal_topic, _ = content_index.match_topic(goal)
            if not goal_topic:
                return error("goal matches no topic of the catalogue.", 404)
    plan = dict(adaptive.plan(student_id, goal_topic=goal_topic))
    plan["student_id"] = student_id
    plan["generated_at"] = _iso_utc(plan.get("generated_at"))
    return jsonify(plan)


@api.route("/students/<student_id>", methods=["PUT"])
def put_student(student_id):
    guard_student(student_id)
    data = body()
    store.upsert_student(student_id, **{k: data.get(k) for k in store.STUDENT_FIELDS if k != "source"})
    mastery.refresh(student_id)
    return jsonify({"student": store.get_student(student_id)})


@api.route("/students/<student_id>/assessments", methods=["POST"])
def post_assessment(student_id):
    guard_student(student_id)
    if identity.is_account_learner(student_id):
        # a learner of this app cannot report its own score: scores come from
        # the quizzes and assessments graded on the server
        return error("Scores of NEXORA learners come only from quizzes and assessments graded by NEXORA.", 403)
    data = body()
    store.ensure_catalog()
    topic_id = data.get("topic_id")
    if not topic_id and data.get("content_id"):
        item = next((c for c in store.content() if c["content_id"] == data["content_id"]), None)
        topic_id = item and item["topic_id"]
    if topic_id not in store.topics():
        return error("Unknown topic_id (or content_id).", 404)
    try:
        score, max_score = float(data["score"]), float(data["max_score"])
    except (KeyError, TypeError, ValueError):
        return error("score and max_score must be numbers.")
    if max_score <= 0 or not 0 <= score <= max_score:
        return error("score must be between 0 and max_score, and max_score positive.")
    store.upsert_student(student_id)
    before = mastery.compute(student_id).get(topic_id, {}).get("mastery")
    started = time.perf_counter()
    store.add_assessment(student_id, topic_id, score, max_score, kind=data.get("kind", "quiz"),
                         content_id=data.get("content_id"), attempt=data.get("attempt"),
                         taken_at=data.get("timestamp"), source=data.get("source", "api"))
    after = mastery.refresh(student_id)[topic_id]
    return jsonify({"student_id": student_id, "topic_id": topic_id, "mastery_before": before,
                    "mastery_after": after["mastery"], "state": after["state"],
                    "updated_in_ms": round((time.perf_counter() - started) * 1000, 1)}), 201


@api.route("/students/<student_id>/engagement", methods=["POST"])
def post_engagement(student_id):
    guard_student(student_id)
    data = body()
    store.ensure_catalog()
    content_id = data.get("content_id")
    if content_id and not any(c["content_id"] == content_id for c in store.content()):
        return error("Unknown content_id.", 404)
    store.upsert_student(student_id)
    try:
        store.add_engagement(student_id, str(data.get("event_type", "")), content_id=content_id,
                             time_spent_s=data.get("time_spent_s"), at=data.get("timestamp"),
                             source=data.get("source", "api"))
    except ValueError as exc:
        return error(str(exc))
    return jsonify({"student_id": student_id, "recorded": True}), 201


@api.route("/content", methods=["GET"])
def content():
    store.ensure_catalog()
    topic = request.args.get("topic_id")
    items = [c for c in store.content() if not topic or c["topic_id"] == topic]
    return jsonify({"topics": list(store.topics().values()), "content": items})


@api.route("/courses", methods=["GET"])
def course_list():
    courses.ensure_synced()
    query = request.args.get("q", "")[:200]
    level = request.args.get("level", "")
    if level and level not in courses.LEVELS:
        return error(f"level must be one of {', '.join(courses.LEVELS)}.")
    found = courses.list_courses(query, request.args.get("category", "")[:80], level)
    for course in found:
        course["preparation"] = _preparation(course["id"])
    return jsonify({"courses": found, "total": len(found), **courses.facets()})


def _preparation(course_id):
    """What the catalogue shows: published, or preparing with how many lessons are ready."""
    state = course_prep.course_state(course_id)
    if not config.REQUIRE_PREPARED_COURSES:
        state = {**state, "published": True}
    found = {k: state[k] for k in ("state", "published", "lessons_ready", "lessons_total")}
    # event mode: studied in the lessons that have content (EVENT_READY), never
    # called fully prepared; counts say how many lessons come from where
    found["event_ready"] = bool(progress.event_rules(course_id))
    if found["event_ready"]:
        content = progress.lesson_content(course_id)
        found.update(status="EVENT_READY", lessons_available=len(content),
                     lessons_curated=sum(1 for v in content.values() if v == "curated"),
                     lessons_prepared=sum(1 for v in content.values() if v == "prepared"))
    else:
        found["status"] = "FULLY_PREPARED" if found["published"] else "PREPARING"
    return found


@api.route("/courses/<course_id>", methods=["GET"])
def course_get(course_id):
    courses.ensure_synced()
    course = courses.get_course(course_id)
    if course is None:
        return error("There is no such course.", 404)
    course["preparation"] = _preparation(course_id)
    states = course_prep.lesson_states(course_id)
    for module in course["modules_detail"]:
        for lesson in module["lessons"]:
            row = states.get((module["id"], lesson["id"])) or {}
            lesson["prepared"] = row.get("state") == course_prep.READY
            lesson["has_slides"] = bool(row.get("state") == course_prep.READY and row.get("slides"))
            if course["preparation"]["event_ready"] and not lesson["prepared"]:
                item = curated.lesson(course_id, module["id"], lesson["id"])
                lesson["curated"] = item is not None
                lesson["has_slides"] = bool(item and item.get("slides"))
    return jsonify(course)


@api.errorhandler(progress.ProgressError)
def progress_refused(exc):
    return jsonify({"error": str(exc), "reason": exc.reason}), exc.status


@api.route("/courses/<course_id>/enroll", methods=["POST"])
def course_enroll(course_id):
    courses.ensure_synced()
    _, created = progress.enroll(progress.learner_id(), course_id)
    return jsonify(progress.course_view(progress.learner_id(), course_id)), 201 if created else 200


@api.route("/courses/<course_id>/progress", methods=["GET"])
def course_progress(course_id):
    courses.ensure_synced()
    view = progress.course_view(progress.learner_id(), course_id)
    if view is None:
        return error("There is no such course.", 404)
    return jsonify(view)


@api.route("/courses/<course_id>/lessons/<module_id>/<lesson_id>/start", methods=["POST"])
def lesson_start(course_id, module_id, lesson_id):
    courses.ensure_synced()
    interaction_id = str(body().get("interaction_id") or "")
    return jsonify(progress.start_lesson(progress.learner_id(), course_id, module_id, lesson_id, interaction_id))


@api.route("/courses/<course_id>/lessons/<module_id>/<lesson_id>/open", methods=["POST"])
def lesson_open(course_id, module_id, lesson_id):
    """The lesson to show (yours, or a verified cached copy saved as yours), or the question to generate."""

    from app import save_interaction           # the same saving as every answer
    courses.ensure_synced()
    preferences = body().get("preferences") or {}
    if not isinstance(preferences, dict):
        return error("preferences must be an object.")
    preferences = {"level": preferences.get("level"), "style": preferences.get("style"),
                   "interests": [str(i)[:60] for i in (preferences.get("interests") or [])][:6]}
    return jsonify(progress.open_lesson(progress.learner_id(), course_id, module_id, lesson_id, preferences,
                                        save_interaction, personalize=body().get("personalize") is True))


@api.route("/courses/<course_id>/lessons/<module_id>/<lesson_id>/slides", methods=["POST"])
def lesson_slide_seen(course_id, module_id, lesson_id):
    """{"slide": n}: the learner viewed slide n of the lesson's deck; returns the progress through it."""
    courses.ensure_synced()
    number = body().get("slide")
    if isinstance(number, bool) or not isinstance(number, int):
        return error("slide must be a slide number.")
    return jsonify({"progress": progress.see_slide(progress.learner_id(), course_id, module_id, lesson_id,
                                                   number)})


@api.route("/courses/<course_id>/lessons/<module_id>/<lesson_id>/activity", methods=["GET"])
def lesson_activity(course_id, module_id, lesson_id):
    """The lesson's learning activity (no answer until it is done), or {"activity": null}."""
    courses.ensure_synced()
    return jsonify({"activity": progress.activity_for(progress.learner_id(), course_id, module_id, lesson_id)})


@api.route("/courses/<course_id>/lessons/<module_id>/<lesson_id>/activity", methods=["POST"])
def lesson_activity_answer(course_id, module_id, lesson_id):
    """{"choice": option index}: graded on the server; correct once = the activity is done."""
    courses.ensure_synced()
    return jsonify(progress.answer_activity(progress.learner_id(), course_id, module_id, lesson_id,
                                            body().get("choice")))


@api.route("/courses/<course_id>/lessons/<module_id>/<lesson_id>/complete", methods=["POST"])
def lesson_complete(course_id, module_id, lesson_id):
    courses.ensure_synced()
    view, changed = progress.complete_lesson(progress.learner_id(), course_id, module_id, lesson_id)
    return jsonify({**view, "changed": changed})


# ------------------------------------------------------------
# COURSE ASSESSMENTS
# ------------------------------------------------------------

@api.errorhandler(course_assessments.AssessmentError)
def assessment_refused(exc):
    return jsonify({"error": str(exc), "reason": exc.reason}), exc.status


@api.route("/courses/<course_id>/assessments", methods=["POST"])
def assessment_start(course_id):
    courses.ensure_synced()
    data = body()
    kind = str(data.get("kind") or "")
    if kind not in ("module", "final"):
        return error("kind must be module or final.")
    record = course_assessments.start(progress.learner_id(), course_id, kind, data.get("module_id"),
                                      lambda: get_backend(), lambda: get_nli())
    return jsonify(course_assessments.state(progress.learner_id(), record["assessment_id"])), 202


def _assessment(course_id, assessment_id):
    found = course_assessments.state(progress.learner_id(), assessment_id)
    if found is None or found["assessment"]["course_id"] != course_id:
        raise course_assessments.AssessmentError("There is no such assessment.", 404, "unknown_assessment")
    return found


@api.route("/courses/<course_id>/assessments/<assessment_id>", methods=["GET"])
def assessment_get(course_id, assessment_id):
    return jsonify(_assessment(course_id, assessment_id))


@api.route("/courses/<course_id>/assessments/<assessment_id>/submit", methods=["POST"])
def assessment_submit(course_id, assessment_id):
    found = _assessment(course_id, assessment_id)
    if not found["quiz"]:
        return error("This assessment is not ready yet.", 409)
    try:
        result = quiz_engine.submit(found["quiz"]["id"], body().get("answers"))
    except quiz_engine.InvalidSubmission as exc:
        return error(str(exc), 400)
    quiz, _ = learning.get_quiz(found["quiz"]["id"])
    result.update(course_assessments.record_result(quiz, result))
    return jsonify({"status": "success", "result": result})


# ------------------------------------------------------------
# KNOWLEDGE GRAPH AND RECOMMENDATIONS
# ------------------------------------------------------------

@api.route("/graph", methods=["GET"])
def graph():
    courses.ensure_synced()
    course_id = request.args.get("course", "")
    if not course_id:
        whole = knowledge_graph.build()
        return jsonify({"nodes": list(whole["nodes"].values()), "edges": whole["edges"]})
    found = knowledge_graph.course_graph(course_id, progress.learner_id())
    if found is None:
        return error("There is no such course.", 404)
    return jsonify(found)


@api.route("/me/recommendations", methods=["GET"])
def my_recommendations():
    courses.ensure_synced()
    try:
        limit = max(1, min(int(request.args.get("limit", 6)), 20))
    except ValueError:
        return error("limit must be a number.")
    items = knowledge_graph.recommend(progress.learner_id(), limit=limit, log=request.args.get("log") == "1")
    return jsonify({"recommendations": items})


# ------------------------------------------------------------
# STREAKS AND ACHIEVEMENTS
# ------------------------------------------------------------

def _browser_tz():
    """The browser's IANA time zone (?tz= or X-Timezone), used when the learner has none saved."""
    return request.args.get("tz") or request.headers.get("X-Timezone")


@api.route("/me/streak", methods=["GET"])
def my_streak():
    courses.ensure_synced()
    return jsonify(achievements.summary(progress.learner_id(), _browser_tz()))


@api.route("/me/achievements", methods=["GET"])
def my_achievements():
    courses.ensure_synced()
    return jsonify(achievements.dashboard(progress.learner_id(), _browser_tz()))


@api.errorhandler(certificates.CertificateError)
def certificate_error(exc):
    return jsonify({"error": str(exc), "reason": exc.reason}), exc.status


@api.route("/courses/<course_id>/certificate", methods=["GET"])
def course_certificate(course_id):
    courses.ensure_synced()
    return jsonify(certificates.eligibility(progress.learner_id(), course_id, certificates.base_url()))


@api.route("/courses/<course_id>/certificate", methods=["POST"])
def issue_certificate(course_id):
    courses.ensure_synced()
    cert, created = certificates.issue(progress.learner_id(), course_id, certificates.base_url())
    return jsonify({"certificate": cert, "created": created}), 201 if created else 200


@api.route("/me/certificates", methods=["GET"])
def my_certificates():
    courses.ensure_synced()
    me = progress.learner_id()
    issued = [certificates.own_view(c, certificates.base_url()) for c in certificates.mine(me)]
    have = {c["course_id"] for c in issued}
    waiting = [{"course_id": c["course_id"], "title": c["title"]} for c in progress.my_courses(me)
               if c["completed"] and c["course_id"] not in have
               and courses.get_course(c["course_id"])["rules"]["certificate"]["available"]]
    return jsonify({"certificates": issued, "ready": waiting, "can_receive": identity.kind(me) == "user"})


@api.route("/me/certificates/<cert_id>/pdf", methods=["GET"])
def my_certificate_pdf(cert_id):
    cert = certificates.get(cert_id)
    if cert is None or cert["learner_id"] != progress.learner_id():
        return error("There is no such certificate.", 404)
    return certificates.pdf_response(cert)


@api.route("/certificates/<cert_id>", methods=["GET"])
def verify_certificate(cert_id):
    cert = certificates.get(cert_id)
    if cert is None:
        return jsonify({"valid": False, "error": "No certificate has this id."}), 404
    return jsonify(certificates.public_view(cert))


@api.route("/me/courses", methods=["GET"])
def my_courses():
    courses.ensure_synced()
    return jsonify({"courses": progress.my_courses(progress.learner_id())})


@api.route("/me/profile", methods=["GET"])
def my_profile():
    """
    The learner's profile page, from real records only: account (or
    guest), courses and their progress, assessment history, topic
    strengths and areas to revise, recent activity and the next action.
    """

    import accounts
    import learning
    import paths
    courses.ensure_synced()
    me = identity.current()
    mine = progress.my_courses(me)
    titles = {c["id"]: c["title"] for c in courses.list_courses()}

    with store.connect() as db:
        attempts = [dict(r) for r in db.execute(
            "SELECT * FROM course_assessment_attempts WHERE learner_id = ? ORDER BY submitted_at DESC LIMIT 20",
            (me,))]
        lessons = [dict(r) for r in db.execute(
            "SELECT course_id, module_id, lesson_id, completed_at FROM lesson_progress WHERE learner_id = ? "
            "AND status = 'completed' ORDER BY completed_at DESC LIMIT 8", (me,))]
    snapshot = learning.snapshot()
    profile = snapshot["profile"]

    lesson_titles = {}
    for row in lessons:
        course = courses.get_course(row["course_id"]) or {"modules_detail": []}
        for module in course["modules_detail"]:
            for lesson in module["lessons"]:
                lesson_titles[(row["course_id"], module["id"], lesson["id"])] = lesson["title"]

    weak_paths = [{"topic": t["name"], "subject": v["subject"], "mastery": t["mastery"]}
                  for v in paths.overview(me) for t in v["topics"] if t["weak"]]
    quizzes = [a for a in profile["recent_activity"] if a["kind"] == "quiz"]
    activity = ([{"kind": "lesson", "at": r["completed_at"], "course": titles.get(r["course_id"], r["course_id"]),
                  "text": lesson_titles.get((r["course_id"], r["module_id"], r["lesson_id"]), r["lesson_id"])}
                 for r in lessons]
                + [{"kind": a["kind"], "at": a["at"], "text": a.get("text") or a.get("topic"),
                    "topic": a.get("topic"), "correct": a.get("correct"), "total": a.get("total")}
                   for a in profile["recent_activity"]])
    activity.sort(key=lambda a: a["at"] or "", reverse=True)

    active = next((c for c in mine if not c["completed"]), None)
    if active:
        next_action = {"kind": "course", "course_id": active["course_id"], "title": active["title"],
                       "next": active["next"], "reason": active["next"].get("reason")}
    elif snapshot["recommendations"]:
        next_action = {"kind": "topic", **snapshot["recommendations"][0]}
    else:
        next_action = {"kind": "explore", "reason": "Pick a course, or ask the AI tutor about anything."}

    return jsonify({
        **accounts.me_payload(),
        "courses": {"in_progress": [c for c in mine if not c["completed"]],
                    "completed": [c for c in mine if c["completed"]]},
        "assessments": {
            "course": [{**a, "course": titles.get(a["course_id"], a["course_id"])} for a in attempts],
            "quizzes": quizzes,
            "accuracy": profile["accuracy"], "answers": profile["answers"],
        },
        "topics": {"strong": profile["strong"], "developing": profile["developing"],
                   "needs_practice": profile["needs_practice"], "untested": profile["untested"]},
        "revision": {"topics": profile["needs_practice"], "path_topics": weak_paths,
                     "repeated_mistakes": profile["repeated_mistakes"]},
        "activity": activity[:10],
        "achievements": {"badges": achievements.earned_badges(identity.current()),
                         "streak": achievements.summary(identity.current(), _browser_tz())},
        "certificates": [certificates.own_view(c) for c in certificates.mine(me)],
        "next_action": next_action,
        "has_learning": bool(mine or profile["has_data"] or weak_paths),
    })


def local_student_id():
    return identity.current()


# ------------------------------------------------------------
# ADMINISTRATION: COURSE PREPARATION AND THE SCHEDULER
# ------------------------------------------------------------
# For whoever runs this NEXORA installation: requests from this machine,
# or with the header X-Nexora-Admin set to config.ADMIN_TOKEN.

def is_admin():
    token = request.headers.get("X-Nexora-Admin", "")
    if config.ADMIN_TOKEN and token:
        import hmac
        return hmac.compare_digest(token, config.ADMIN_TOKEN)
    return (request.remote_addr or "") in ("127.0.0.1", "::1", "localhost")


def _admin_only():
    if not is_admin():
        return error("Administrators only.", 403)
    return None


@api.route("/admin/status", methods=["GET"])
def admin_status():
    refused = _admin_only()
    if refused:
        return refused
    return jsonify({"admin": True})


@api.route("/admin/course-prep", methods=["GET"])
def admin_course_prep():
    refused = _admin_only()
    if refused:
        return refused
    courses.ensure_synced()
    return jsonify(course_prep.overview())


@api.route("/admin/course-prep/<course_id>", methods=["GET"])
def admin_course_prep_lessons(course_id):
    refused = _admin_only()
    if refused:
        return refused
    courses.ensure_synced()
    course = courses.get_course(course_id)
    if course is None:
        return error("There is no such course.", 404)
    states = course_prep.lesson_states(course_id)
    lessons = []
    for module_id, lesson, position in course_prep.lessons_of(course):
        row = states.get((module_id, lesson["id"])) or {}
        lessons.append({"module_id": module_id, "lesson_id": lesson["id"], "title": lesson["title"],
                        "state": row.get("state"), "attempts": row.get("attempts", 0), "error": row.get("error"),
                        "seconds": row.get("seconds"), "has_slides": bool(row.get("slides")),
                        "has_quiz": bool(row.get("quiz")), "quiz_error": row.get("quiz_error"),
                        "checks": json.loads(row["checks"]) if row.get("checks") else None,
                        "updated_at": row.get("updated_at")})
    return jsonify({"course": {"id": course_id, "title": course["title"]}, **course_prep.course_state(course_id),
                    "lessons": lessons})


@api.route("/admin/course-prep/<course_id>", methods=["POST"])
def admin_course_prep_request(course_id):
    """Queues the course's lessons that are not prepared for their current definition."""
    refused = _admin_only()
    if refused:
        return refused
    courses.ensure_synced()
    try:
        queued = course_prep.request(course_id)
    except KeyError:
        return error("There is no such course.", 404)
    return jsonify({"queued": queued, **course_prep.course_state(course_id)}), 202


@api.route("/admin/metrics", methods=["GET"])
def admin_metrics():
    refused = _admin_only()
    if refused:
        return refused
    import system_metrics
    return jsonify(system_metrics.snapshot())


# ------------------------------------------------------------
# CONTENT VERIFICATION: TEXT FROM ANY SOURCE (content_check.py)
# ------------------------------------------------------------

@api.errorhandler(content_check.CheckError)
def content_check_refused(exc):
    return jsonify({"error": str(exc), "reason": exc.reason}), exc.status


@api.route("/content-checks", methods=["POST"])
def content_check_run():
    """{"text": "...", "subject"?: "...", "corrections"?: true}: checks the text and stores the result for you."""
    data = body()
    result = content_check.check(data.get("text"), subject=str(data.get("subject") or "")[:120],
                                 llm=get_backend() if data.get("corrections", True) is not False else None,
                                 nli=get_nli(), corrections=data.get("corrections", True) is not False)
    return jsonify(result), 201


@api.route("/content-checks", methods=["GET"])
def content_check_list():
    return jsonify({"checks": content_check.history()})


@api.route("/content-checks/<check_id>", methods=["GET"])
def content_check_get(check_id):
    found = content_check.get(check_id)
    if found is None:
        return error("There is no such check.", 404)
    return jsonify(found)


@api.route("/content-checks/<check_id>", methods=["DELETE"])
def content_check_delete(check_id):
    if not content_check.delete(check_id):
        return error("There is no such check.", 404)
    return jsonify({"deleted": check_id})
