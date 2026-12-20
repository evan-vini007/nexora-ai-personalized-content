# ============================================================
# NEXORA - COURSES PREPARED BEFORE PUBLICATION
# ============================================================
#
# A predefined course is taught from lessons written, verified, illustrated
# and quizzed BEFORE any student opens it: opening a lesson only reads it.
# (Ask AI stays on demand: a student asked for that answer.)
#
# For every lesson of a requested course, one background job:
#
#   QUEUED -> GENERATING          the same pipeline as every answer, all
#                                 three levels (app._process_generation:
#                                 evidence, generation, claims, verification,
#                                 correction, checks, reliability), with the
#                                 default style and no interests
#          -> VERIFYING           the publication check (publishable): every
#                                 level written by the model and verified, no
#                                 level the verifier found misleading or
#                                 fabricated, no offline fallback
#          -> PREPARING_VISUALS   a slide deck when a picture helps (slides.py)
#          -> PREPARING_ASSESSMENTS  the lesson quiz at the course's level,
#                                 checked like every quiz (quiz.py)
#          -> READY
#   FAILED  after MAX_ATTEMPTS attempts (each retried after RETRY_AFTER_S);
#           the reason is kept. STALE: the lesson's definition (question,
#           objectives) changed since it was prepared: never served,
#           prepared again.
#
# A course is published (READY) only when every lesson is READY for its
# current definition; until then students see "Preparing" and cannot open
# it (course_state). Records survive restarts; interrupted jobs are queued
# again (resume). One job per lesson at a time.
#
# Priority (priority.py P4): a job starts only when no learner's answer,
# quiz, assessment or check is running, its model calls wait for them, and
# a question asked meanwhile stops it at once (the lesson is queued again,
# with no attempt counted), so course preparation never holds up Ask AI.

import hashlib
import json
import queue
import threading
import time
import uuid
from contextlib import contextmanager

import cancellation
import config
import courses
import identity
import priority
import publication
import quiz as quiz_engine
import slides

NOT_STARTED, QUEUED, GENERATING, VERIFYING, PREPARING_VISUALS, PREPARING_ASSESSMENTS, READY, FAILED, STALE = (
    "NOT_STARTED", "QUEUED", "GENERATING", "VERIFYING", "PREPARING_VISUALS", "PREPARING_ASSESSMENTS", "READY",
    "FAILED", "STALE")
WORKING = (GENERATING, VERIFYING, PREPARING_VISUALS, PREPARING_ASSESSMENTS)
# bumped when the preparation itself changes (prompts, checks): every lesson
# is then STALE and prepared again
PREP_VERSION = "1"
OWNER = "system-course-prep"       # the identity jobs run as (no learner's records are touched)
STYLE = "simple"
MAX_ATTEMPTS = 3
RETRY_AFTER_S = 60
PREEMPTED_AFTER_S = 20             # a stopped job waits this long before it is tried again
IDLE_S = 3                         # nothing higher running for this long before a job starts
INLINE = False                     # tests: jobs run on the calling thread

SCHEMA = """
CREATE TABLE IF NOT EXISTS prepared_lessons (
    course_id TEXT NOT NULL, module_id TEXT NOT NULL, lesson_id TEXT NOT NULL,
    position INTEGER NOT NULL DEFAULT 0,
    question TEXT NOT NULL, version TEXT NOT NULL, state TEXT NOT NULL,
    result TEXT, slides TEXT, quiz TEXT, quiz_level TEXT, quiz_error TEXT, checks TEXT,
    attempts INTEGER NOT NULL DEFAULT 0, error TEXT, job_id TEXT,
    seconds REAL, updated_at TEXT NOT NULL, ready_at TEXT,
    PRIMARY KEY (course_id, module_id, lesson_id)
);
CREATE INDEX IF NOT EXISTS prepared_lessons_state ON prepared_lessons (course_id, state);
CREATE TABLE IF NOT EXISTS course_prep (
    course_id TEXT PRIMARY KEY, requested_at TEXT NOT NULL, published_at TEXT, published_version TEXT
);
"""

