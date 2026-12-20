# ============================================================
# NEXORA - QUIZZES PREPARED IN ADVANCE
# ============================================================
#
# A quiz is written and checked in the background as soon as an answer
# has enough verified material, so the learner never waits for one: the
# quiz button appears only when a checked quiz is ready, and opening it
# takes it from storage.
#
# One record per learner, answer and level (quiz_prep, in history.db):
#
#   NOT_ELIGIBLE  fewer than 5 distinct facts in the answer's ready levels
#   QUEUED        waiting for the worker
#   PREPARING     being written and checked (quiz.create, every check kept)
#   READY         a checked quiz is stored, for this content version
#   FAILED        the last attempt did not give 5 checked questions, or the
#                 model was unavailable; retried after RETRY_AFTER_S, at
#                 most MAX_ATTEMPTS times for one content version
#   STALE         the answer's material changed since the quiz was made;
#                 never served, prepared again
#   CLAIMED       the learner opened the prepared quiz; the next one (a new
#                 quiz on the same answer) is prepared at once
#
# The content version is a hash of the material the quiz is made from
# (quiz.material_of: the level read first, then the other ready levels).
# A finished job stores its quiz only if the record still has that hash and
# is still its job (compare-and-set), so an older job never overwrites a
# newer quiz. Records survive restarts; queued and interrupted jobs are
# queued again when the server starts (resume).
#
# One worker thread. Its model calls go after any answer being written and
# any learner waiting (priority.py), so preparation never delays a lesson.

import hashlib
import json
import queue
import threading
import time
import uuid
from contextlib import contextmanager

import cancellation
import config
import identity
import learning
import priority
import quiz as engine

NOT_ELIGIBLE, QUEUED, PREPARING, READY, FAILED, STALE, CLAIMED = (
    "NOT_ELIGIBLE", "QUEUED", "PREPARING", "READY", "FAILED", "STALE", "CLAIMED")
MAX_ATTEMPTS = 3
RETRY_AFTER_S = 30
# tests: a job runs at once on the calling thread (no worker, no retry timer),
# so a test's temporary databases are never touched after it ends
INLINE = False

SCHEMA = """
CREATE TABLE IF NOT EXISTS quiz_prep (
    owner TEXT NOT NULL, interaction_id TEXT NOT NULL, level TEXT NOT NULL,
    content_hash TEXT NOT NULL, state TEXT NOT NULL, quiz TEXT, facts INTEGER,
    attempts INTEGER NOT NULL DEFAULT 0, round INTEGER NOT NULL DEFAULT 0,
    job_id TEXT, error TEXT, updated_at TEXT NOT NULL, avoid TEXT,
    PRIMARY KEY (owner, interaction_id, level)
);
"""

_ready_paths = set()
_lock = threading.Lock()
_queue = queue.Queue()
_pending = set()                # keys queued or being prepared (no duplicate jobs)
_worker = {"thread": None}
_providers = {"llm": lambda: None, "nli": lambda: None, "load": None}


def configure(llm, nli, load):
    """llm(), nli(): the backends to write and check with; load(id): the saved answer (history.get)."""
    _providers.update(llm=llm, nli=nli, load=load)


@contextmanager
def connect():
    with learning._connect() as db:
        if config.HISTORY_PATH not in _ready_paths:
            db.executescript(SCHEMA)
            # avoid: the facts whose questions failed in the last attempt (added later)
            if "avoid" not in {row[1] for row in db.execute("PRAGMA table_info(quiz_prep)")}:
                db.execute("ALTER TABLE quiz_prep ADD COLUMN avoid TEXT")
            _ready_paths.add(config.HISTORY_PATH)
        yield db


def content_hash(interaction, level):
    parts = engine.material_of(interaction, level)
    material = "\n\n".join(text for _, text in parts)
    return hashlib.sha256(f"{level}\n{material}".encode("utf-8")).hexdigest()[:32], material


