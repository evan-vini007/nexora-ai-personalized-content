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


def wait_turn():
    """Background work waits here while foreground work runs (see the header). Returns seconds waited."""

    token = cancellation.current()
    if token is None or token not in _background or not busy():
        return 0.0
    started = time.monotonic()
    while busy() and time.monotonic() - started < MAX_WAIT_S:
        cancellation.check()
        time.sleep(POLL_S)
    return round(time.monotonic() - started, 1)