_ready_paths = set()
_lock = threading.Lock()
_queue = queue.Queue()
_pending = set()
_worker = {"thread": None}
_providers = {"generate": None, "llm": lambda: None, "nli": lambda: None, "preemptible": None}
_stats = {"started": 0, "ready": 0, "failed": 0, "preempted": 0, "running": 0}


def configure(generate, llm, nli, preemptible):
    """
    generate(question, preferences) -> answer body (app._process_generation);
    llm(), nli(): backends for slides and quizzes; preemptible(token): a
    context in which a new question stops the job (app.py).
    """
    _providers.update(generate=generate, llm=llm, nli=nli, preemptible=preemptible)


@contextmanager
def connect():
    with courses.connect() as db:
        if config.COURSES_PATH not in _ready_paths:
            db.executescript(SCHEMA)
            _ready_paths.add(config.COURSES_PATH)
        yield db


def now():
    return courses.now()


# ------------------------------------------------------------
# WHAT A LESSON IS
# ------------------------------------------------------------

def lessons_of(course):
    """[(module_id, lesson, position)] in course order."""
    found, position = [], 0
    for module in course["modules_detail"]:
        for lesson in module["lessons"]:
            found.append((module["id"], lesson, position))
            position += 1
    return found


def version_of(course, lesson):
    """The lesson's definition (and the preparation's version): a change makes it STALE."""
    basis = json.dumps({"q": lesson["question"], "o": lesson["objectives"], "level": course["level"],
                        "prep": PREP_VERSION}, sort_keys=True)
    return hashlib.sha256(basis.encode("utf-8")).hexdigest()[:24]


def preferences_for(course):
    return {"level": course["level"], "style": STYLE, "interests": []}


def _row(db, course_id, module_id, lesson_id):
    row = db.execute("SELECT * FROM prepared_lessons WHERE course_id = ? AND module_id = ? AND lesson_id = ?",
                     (course_id, module_id, lesson_id)).fetchone()
    return dict(row) if row else None


def _write(course_id, module_id, lesson_id, **fields):
    fields["updated_at"] = now()
    with connect() as db:
        if _row(db, course_id, module_id, lesson_id):
            db.execute(f"UPDATE prepared_lessons SET {', '.join(f'{k} = ?' for k in fields)} "
                       "WHERE course_id = ? AND module_id = ? AND lesson_id = ?",
                       (*fields.values(), course_id, module_id, lesson_id))
        else:
            columns = ["course_id", "module_id", "lesson_id", *fields]
            db.execute(f"INSERT INTO prepared_lessons ({', '.join(columns)}) "
                       f"VALUES ({', '.join('?' for _ in columns)})", (course_id, module_id, lesson_id, *fields.values()))


def _finish(course_id, module_id, lesson_id, version, job, **fields):
    """Writes a job's outcome only if the record is still this job for this definition (compare-and-set)."""
    fields["updated_at"] = now()
    with connect() as db:
        done = db.execute(
            f"UPDATE prepared_lessons SET {', '.join(f'{k} = ?' for k in fields)} WHERE course_id = ? AND "
            f"module_id = ? AND lesson_id = ? AND version = ? AND job_id = ? AND state IN "
            f"({', '.join('?' for _ in WORKING)})",
            (*fields.values(), course_id, module_id, lesson_id, version, job, *WORKING)).rowcount
    return done == 1


# ------------------------------------------------------------
# STATES
# ------------------------------------------------------------

def lesson_states(course_id):
    """{(module_id, lesson_id): row} for a course, each row's state checked against the current definition."""

    course = courses.get_course(course_id)
    if course is None:
        return {}
    with connect() as db:
        rows = {(r["module_id"], r["lesson_id"]): dict(r) for r in
                db.execute("SELECT * FROM prepared_lessons WHERE course_id = ?", (course_id,))}
    states = {}
    for module_id, lesson, position in lessons_of(course):
        row = rows.get((module_id, lesson["id"]))
        if row is None:
            states[(module_id, lesson["id"])] = {"state": NOT_STARTED, "position": position}
        elif row["version"] != version_of(course, lesson):
            states[(module_id, lesson["id"])] = {**row, "state": STALE}
        else:
            states[(module_id, lesson["id"])] = row
    return states


