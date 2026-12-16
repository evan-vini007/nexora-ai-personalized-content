# ============================================================
# NEXORA - ACCOUNTS, GUESTS AND SESSIONS
# ============================================================
#
# Anyone can learn as a guest: the first request of a browser gets a
# guest learner id (guest-<random>) in a signed, HttpOnly session cookie,
# so a guest's answers, quizzes and course progress persist in that
# browser. An account keeps them across browsers and devices.
#
#   sign up    username (unique, case-insensitive), display name, password
#              (at least 10 characters), hashed with scrypt (werkzeug); the
#              plaintext is never stored. Eight one-time recovery codes are
#              shown once and stored hashed (there is no e-mail server).
#   log in     a random session token; only its SHA-256 is stored, so the
#              database cannot be used to log in. Logging out deletes it;
#              changing the password ends every other session.
#   limits     five failed log-ins (or recovery attempts) per username per
#              15 minutes, and twenty per address; errors never say which
#              of username or password was wrong.
#   requests   a state-changing request from another origin is refused
#              (Origin check); the cookie is SameSite=Lax.
#
# Moving data into an account (import): a guest's data, and once for the
# whole installation the data saved before accounts existed ("local"),
# can be moved into an account after sign-up or log-in. Records are
# re-owned; course progress present in both is merged keeping the best
# state of each lesson; mastery is recomputed from the moved evidence,
# never copied. A merge that combines the same course twice asks for
# confirmation first. Nothing is moved without the learner asking.

import hashlib
import json
import os
import re
import secrets
import threading
import time
from collections import defaultdict, deque
from contextlib import contextmanager
from datetime import timedelta
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from flask import Blueprint, g, jsonify, request, session
from werkzeug.security import check_password_hash, generate_password_hash

import config
import history
import identity
import learner_store as store
import learning
import mastery

auth = Blueprint("auth", __name__, url_prefix="/api/v1/auth")