def facts_in(material):
    return len(engine.knowledge_targets(material))


def _row(owner, interaction_id, level):
    with connect() as db:
        row = db.execute("SELECT * FROM quiz_prep WHERE owner = ? AND interaction_id = ? AND level = ?",
                         (owner, interaction_id, level)).fetchone()
    return dict(row) if row else None


def _write(owner, interaction_id, level, **fields):
    fields["updated_at"] = learning.now()
    with connect() as db:
        exists = db.execute("SELECT 1 FROM quiz_prep WHERE owner = ? AND interaction_id = ? AND level = ?",
                            (owner, interaction_id, level)).fetchone()
        if exists:
            db.execute(f"UPDATE quiz_prep SET {', '.join(f'{k} = ?' for k in fields)} "
                       "WHERE owner = ? AND interaction_id = ? AND level = ?",
                       (*fields.values(), owner, interaction_id, level))
        else:
            fields.setdefault("state", QUEUED)
            fields.setdefault("content_hash", "")
            columns = ["owner", "interaction_id", "level", *fields]
            db.execute(f"INSERT INTO quiz_prep ({', '.join(columns)}) VALUES ({', '.join('?' for _ in columns)})",
                       (owner, interaction_id, level, *fields.values()))


def view(row):
    """The record as the page sees it (never the quiz itself)."""
    if not row:
        return {"state": NOT_ELIGIBLE, "facts": None, "retrying": False}
    retrying = row["state"] == FAILED and row["attempts"] < MAX_ATTEMPTS
    return {"state": row["state"], "facts": row["facts"], "attempts": row["attempts"], "retrying": retrying,
            "updated_at": row["updated_at"]}


# ------------------------------------------------------------
# WHAT THE ROUTES CALL
# ------------------------------------------------------------

def status(interaction, level, prepare=True):
    """
    The preparation state of this answer and level for the current learner;
    with prepare, a quiz is queued when the answer qualifies and none is
    ready, queued or being made for its current content.
    """

    owner = identity.current()
    interaction_id = interaction["interaction_id"]
    digest, material = content_hash(interaction, level)
    row = _row(owner, interaction_id, level)
    if row and row["content_hash"] != digest and row["state"] in (READY, QUEUED, PREPARING, FAILED):
        # the material changed: the old quiz (or job) is never served
        _write(owner, interaction_id, level, state=STALE, quiz=None)
        row = _row(owner, interaction_id, level)
    if prepare:
        row = _ensure(owner, interaction_id, level, digest, material, row)
    return view(row)


def _ensure(owner, interaction_id, level, digest, material, row):
    facts = facts_in(material)
    if facts < engine.MIN_QUESTIONS:
        if not row or row["state"] != NOT_ELIGIBLE or row["content_hash"] != digest:
            _write(owner, interaction_id, level, state=NOT_ELIGIBLE, content_hash=digest, facts=facts, quiz=None)
        return _row(owner, interaction_id, level)
    state = row["state"] if row else None
    if state in (READY, QUEUED, PREPARING) and row["content_hash"] == digest:
        if state != READY:
            _enqueue((owner, interaction_id, level))      # after a restart the queue is empty
        return row
    if state == FAILED and row["content_hash"] == digest:
        if row["attempts"] >= MAX_ATTEMPTS or time.time() - _when(row) < RETRY_AFTER_S:
            return row
    attempts = row["attempts"] if row and row["content_hash"] == digest and state == FAILED else 0
    _write(owner, interaction_id, level, state=QUEUED, content_hash=digest, facts=facts, quiz=None,
           attempts=attempts, error=None)
    _enqueue((owner, interaction_id, level))
    return _row(owner, interaction_id, level)


def _when(row):
    from datetime import datetime
    try:
        return datetime.fromisoformat(row["updated_at"]).timestamp()
    except (TypeError, ValueError):
        return 0.0