def course_state(course_id):
    """
    The preparation state of a course for the catalogue: published only
    when every lesson is READY for its current definition.
    """

    states = lesson_states(course_id)
    total = len(states)
    counts = {}
    for row in states.values():
        counts[row["state"]] = counts.get(row["state"], 0) + 1
    ready = counts.get(READY, 0)
    with connect() as db:
        record = db.execute("SELECT * FROM course_prep WHERE course_id = ?", (course_id,)).fetchone()
    if total and ready == total:
        state = READY
    elif counts.get(FAILED) and not any(counts.get(s) for s in (QUEUED, *WORKING)):
        state = FAILED
    elif any(counts.get(s) for s in (QUEUED, *WORKING)):
        state = "PREPARING"
    elif counts.get(STALE):
        state = STALE
    elif record:
        state = "PREPARING"
    else:
        state = NOT_STARTED
    return {"state": state, "published": state == READY, "lessons_total": total, "lessons_ready": ready,
            "counts": counts, "requested_at": record["requested_at"] if record else None}


def published(course_id):
    return course_state(course_id)["published"]


def prepared_lesson(course_id, module_id, lesson_id):
    """The READY lesson for its current definition ({result, slides, quiz, ...}), else None."""
    row = lesson_states(course_id).get((module_id, lesson_id))
    if not row or row.get("state") != READY:
        return None
    return {"result": json.loads(row["result"]), "slides": json.loads(row["slides"]) if row.get("slides") else None,
            "quiz": json.loads(row["quiz"]) if row.get("quiz") else None, "quiz_level": row.get("quiz_level"),
            "checks": json.loads(row["checks"]) if row.get("checks") else None, "version": row["version"],
            "ready_at": row.get("ready_at")}


# ------------------------------------------------------------
# REQUESTING
# ------------------------------------------------------------

def request(course_id):
    """Queues every lesson of a course that is not READY for its current definition. Returns how many."""

    course = courses.get_course(course_id)
    if course is None:
        raise KeyError(course_id)
    with connect() as db:
        db.execute("INSERT OR IGNORE INTO course_prep (course_id, requested_at) VALUES (?, ?)", (course_id, now()))
    states = lesson_states(course_id)
    queued = 0
    for module_id, lesson, position in lessons_of(course):
        row = states[(module_id, lesson["id"])]
        key = (course_id, module_id, lesson["id"])
        if row["state"] in WORKING:
            with _lock:
                orphaned = key not in _pending
            if orphaned:
                # left in the middle by a process that stopped: queued again
                _write(*key, state=QUEUED, job_id=None)
                row = {**row, "state": QUEUED}
        if row["state"] in (READY, QUEUED, *WORKING):
            if row["state"] != READY:
                _enqueue(key)
            continue
        if row["state"] == FAILED and row.get("attempts", 0) >= MAX_ATTEMPTS:
            attempts = 0                       # asked again by an administrator: a fresh set of attempts
        else:
            attempts = row.get("attempts", 0) if row["state"] == FAILED else 0
        _write(course_id, module_id, lesson["id"], position=position, question=lesson["question"],
               version=version_of(course, lesson), state=QUEUED, attempts=attempts, error=None, job_id=None,
               result=None, slides=None, quiz=None, quiz_error=None, checks=None)
        _enqueue((course_id, module_id, lesson["id"]))
        queued += 1
    return queued


def resume():
    """Queues the jobs a restart interrupted (QUEUED and working records), in course order."""
    try:
        with connect() as db:
            rows = db.execute(f"SELECT course_id, module_id, lesson_id FROM prepared_lessons WHERE state IN "
                              f"({', '.join('?' for _ in (QUEUED, *WORKING))}) ORDER BY course_id, position",
                              (QUEUED, *WORKING)).fetchall()
            db.execute(f"UPDATE prepared_lessons SET state = ? WHERE state IN ({', '.join('?' for _ in WORKING)})",
                       (QUEUED, *WORKING))
    except Exception as error:  # noqa: BLE001 - never stops the server
        print("COURSE PREP: resume failed:", error)
        return 0
    for row in rows:
        _enqueue((row["course_id"], row["module_id"], row["lesson_id"]))
    return len(rows)