SESSION_DAYS = 30
RECOVERY_CODES = 8
MIN_PASSWORD = 10
MAX_PASSWORD = 200
USERNAME = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
AVATARS = ("green", "ink", "sky", "amber", "rose", "violet", "teal", "slate")
COMMON_PASSWORDS = {
    "password12", "password123", "1234567890", "12345678910", "qwertyuiop", "qwerty1234",
    "iloveyou12", "letmein123", "welcome123", "abcdefghij", "0987654321", "1111111111",
    "passw0rd12", "nexora1234", "admin12345",
}
FAILURE_WINDOW_S = 15 * 60
MAX_FAILURES_PER_NAME = 5
MAX_FAILURES_PER_ADDRESS = 20

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id TEXT PRIMARY KEY,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    display_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    avatar TEXT NOT NULL,
    timezone TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS auth_sessions (
    token_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    expires_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS auth_sessions_user ON auth_sessions (user_id);
CREATE TABLE IF NOT EXISTS recovery_codes (
    user_id TEXT NOT NULL,
    code_hash TEXT NOT NULL,
    used_at TEXT,
    PRIMARY KEY (user_id, code_hash)
);
CREATE TABLE IF NOT EXISTS legacy_claim (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    learner_id TEXT NOT NULL,
    claimed_at TEXT NOT NULL
);
"""

_ready = set()
_ready_lock = threading.Lock()
_failures = defaultdict(deque)
_failures_lock = threading.Lock()


class AuthError(Exception):
    def __init__(self, message, status=400, field=None):
        super().__init__(message)
        self.status = status
        self.field = field


@contextmanager
def connect():
    """A learner-store connection with the account tables in place."""

    with store.connect() as db:
        if config.LEARNERS_PATH not in _ready:
            with _ready_lock:
                db.executescript(SCHEMA)
                _ready.add(config.LEARNERS_PATH)
        yield db


def now():
    return store.now()


def _hash_token(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def learner_of(user_id):
    return f"user-{user_id}"


# ------------------------------------------------------------
# THE SECRET KEY AND THE COOKIE
# ------------------------------------------------------------

def secret_key():
    """NEXORA_SECRET_KEY, else a random key kept in data/secret.key (created once)."""

    key = os.environ.get("NEXORA_SECRET_KEY")
    if key:
        return key
    path = os.environ.get("NEXORA_SECRET_KEY_FILE", os.path.join(config.ROOT_DIR, "data", "secret.key"))
    try:
        with open(path, encoding="utf-8") as handle:
            key = handle.read().strip()
    except OSError:
        key = ""
    if len(key) < 32:
        key = secrets.token_hex(32)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(key)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    return key


def init_app(app):
    app.secret_key = secret_key()
    app.config.update(
        SESSION_COOKIE_NAME="nexora_session",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("NEXORA_HTTPS") == "1",
        PERMANENT_SESSION_LIFETIME=timedelta(days=SESSION_DAYS),
    )
    app.before_request(_before_request)
    app.teardown_request(_teardown_request)
    app.register_blueprint(auth)


UNSAFE = ("POST", "PUT", "PATCH", "DELETE")


def _before_request():
    if request.path.startswith("/static/"):
        return None
    # a state-changing request from another site that carries this site's
    # session cookie is refused (the public API without the cookie stays open)
    if request.method in UNSAFE and request.cookies.get("nexora_session"):
        origin = request.headers.get("Origin")
        if origin and urlparse(origin).netloc != request.host:
            return jsonify({"error": "Requests from other sites are not accepted."}), 403
    g.user = _session_user()
    if g.user:
        learner = learner_of(g.user["user_id"])
    else:
        guest = session.get("guest")
        if not (isinstance(guest, str) and re.fullmatch(r"guest-[0-9a-f]{32}", guest)):
            guest = f"guest-{secrets.token_hex(16)}"
            session["guest"] = guest
            session.permanent = True
        learner = guest
    g.identity_token = identity.set_current(learner)
    return None


def _teardown_request(exc):
    token = g.pop("identity_token", None)
    if token is not None:
        identity.reset(token)


def _session_user():
    token = session.get("auth")
    if not isinstance(token, str):
        return None
    with connect() as db:
        row = db.execute("SELECT u.* FROM auth_sessions s JOIN users u USING (user_id) "
                         "WHERE s.token_hash = ? AND s.expires_at > ?", (_hash_token(token), time.time())).fetchone()
        if row is None:
            session.pop("auth", None)
            return None
        db.execute("UPDATE auth_sessions SET last_seen = ? WHERE token_hash = ?", (now(), _hash_token(token)))
    return dict(row)


def _start_session(user_id):
    token = secrets.token_urlsafe(32)
    with connect() as db:
        db.execute("INSERT INTO auth_sessions (token_hash, user_id, created_at, last_seen, expires_at) "
                   "VALUES (?, ?, ?, ?, ?)", (_hash_token(token), user_id, now(), now(),
                                              time.time() + SESSION_DAYS * 86400))
    session["auth"] = token
    session.permanent = True


# ------------------------------------------------------------
# VALIDATION AND RATE LIMITS
# ------------------------------------------------------------

def _check_password(password, username=""):
    if not isinstance(password, str) or len(password) < MIN_PASSWORD:
        raise AuthError(f"Use a password of at least {MIN_PASSWORD} characters.", field="password")
    if len(password) > MAX_PASSWORD:
        raise AuthError("That password is too long.", field="password")
    if len(set(password)) < 4 or password.lower() in COMMON_PASSWORDS or password.lower() == username.lower():
        raise AuthError("That password is too easy to guess. Try a longer phrase.", field="password")


def _clean_name(value):
    name = re.sub(r"[\x00-\x1f\x7f]", "", str(value or "")).strip()
    name = re.sub(r"\s+", " ", name)
    if not 1 <= len(name) <= 60:
        raise AuthError("Enter a display name of 1 to 60 characters.", field="display_name")
    return name


def _check_timezone(value):
    if value in (None, ""):
        return None
    try:
        ZoneInfo(str(value))
    except Exception:  # noqa: BLE001 - any unknown zone
        raise AuthError("Unknown time zone.", field="timezone") from None
    return str(value)


def _address():
    return request.remote_addr or "unknown"


def _too_many(username):
    cutoff = time.time() - FAILURE_WINDOW_S
    with _failures_lock:
        for key, limit in ((("name", username.lower()), MAX_FAILURES_PER_NAME),
                           (("addr", _address()), MAX_FAILURES_PER_ADDRESS)):
            times = _failures[key]
            while times and times[0] < cutoff:
                times.popleft()
            if len(times) >= limit:
                return True
    return False


def _failed(username):
    with _failures_lock:
        _failures[("name", username.lower())].append(time.time())
        _failures[("addr", _address())].append(time.time())


def _succeeded(username):
    with _failures_lock:
        _failures.pop(("name", username.lower()), None)


def _new_recovery_codes(db, user_id):
    db.execute("DELETE FROM recovery_codes WHERE user_id = ?", (user_id,))
    codes = []
    for _ in range(RECOVERY_CODES):
        code = "-".join(secrets.token_hex(2) for _ in range(3))           # e.g. 3f9a-0c41-b7e2
        db.execute("INSERT INTO recovery_codes (user_id, code_hash) VALUES (?, ?)", (user_id, _hash_token(code)))
        codes.append(code)
    return codes


def public_user(user):
    return {"username": user["username"], "display_name": user["display_name"], "avatar": user["avatar"],
            "timezone": user["timezone"], "created_at": user["created_at"]}


# ------------------------------------------------------------
# DATA THAT CAN MOVE INTO AN ACCOUNT
# ------------------------------------------------------------

def _legacy_claimed():
    with connect() as db:
        row = db.execute("SELECT * FROM legacy_claim WHERE id = 1").fetchone()
    return dict(row) if row else None


def data_summary(learner):
    """What a learner has saved: counts only."""

    with history._connect() as h:
        answers = h.execute("SELECT COUNT(*) FROM interactions WHERE owner = ?", (learner,)).fetchone()[0]
    with learning._connect() as l:
        quizzes = l.execute("SELECT COUNT(*) FROM quiz_attempts WHERE owner = ?", (learner,)).fetchone()[0]
    with store.connect() as db:
        courses = db.execute("SELECT COUNT(*) FROM enrollments WHERE learner_id = ?", (learner,)).fetchone()[0]
        lessons = db.execute("SELECT COUNT(*) FROM lesson_progress WHERE learner_id = ? AND status = 'completed'",
                             (learner,)).fetchone()[0]
        paths = db.execute("SELECT COUNT(*) FROM learning_paths WHERE student_id = ?", (learner,)).fetchone()[0]
        scores = db.execute("SELECT COUNT(*) FROM assessments WHERE student_id = ?", (learner,)).fetchone()[0]
        scores += db.execute("SELECT COUNT(*) FROM course_assessment_attempts WHERE learner_id = ?",
                             (learner,)).fetchone()[0]
        activity = db.execute("SELECT COUNT(*) FROM engagement WHERE student_id = ?", (learner,)).fetchone()[0]
    return {"answers": answers, "quizzes": quizzes, "courses": courses, "lessons_completed": lessons,
            "learning_paths": paths, "assessments": scores,
            "has_data": bool(answers or quizzes or courses or paths or scores or activity)}


def import_sources(user_learner):
    """{source: {learner, summary, conflicts}} the account may import now."""

    found = {}
    guest = session.get("guest")
    if isinstance(guest, str) and guest.startswith("guest-"):
        found["guest"] = guest
    if _legacy_claimed() is None:
        found["local"] = config.LOCAL_STUDENT_ID
    sources = {}
    for name, learner in found.items():
        summary = data_summary(learner)
        if summary["has_data"]:
            sources[name] = {"summary": summary, "conflicts": _course_conflicts(learner, user_learner)}
    return sources


def _course_conflicts(src, dst):
    with store.connect() as db:
        rows = db.execute("SELECT a.course_id FROM enrollments a JOIN enrollments b ON a.course_id = b.course_id "
                          "WHERE a.learner_id = ? AND b.learner_id = ?", (src, dst)).fetchall()
    return [r[0] for r in rows]


def merge(src, dst):
    """
    Moves every record of learner src to learner dst (see the header).
    Returns what moved.
    """

    moved = data_summary(src)
    with history._connect() as h:
        h.execute("UPDATE interactions SET owner = ? WHERE owner = ?", (dst, src))
    with learning._connect() as l:
        for table in ("study_events", "quizzes", "quiz_attempts"):
            l.execute(f"UPDATE {table} SET owner = ? WHERE owner = ?", (dst, src))
    with store.connect() as db:
        for table in ("assessments", "engagement", "recommendation_log"):
            db.execute(f"UPDATE {table} SET student_id = ? WHERE student_id = ?", (dst, src))
        db.execute("UPDATE learning_paths SET student_id = ? WHERE student_id = ?", (dst, src))
        db.execute("UPDATE course_assessment_attempts SET learner_id = ? WHERE learner_id = ?", (dst, src))
        db.execute("UPDATE course_assessments SET learner_id = ? WHERE learner_id = ?", (dst, src))
        # what was recommended before (kept once when both learners saw it)
        db.execute("INSERT OR IGNORE INTO recommendations_shown SELECT ?, rec_key, shown, first_shown, last_shown "
                   "FROM recommendations_shown WHERE learner_id = ?", (dst, src))
        db.execute("DELETE FROM recommendations_shown WHERE learner_id = ?", (src,))

        # enrollments: the earlier enrollment date; completion is re-derived
        for row in db.execute("SELECT * FROM enrollments WHERE learner_id = ?", (src,)).fetchall():
            mine = db.execute("SELECT * FROM enrollments WHERE learner_id = ? AND course_id = ?",
                              (dst, row["course_id"])).fetchone()
            if mine is None:
                db.execute("UPDATE enrollments SET learner_id = ? WHERE learner_id = ? AND course_id = ?",
                           (dst, src, row["course_id"]))
            else:
                db.execute("UPDATE enrollments SET enrolled_at = MIN(enrolled_at, ?) WHERE learner_id = ? "
                           "AND course_id = ?", (row["enrolled_at"], dst, row["course_id"]))
                db.execute("DELETE FROM enrollments WHERE learner_id = ? AND course_id = ?", (src, row["course_id"]))

        # lessons: completed beats started; the earlier completion is kept
        for row in db.execute("SELECT * FROM lesson_progress WHERE learner_id = ?", (src,)).fetchall():
            key = (row["course_id"], row["module_id"], row["lesson_id"])
            mine = db.execute("SELECT * FROM lesson_progress WHERE learner_id = ? AND course_id = ? AND module_id = ? "
                              "AND lesson_id = ?", (dst, *key)).fetchone()
            if mine is None:
                db.execute("UPDATE lesson_progress SET learner_id = ? WHERE learner_id = ? AND course_id = ? "
                           "AND module_id = ? AND lesson_id = ?", (dst, src, *key))
                continue
            better = (row["status"] == "completed" and (mine["status"] != "completed"
                                                         or row["completed_at"] < mine["completed_at"]))
            if better:
                db.execute("UPDATE lesson_progress SET status = ?, interaction_id = ?, started_at = MIN(started_at, ?), "
                           "completed_at = ? WHERE learner_id = ? AND course_id = ? AND module_id = ? AND lesson_id = ?",
                           (row["status"], row["interaction_id"], row["started_at"], row["completed_at"], dst, *key))
            db.execute("DELETE FROM lesson_progress WHERE learner_id = ? AND course_id = ? AND module_id = ? "
                       "AND lesson_id = ?", (src, *key))

        # the learner profile row: kept for dst if it has one
        if db.execute("SELECT 1 FROM students WHERE student_id = ?", (dst,)).fetchone():
            db.execute("DELETE FROM students WHERE student_id = ?", (src,))
        else:
            db.execute("UPDATE students SET student_id = ? WHERE student_id = ?", (dst, src))
        db.execute("DELETE FROM mastery WHERE student_id = ?", (src,))
        enrolled = [r[0] for r in db.execute("SELECT course_id FROM enrollments WHERE learner_id = ?", (dst,))]
    mastery.refresh(dst)                      # from the moved evidence, never copied
    import achievements
    achievements.move(src, dst)               # activity days and badges; re-synced from records on read
    import progress
    for course_id in enrolled:
        progress._update_completion(dst, course_id)
    return moved


# ------------------------------------------------------------
# ROUTES
# ------------------------------------------------------------

@auth.errorhandler(AuthError)
def auth_error(exc):
    return jsonify({"error": str(exc), "field": exc.field}), exc.status


def _body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise AuthError("The request body must be a JSON object.")
    return data


def _require_user():
    if not getattr(g, "user", None):
        raise AuthError("Log in first.", 401)
    return g.user


def me_payload():
    user = getattr(g, "user", None)
    learner = identity.current()
    payload = {"authenticated": bool(user), "kind": identity.kind(learner),
               "user": public_user(user) if user else None}
    if user:
        payload["import"] = import_sources(learner)
    else:
        payload["guest_has_data"] = data_summary(learner)["has_data"]
    return payload


@auth.route("/me", methods=["GET"])
def me():
    return jsonify(me_payload())


@auth.route("/signup", methods=["POST"])
def signup():
    data = _body()
    username = str(data.get("username") or "").strip()
    if not USERNAME.match(username):
        raise AuthError("Choose a username of 3 to 32 letters, digits, dots, dashes or underscores.", field="username")
    display_name = _clean_name(data.get("display_name") or username)
    password = data.get("password")
    _check_password(password, username)
    timezone_ = _check_timezone(data.get("timezone"))
    user_id = secrets.token_hex(12)
    with connect() as db:
        if db.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone():
            raise AuthError("That username is taken.", 409, field="username")
        db.execute("INSERT INTO users (user_id, username, display_name, password_hash, avatar, timezone, "
                   "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                   (user_id, username, display_name, generate_password_hash(password), AVATARS[0], timezone_,
                    now(), now()))
        codes = _new_recovery_codes(db, user_id)
    _start_session(user_id)
    g.user = _session_user()
    identity.set_current(learner_of(user_id))
    return jsonify({**me_payload(), "recovery_codes": codes}), 201


@auth.route("/login", methods=["POST"])
def login():
    data = _body()
    username = str(data.get("username") or "").strip()
    password = data.get("password") or ""
    if _too_many(username):
        raise AuthError("Too many attempts. Wait 15 minutes and try again.", 429)
    with connect() as db:
        user = db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    # the same work and the same answer whether or not the username exists
    valid = check_password_hash(user["password_hash"] if user else _DUMMY_HASH, str(password))
    if not (user and valid):
        _failed(username)
        raise AuthError("The username or password is not right.", 401)
    _succeeded(username)
    _start_session(user["user_id"])
    g.user = dict(user)
    identity.set_current(learner_of(user["user_id"]))
    return jsonify(me_payload())


_DUMMY_HASH = generate_password_hash(secrets.token_hex(16))


@auth.route("/logout", methods=["POST"])
def logout():
    token = session.pop("auth", None)
    if isinstance(token, str):
        with connect() as db:
            db.execute("DELETE FROM auth_sessions WHERE token_hash = ?", (_hash_token(token),))
    return jsonify({"authenticated": False})


@auth.route("/password", methods=["POST"])
def change_password():
    user = _require_user()
    data = _body()
    if not check_password_hash(user["password_hash"], str(data.get("current_password") or "")):
        raise AuthError("The current password is not right.", 401, field="current_password")
    _check_password(data.get("new_password"), user["username"])
    with connect() as db:
        db.execute("UPDATE users SET password_hash = ?, updated_at = ? WHERE user_id = ?",
                   (generate_password_hash(data["new_password"]), now(), user["user_id"]))
        db.execute("DELETE FROM auth_sessions WHERE user_id = ? AND token_hash != ?",
                   (user["user_id"], _hash_token(session.get("auth", ""))))
    return jsonify({"changed": True})


@auth.route("/recover", methods=["POST"])
def recover():
    data = _body()
    username = str(data.get("username") or "").strip()
    code = str(data.get("recovery_code") or "").strip().lower()
    if _too_many(username):
        raise AuthError("Too many attempts. Wait 15 minutes and try again.", 429)
    with connect() as db:
        user = db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        valid = user is not None and db.execute(
            "SELECT 1 FROM recovery_codes WHERE user_id = ? AND code_hash = ? AND used_at IS NULL",
            (user["user_id"], _hash_token(code))).fetchone() is not None
    if not valid:
        _failed(username)
        raise AuthError("That username and recovery code do not match.", 401)
    _check_password(data.get("new_password"), username)
    with connect() as db:
        # checked and spent in one statement: two requests with the same code cannot both succeed
        spent = db.execute("UPDATE recovery_codes SET used_at = ? WHERE user_id = ? AND code_hash = ? "
                           "AND used_at IS NULL", (now(), user["user_id"], _hash_token(code))).rowcount
        if spent != 1:
            raise AuthError("That username and recovery code do not match.", 401)
        db.execute("UPDATE users SET password_hash = ?, updated_at = ? WHERE user_id = ?",
                   (generate_password_hash(data["new_password"]), now(), user["user_id"]))
        db.execute("DELETE FROM auth_sessions WHERE user_id = ?", (user["user_id"],))
        left = db.execute("SELECT COUNT(*) FROM recovery_codes WHERE user_id = ? AND used_at IS NULL",
                          (user["user_id"],)).fetchone()[0]
    _succeeded(username)
    _start_session(user["user_id"])
    g.user = _session_user()
    identity.set_current(learner_of(user["user_id"]))
    return jsonify({**me_payload(), "recovery_codes_left": left})


@auth.route("/recovery-codes", methods=["POST"])
def new_recovery_codes():
    user = _require_user()
    data = _body()
    if not check_password_hash(user["password_hash"], str(data.get("password") or "")):
        raise AuthError("The password is not right.", 401, field="password")
    with connect() as db:
        codes = _new_recovery_codes(db, user["user_id"])
    return jsonify({"recovery_codes": codes})


@auth.route("/profile", methods=["PUT"])
def update_profile():
    user = _require_user()
    data = _body()
    fields = {}
    if "display_name" in data:
        fields["display_name"] = _clean_name(data["display_name"])
    if "avatar" in data:
        if data["avatar"] not in AVATARS:
            raise AuthError("Unknown avatar.", field="avatar")
        fields["avatar"] = data["avatar"]
    if "timezone" in data:
        fields["timezone"] = _check_timezone(data["timezone"])
    if fields:
        with connect() as db:
            db.execute(f"UPDATE users SET {', '.join(f'{k} = ?' for k in fields)}, updated_at = ? WHERE user_id = ?",
                       (*fields.values(), now(), user["user_id"]))
        g.user = {**user, **fields}
    return jsonify(me_payload())


@auth.route("/import", methods=["GET"])
def import_preview():
    _require_user()
    return jsonify({"sources": import_sources(identity.current())})


@auth.route("/import", methods=["POST"])
def import_data():
    user = _require_user()
    data = _body()
    wanted = data.get("sources") or []
    if not isinstance(wanted, list) or not set(wanted) <= {"guest", "local"} or not wanted:
        raise AuthError("Choose what to import: guest, local or both.")
    me_ = identity.current()
    available = import_sources(me_)
    missing = [s for s in wanted if s not in available]
    if missing:
        raise AuthError(f"Nothing to import from: {', '.join(missing)}.", 409)
    conflicts = sorted({c for s in wanted for c in available[s]["conflicts"]})
    if conflicts and data.get("confirm") is not True:
        return jsonify({"needs_confirmation": True, "conflicts": conflicts,
                        "message": "Some courses are in both: their progress will be combined, keeping the best "
                                   "result of each lesson."}), 409
    moved = {}
    for source in wanted:
        src = session.get("guest") if source == "guest" else config.LOCAL_STUDENT_ID
        if source == "local":
            with connect() as db:
                db.execute("INSERT INTO legacy_claim (id, learner_id, claimed_at) VALUES (1, ?, ?)", (me_, now()))
        moved[source] = merge(src, me_)
    return jsonify({"imported": moved, **me_payload()})