def claim(interaction, level):
    """
    The prepared quiz, stored as the learner's quiz (it now counts like any
    other), or None when none is ready for the answer's current content.
    The next quiz on the answer is prepared at once.
    """

    owner = identity.current()
    interaction_id = interaction["interaction_id"]
    digest, material = content_hash(interaction, level)
    with _lock:
        row = _row(owner, interaction_id, level)
        if not row or row["state"] != READY or row["content_hash"] != digest or not row["quiz"]:
            return None
        made = json.loads(row["quiz"])
        _write(owner, interaction_id, level, state=CLAIMED, quiz=None, round=row["round"] + 1)
    made["created_at"] = learning.now()
    learning.save_quiz(made)
    _ensure(owner, interaction_id, level, digest, material, _row(owner, interaction_id, level))
    return made


def seed(interaction, level, made):
    """
    A quiz prepared with a course lesson (course_prep.py) becomes the READY
    quiz of the learner's copy of that lesson: the same material, so the
    same content version; a fresh id, the learner's answer. Nothing is done
    when the copy already has a record or the material differs.
    """

    owner = identity.current()
    interaction_id = interaction["interaction_id"]
    digest, material = content_hash(interaction, level)
    if _row(owner, interaction_id, level) is not None or facts_in(material) < engine.MIN_QUESTIONS:
        return False
    if engine.lesson_of(interaction, level) and not made.get("questions"):
        return False
    copy = {**made, "id": uuid.uuid4().hex, "interaction_id": interaction_id, "created_at": learning.now()}
    _write(owner, interaction_id, level, state=READY, content_hash=digest, facts=facts_in(material),
           quiz=json.dumps(copy, ensure_ascii=False), attempts=0, error=None)
    return True


def resume():
    """Queues the jobs a restart interrupted (QUEUED and PREPARING records)."""
    try:
        with connect() as db:
            rows = db.execute("SELECT owner, interaction_id, level FROM quiz_prep WHERE state IN (?, ?)",
                              (QUEUED, PREPARING)).fetchall()
            db.execute("UPDATE quiz_prep SET state = ? WHERE state = ?", (QUEUED, PREPARING))
    except Exception as error:  # noqa: BLE001 - never stops the server
        print("QUIZ PREP: resume failed:", error)
        return 0
    for row in rows:
        _enqueue((row["owner"], row["interaction_id"], row["level"]))
    return len(rows)


# ------------------------------------------------------------
# THE WORKER
# ------------------------------------------------------------

def _enqueue(key):
    with _lock:
        if key in _pending:
            return
        _pending.add(key)
    if INLINE:
        before = _stamp(key)
        try:
            prepare(*key)
        finally:
            _done(key, before)
        return
    _queue.put(key)
    _start_worker()


def _start_worker():
    with _lock:
        if _worker["thread"] is None or not _worker["thread"].is_alive():
            _worker["thread"] = threading.Thread(target=_run, name="quiz-prep", daemon=True)
            _worker["thread"].start()


def _run():
    while True:
        key = _queue.get()
        before = _stamp(key)
        try:
            prepare(*key)
        except Exception as error:  # noqa: BLE001 - one failed job never stops the worker
            print("QUIZ PREP ERROR:", error)
        finally:
            _done(key, before)


def _stamp(key):
    try:
        row = _row(*key)
    except Exception:  # noqa: BLE001 - the database is gone (a test ended)
        return None
    return row["content_hash"] if row else None


def _done(key, before):
    """
    A job ended. Queued again for other material while it ran (so its own
    result was refused): it runs once more. A job that ended leaving its
    record as it was is not repeated (no loop on a persistent error).
    """
    with _lock:
        _pending.discard(key)
    try:
        row = _row(*key)
    except Exception:  # noqa: BLE001 - the database is gone (a test ended)
        return
    if row and row["state"] == QUEUED and row["content_hash"] != before:
        _enqueue(key)


