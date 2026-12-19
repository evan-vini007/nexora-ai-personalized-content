# ============================================================
# NEXORA - WHO GOES FIRST AT THE LOCAL MODEL
# ============================================================
#
# Ollama answers one request at a time. An answer's intermediate and
# advanced levels are written in the background after the first level is
# shown (minutes with a small model); a quiz asked for meanwhile used to
# queue behind them and wait 1-3 minutes before its first call started.
#
#   foreground()   a learner is waiting for this work (a quiz): while any
#                  is running, background work waits before its next call
#   background     the generations marked as background (app.py marks an
#                  answer's later levels)
#   prep           quiz preparation (quiz_prep.py), the lowest priority: it
#                  also waits while any answer or lesson is being written
#                  (lesson()), with no limit, since no learner waits for it
#   wait_turn()    called before every model call: background work pauses
#                  here, between calls (never inside one), until no
#                  foreground work is left, or MAX_WAIT_S at most so it is
#                  never starved; a stopped generation stops waiting
#
# Nothing is cancelled: the levels go on where they paused.

import threading
import time
from contextlib import contextmanager

import cancellation

MAX_WAIT_S = 300
POLL_S = 0.2

_lock = threading.Lock()
_foreground = 0
_background = set()
_prep = set()          # quiz preparation (quiz_prep.py): the lowest priority
_lessons = 0           # answers / lessons being written (app.process_generation)


@contextmanager
def foreground():
    global _foreground
    with _lock:
        _foreground += 1
    try:
        yield
    finally:
        with _lock:
            _foreground -= 1


def mark_background(token):
    if token is not None:
        with _lock:
            _background.add(token)


def unmark_background(token):
    with _lock:
        _background.discard(token)


def busy():
    """True while foreground work is running."""
    return _foreground > 0


@contextmanager
def lesson():
    """An answer or lesson is being written: quiz preparation waits for it."""
    global _lessons
    with _lock:
        _lessons += 1
    try:
        yield
    finally:
        with _lock:
            _lessons -= 1


def mark_prep(token):
    if token is not None:
        with _lock:
            _prep.add(token)


def unmark_prep(token):
    with _lock:
        _prep.discard(token)


def wait_turn():
    """
    Background work waits here while foreground work runs, and quiz
    preparation also while any answer or lesson is written (see the
    header). Returns seconds waited.
    """

    token = cancellation.current()
    if token is None:
        return 0.0
    if token in _prep:
        blocked = lambda: _foreground > 0 or _lessons > 0      # noqa: E731
        limit = None                                             # it can always wait: nobody waits for it
    elif token in _background:
        blocked, limit = busy, MAX_WAIT_S
    else:
        return 0.0
    if not blocked():
        return 0.0
    started = time.monotonic()
    while blocked() and (limit is None or time.monotonic() - started < limit):
        cancellation.check()
        time.sleep(POLL_S)
    return round(time.monotonic() - started, 1)