# ------------------------------------------------------------
# THE PUBLICATION CHECK
# ------------------------------------------------------------

def publishable(body, question):
    """(True, checks) when the lesson may be published, else (False, reason). See the header."""

    if not body or str(body.get("topic") or "").strip() != question.strip():
        return False, "the generated lesson is not an answer to the lesson's question"
    variants = body.get("variants") or {}
    missing = [lv for lv in ("beginner", "intermediate", "advanced")
               if (variants.get(lv) or {}).get("status") != "ready"]
    if missing:
        return False, f"levels not written: {', '.join(missing)}"
    checks = {}
    for level, variant in variants.items():
        generator = (variant.get("generator") or {}).get("backend")
        if generator in (None, "rules", "evidence"):
            return False, f"the {level} level was not written by the local model (offline fallback)"
        verification = variant.get("verification") or {}
        if not verification.get("available"):
            return False, f"the {level} level could not be verified"
        validation = (variant.get("reliability") or {}).get("validation") or {}
        verdict = validation.get("verdict")
        if verdict in ("misleading", "fabricated"):
            # every contradicted claim: the verifier's, and the code and maths checks' (a code
            # example that does not compile or run is one)
            bad = [c for c in (variant.get("claims") or {}).get("claims", []) if c.get("status") == "CONTRADICTED"]
            shown = "; ".join(f"“{c.get('text', '')[:90]}” ({str(c.get('reason') or '')[:160]})" for c in bad[:2])
            return False, (f"the verifier found the {level} level {verdict} after correction "
                           f"({len(bad)} contradicted claims, {len(variant.get('consistency') or [])} "
                           f"self-contradictions){': ' + shown if shown else ''}")
        published = variant.get("publication") or {}
        held = len(published.get("held_back") or [])
        if held > publication.COURSE_HELD_BACK_MAX:
            shown = "; ".join(f"“{h['sentence'][:120]}”" for h in published["held_back"][:3])
            return False, (f"the {level} level had {held} contradicted statements that could not be corrected "
                           f"(at most {publication.COURSE_HELD_BACK_MAX} may be held back from a course lesson): "
                           f"{shown}")
        counts = verification.get("counts") or {}
        correction = variant.get("correction") or {}
        checks[level] = {"verdict": verdict, "reliability_score": variant.get("reliability_score"),
                         "supported": counts.get("SUPPORTED", 0) + counts.get("LIKELY_SUPPORTED", 0),
                         "contradicted": counts.get("CONTRADICTED", 0),
                         "insufficient_evidence": counts.get("UNCERTAIN", 0) + counts.get("NOT_VERIFIED", 0),
                         "claims": sum(counts.values()),
                         "corrected": len(correction.get("edits") or []) if correction.get("applied") else 0,
                         "publication": published.get("status"), "held_back": held,
                         "sections_repaired": len(published.get("sections_repaired") or [])}
    return True, checks


# ------------------------------------------------------------
# THE WORKER
# ------------------------------------------------------------

def _enqueue(key):
    with _lock:
        if key in _pending:
            return
        _pending.add(key)
    if INLINE:
        try:
            prepare(*key)
        finally:
            with _lock:
                _pending.discard(key)
        return
    _queue.put(key)
    _start_worker()


def _start_worker():
    with _lock:
        if _worker["thread"] is None or not _worker["thread"].is_alive():
            _worker["thread"] = threading.Thread(target=_run, name="course-prep", daemon=True)
            _worker["thread"].start()


_paused = threading.Event()


def pause(paused=True):
    """Stops the worker from starting another lesson (the one running finishes); False resumes it."""
    if paused:
        _paused.set()
    else:
        _paused.clear()