def prepare(owner, interaction_id, level):
    """One job: writes and checks the quiz for the record's content version (compare-and-set)."""

    with identity.acting_as(owner):
        row = _row(owner, interaction_id, level)
        if not row or row["state"] != QUEUED:
            return None
        token = cancellation.CancelToken()
        cancellation.bind(token)
        priority.mark_prep(token)
        try:
            # after any answer being written: its later levels may still add material
            priority.wait_turn()
            row = _row(owner, interaction_id, level)
            if not row or row["state"] != QUEUED:
                return None
            interaction = _providers["load"](interaction_id) if _providers["load"] else None
            if not interaction:
                # the answer was deleted: nothing to prepare
                with connect() as db:
                    db.execute("DELETE FROM quiz_prep WHERE owner = ? AND interaction_id = ? AND level = ?",
                               (owner, interaction_id, level))
                return None
            # the material as it is now (it may have grown since the job was queued)
            digest, material = content_hash(interaction, level)
            facts = facts_in(material)
            if facts < engine.MIN_QUESTIONS:
                _write(owner, interaction_id, level, state=NOT_ELIGIBLE, content_hash=digest, facts=facts, quiz=None)
                return None
            attempts = row["attempts"] if digest == row["content_hash"] else 0
            # a retry asks first about other facts than the ones whose questions failed
            avoid = json.loads(row["avoid"] or "[]") if attempts else []
            job = uuid.uuid4().hex
            _write(owner, interaction_id, level, state=PREPARING, job_id=job, content_hash=digest, facts=facts,
                   attempts=attempts)
            started = time.monotonic()
            try:
                made = engine.create(interaction, level, _providers["llm"](), _providers["nli"](), save=False,
                                     avoid_facts=avoid, waiting=False)
            except Exception as error:  # noqa: BLE001 - QuizError, or anything unexpected: never left PREPARING
                failed = list(dict.fromkeys(avoid + list(getattr(error, "facts", []) or [])))
                _finish(owner, interaction_id, level, digest, job, state=FAILED, error=str(error)[:500],
                        attempts=attempts + 1, avoid=json.dumps(failed, ensure_ascii=False))
                if attempts + 1 < MAX_ATTEMPTS and not INLINE:
                    threading.Timer(RETRY_AFTER_S, _retry, args=(owner, interaction_id, level)).start()
                return None
        finally:
            priority.unmark_prep(token)
            cancellation.bind(None)
        made["prepared_in_s"] = round(time.monotonic() - started, 1)
        stored = _finish(owner, interaction_id, level, digest, job, state=READY,
                         quiz=json.dumps(made, ensure_ascii=False), error=None, avoid=None)
        return made if stored else None


def _finish(owner, interaction_id, level, digest, job, **fields):
    """Writes a job's outcome only if the record is still this job for this content (compare-and-set)."""
    fields["updated_at"] = learning.now()
    with connect() as db:
        done = db.execute(
            f"UPDATE quiz_prep SET {', '.join(f'{k} = ?' for k in fields)} "
            "WHERE owner = ? AND interaction_id = ? AND level = ? AND content_hash = ? AND job_id = ? AND state = ?",
            (*fields.values(), owner, interaction_id, level, digest, job, PREPARING)).rowcount
    return done == 1


def _retry(owner, interaction_id, level):
    """A failed job is tried again (bounded by MAX_ATTEMPTS), as its learner."""
    load = _providers["load"]
    with identity.acting_as(owner):
        interaction = load(interaction_id) if load else None
        if interaction:
            row = _row(owner, interaction_id, level)
            if row and row["state"] == FAILED:
                digest, material = content_hash(interaction, level)
                if row["content_hash"] == digest and row["attempts"] < MAX_ATTEMPTS:
                    _write(owner, interaction_id, level, state=QUEUED)
                    _enqueue((owner, interaction_id, level))


def wait_idle(timeout=60):
    """Tests: until no job is queued or running."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with _lock:
            if not _pending:
                return True
        time.sleep(0.05)
    return False
