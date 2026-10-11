# ============================================================
# NEXORA - WHO IS LEARNING
# ============================================================
#
# Every record a learner creates (answers, quizzes, study events, paths,
# course progress, assessments) is stored under a learner id:
#
#   user-<id>       a registered account          (backend/accounts.py)
#   guest-<random>  a guest browser session       (signed session cookie)
#   local-learner   the data saved on this computer before accounts
#                   existed (config.LOCAL_STUDENT_ID); no request acts as
#                   it - an account can claim it once (accounts.py)
#
# The id of the request being served is held in a context variable, set
# by accounts.py before each request. Code outside a request (command-line
# tools, tests) sees the local learner, as before accounts existed. Work
# started on a background thread must carry the context with it
# (start_thread), so a generation finishing after the request returned is
# still saved to the right learner.

import contextvars
import threading
from contextlib import contextmanager

import config

_current = contextvars.ContextVar("nexora_learner", default=None)



def current():
    """The learner id of the request being served (the local learner outside a request)."""
    return _current.get() or config.LOCAL_STUDENT_ID


def set_current(learner_id):
    return _current.set(learner_id)


def reset(token):
    _current.reset(token)


@contextmanager
def acting_as(learner_id):
    """Runs a block as a given learner (tests, data migration)."""

    token = _current.set(learner_id)
    try:
        yield
    finally:
        _current.reset(token)


def start_thread(target, name=None):
    """A daemon thread that runs as the learner (and in the context) of its caller."""

    context = contextvars.copy_context()
    thread = threading.Thread(target=lambda: context.run(target), name=name, daemon=True)
    thread.start()
    return thread


def is_account_learner(learner_id):
    """Ids that belong to people using the app (never readable by anyone else)."""

    learner_id = str(learner_id or "")
    return (learner_id.startswith("user-") or learner_id.startswith("guest-")
            or learner_id == config.LOCAL_STUDENT_ID)


def kind(learner_id=None):
    learner_id = learner_id or current()
    if learner_id.startswith("user-"):
        return "user"
    if learner_id.startswith("guest-"):
        return "guest"
    return "local"


# ------------------------------------------------------------
# OWNER COLUMNS (history.db)
# ------------------------------------------------------------
# Tables created before accounts had no owner: the column is added once,
# and existing rows belong to the local learner (claimable, never shown to
# a guest or another account).

_owned = set()
_owned_lock = threading.Lock()


def ensure_owner_column(connection, path, tables):
    key = (path, tuple(tables))
    if key in _owned:
        return
    with _owned_lock:
        for table in tables:
            columns = {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}
            if "owner" not in columns:
                connection.execute(f"ALTER TABLE {table} ADD COLUMN owner TEXT")
                connection.execute(f"UPDATE {table} SET owner = ? WHERE owner IS NULL", (config.LOCAL_STUDENT_ID,))
            connection.execute(f"CREATE INDEX IF NOT EXISTS {table}_owner ON {table} (owner)")
        connection.commit()
        _owned.add(key)