def busy():
    """True while a lesson is being prepared in this process."""
    return bool(_stats.get("running"))


def _run():
    while True:
        while _paused.is_set():
            time.sleep(0.5)
        key = _queue.get()
        if _paused.is_set():
            _queue.put(key)                    # back in line for when preparation resumes
            continue
        _stats["running"] = 1
        try:
            prepare(*key)
        except Exception as error:  # noqa: BLE001 - one failed job never stops the worker
            print("COURSE PREP ERROR:", error)
        finally:
            _stats["running"] = 0
            with _lock:
                _pending.discard(key)


def _wait_until_idle(token):
    """A job starts only after nothing of higher priority has run for IDLE_S."""
    quiet_since = None
    while True:
        cancellation.check()
        if priority._blocked(priority.P4):
            quiet_since = None
        elif quiet_since is None:
            quiet_since = time.monotonic()
        elif time.monotonic() - quiet_since >= IDLE_S:
            return
        time.sleep(0.25 if not INLINE else 0)
        if INLINE and quiet_since is not None:
            return


def _later(key, seconds):
    if INLINE:
        return
    timer = threading.Timer(seconds, _enqueue, args=(key,))
    timer.daemon = True
    timer.start()


def prepare(course_id, module_id, lesson_id):
    """One job: one lesson, from writing to READY (see the header)."""

    key = (course_id, module_id, lesson_id)
    course = courses.get_course(course_id)
    with connect() as db:
        row = _row(db, course_id, module_id, lesson_id)
    if course is None or not row or row["state"] != QUEUED:
        return None
    lesson = next((l for m, l, _ in lessons_of(course) if m == module_id and l["id"] == lesson_id), None)
    if lesson is None:
        with connect() as db:                      # the lesson left the course
            db.execute("DELETE FROM prepared_lessons WHERE course_id = ? AND module_id = ? AND lesson_id = ?", key)
        return None
    version = version_of(course, lesson)
    job = uuid.uuid4().hex
    token = cancellation.CancelToken()
    cancellation.bind(token)
    priority.mark(token, priority.P4)
    started = time.monotonic()
    try:
        with identity.acting_as(OWNER):
            _wait_until_idle(token)
            _write(course_id, module_id, lesson_id, state=GENERATING, job_id=job, version=version,
                   question=lesson["question"])
            _stats["started"] += 1
            preferences = preferences_for(course)
            with _providers["preemptible"](token):
                generated = _providers["generate"](lesson["question"], preferences)
            if generated.get("cancelled"):
                raise cancellation.GenerationCancelled()
            body = {"status": "success", "topic": lesson["question"], "preferences": preferences, **generated}

            _finish(course_id, module_id, lesson_id, version, job, state=VERIFYING)
            ok, checks = publishable(body, lesson["question"])
            if not ok:
                raise _NotPublishable(checks)

            _finish(course_id, module_id, lesson_id, version, job, state=PREPARING_VISUALS)
            level = course["level"]
            text = quiz_engine.lesson_of(body, level)
            subject = ((body.get("understanding") or {}).get("subject")) or lesson["title"]
            try:
                deck = slides.build_deck(text, lesson["title"], lesson["objectives"], lesson["question"], subject,
                                         llm=_providers["llm"](), course_title=course["title"])
            except cancellation.GenerationCancelled:
                raise
            except Exception as error:  # noqa: BLE001 - a lesson without slides is still a lesson
                print("COURSE PREP: slides failed:", error)
                deck = None

            _finish(course_id, module_id, lesson_id, version, job, state=PREPARING_ASSESSMENTS)
            made, quiz_error = None, None
            try:
                made = quiz_engine.create({**body, "interaction_id": f"prep-{course_id}-{module_id}-{lesson_id}",
                                           "selected_level": level}, level, _providers["llm"](),
                                          _providers["nli"](), save=False, waiting=False)
            except cancellation.GenerationCancelled:
                raise
            except Exception as error:  # noqa: BLE001 - the learner's quiz is then prepared for them later
                quiz_error = str(error)[:500]

            stored = _finish(course_id, module_id, lesson_id, version, job, state=READY,
                             result=json.dumps(body, ensure_ascii=False),
                             slides=json.dumps(deck, ensure_ascii=False) if deck else None,
                             quiz=json.dumps(made, ensure_ascii=False) if made else None,
                             quiz_level=level if made else None, quiz_error=quiz_error,
                             checks=json.dumps(checks, ensure_ascii=False), error=None,
                             seconds=round(time.monotonic() - started, 1), ready_at=now())
            if stored:
                _stats["ready"] += 1
                _published_check(course_id)
            return stored
    except cancellation.GenerationCancelled:
        # a learner's question went first: tried again shortly, no attempt counted
        _stats["preempted"] += 1
        with connect() as db:
            db.execute("UPDATE prepared_lessons SET state = ?, job_id = NULL, updated_at = ? WHERE course_id = ? AND "
                       "module_id = ? AND lesson_id = ? AND job_id IS ?", (QUEUED, now(), *key, job))
        _later(key, PREEMPTED_AFTER_S)
        return None
    except Exception as error:  # noqa: BLE001 - _NotPublishable, or anything unexpected
        attempts = row["attempts"] + 1
        state = FAILED
        _finish(course_id, module_id, lesson_id, version, job, state=state, attempts=attempts,
                error=str(error)[:500], seconds=round(time.monotonic() - started, 1))
        _stats["failed"] += 1
        if attempts < MAX_ATTEMPTS:
            _write_if(course_id, module_id, lesson_id, job, state=QUEUED)
            _later(key, RETRY_AFTER_S)
            if INLINE:
                _enqueue_inline_retry(key)
        return None
    finally:
        priority.unmark(token)
        cancellation.bind(None)


class _NotPublishable(Exception):
    pass


def _write_if(course_id, module_id, lesson_id, job, **fields):
    fields["updated_at"] = now()
    with connect() as db:
        db.execute(f"UPDATE prepared_lessons SET {', '.join(f'{k} = ?' for k in fields)} WHERE course_id = ? AND "
                   "module_id = ? AND lesson_id = ? AND job_id = ? AND state = ?",
                   (*fields.values(), course_id, module_id, lesson_id, job, FAILED))


_inline_retries = []


def _enqueue_inline_retry(key):
    """Tests (INLINE): retries are run by run_inline_retries, not at once (no recursion)."""
    _inline_retries.append(key)


def run_inline_retries():
    while _inline_retries:
        prepare(*_inline_retries.pop(0))


def _published_check(course_id):
    state = course_state(course_id)
    if state["published"]:
        with connect() as db:
            db.execute("UPDATE course_prep SET published_at = COALESCE(published_at, ?), published_version = ? "
                       "WHERE course_id = ?", (now(), PREP_VERSION, course_id))


def overview():
    """Every course's preparation state, the queue and the worker (administrators)."""
    rows = []
    for course in courses.list_courses():
        rows.append({"id": course["id"], "title": course["title"], **course_state(course["id"])})
    with connect() as db:
        failed = [dict(r) for r in db.execute(
            "SELECT course_id, module_id, lesson_id, attempts, error, updated_at FROM prepared_lessons "
            "WHERE state = ? ORDER BY updated_at DESC LIMIT 20", (FAILED,))]
        timing = db.execute("SELECT COUNT(*) AS n, AVG(seconds) AS avg_s, MIN(seconds) AS min_s, MAX(seconds) "
                            "AS max_s FROM prepared_lessons WHERE state = ?", (READY,)).fetchone()
    with _lock:
        pending = len(_pending)
    return {"courses": rows, "queue": {"pending_jobs": pending,
                                       "worker_alive": bool(_worker["thread"] and _worker["thread"].is_alive())},
            "failed_lessons": failed, "stats": dict(_stats),
            "lesson_seconds": {"ready": timing["n"], "avg": round(timing["avg_s"], 1) if timing["avg_s"] else None,
                               "min": timing["min_s"], "max": timing["max_s"]}}
