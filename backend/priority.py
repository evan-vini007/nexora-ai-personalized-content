# ============================================================
# NEXORA - WHO GOES FIRST AT THE LOCAL MODEL
# ============================================================
#
# Ollama answers one request at a time on this hardware (one model, a
# 4 GB GPU, OLLAMA_NUM_PARALLEL unset), so adding workers or parallel
# requests would only queue them inside Ollama. Instead every model call
# waits here for its turn, by priority:
#
#   P0  an answer a learner asked for (Ask AI, a lesson personalized on
#       request): app.process_generation, counted while it runs (lesson())
#   P1  a learner waiting for a quiz, an assessment or a content check
#       (foreground())
#   P2  an answer's later levels, written after the first one is shown
#       (mark_background)
#   P3  quiz preparation in advance (quiz_prep.py, mark_prep)
#   P4  course preparation before publication (course_prep.py)
#
# P0 and P1 never wait. A P2-P4 call waits, between calls (never inside
# one), while higher work is running:
#
#   P2  waits for P1
#   P3  waits for P0, P1 (and every answer's levels, which may still add
#       material to the quiz's answer)
#   P4  waits for all of the above, and for a quiz being prepared
#
# Aging: a call that has waited AGING_S[tier] goes anyway, one call at a
# time, so background work is never starved (a learner asking questions
# all day still gets their quizzes, more slowly). A stopped job stops
# waiting (cancellation.check).
#
# Metrics (metrics()): how many calls of each tier wait or run, how long
# they waited and ran, cancellations and failures.

import threading
import time
from collections import deque
from contextlib import contextmanager

import cancellation

P0, P1, P2, P3, P4 = range(5)
NAMES = {P0: "P0 interactive answer", P1: "P1 learner waiting", P2: "P2 answer levels",
         P3: "P3 quiz preparation", P4: "P4 course preparation"}
AGING_S = {P2: 300, P3: 900, P4: 1800}
MAX_WAIT_S = AGING_S[P2]            # kept for callers of the earlier name
POLL_S = 0.2

_lock = threading.Lock()
_foreground = 0                      # P1 work running
_lessons = 0                         # P0 answers being written (with their P2 levels)
_background = set()                  # P2 tokens
_prep = set()                        # P3 tokens
_tiers = {}                          # other tokens: token -> tier (P4)


# ------------------------------------------------------------
# MARKING WORK
# ------------------------------------------------------------

@contextmanager
def foreground():
    """P1: a learner is waiting for this work."""
    global _foreground
    with _lock:
        _foreground += 1
    try:
        yield
    finally:
        with _lock:
            _foreground -= 1


@contextmanager
def lesson():
    """P0: an answer or lesson a learner asked for is being written."""
    global _lessons
    with _lock:
        _lessons += 1
    try:
        yield
    finally:
        with _lock:
            _lessons -= 1


def mark_background(token):
    if token is not None:
        with _lock:
            _background.add(token)


def unmark_background(token):
    with _lock:
        _background.discard(token)


def mark_prep(token):
    if token is not None:
        with _lock:
            _prep.add(token)


def unmark_prep(token):
    with _lock:
        _prep.discard(token)


def mark(token, tier):
    """Any tier for a token (course preparation uses P4)."""
    if token is None:
        return
    if tier == P2:
        mark_background(token)
    elif tier == P3:
        mark_prep(token)
    else:
        with _lock:
            _tiers[token] = tier


def unmark(token):
    with _lock:
        _background.discard(token)
        _prep.discard(token)
        _tiers.pop(token, None)


def busy():
    """True while P1 work is running."""
    return _foreground > 0


def tier_of(token):
    if token is None:
        return None
    if token in _tiers:                  # an explicit tier wins (a P4 job is also marked P2 by app.py
        return _tiers[token]             # while it writes its later levels)
    if token in _prep:
        return P3
    if token in _background:
        return P2
    return None


def _blocked(tier):
    if tier == P2:
        return _foreground > 0
    if tier == P3:
        return _foreground > 0 or _lessons > 0
    if tier == P4:
        return _foreground > 0 or _lessons > 0 or bool(_prep)
    return False


# ------------------------------------------------------------
# WAITING
# ------------------------------------------------------------

_aged = threading.Lock()             # aged calls go one at a time
_local = threading.local()


def last_wait():
    """Seconds this thread's last model call waited for its turn."""
    return getattr(_local, "waited", 0.0)


def wait_turn():
    """
    Called before every model call (llm/ollama_backend.py). A P2-P4 call
    waits here while higher work runs (see the header); returns seconds
    waited.
    """

    _local.waited = 0.0
    token = cancellation.current()
    tier = tier_of(token)
    if tier is None or tier < P2:
        _count(tier if tier is not None else P0, "calls")
        return 0.0
    _count(tier, "calls")
    if not _blocked(tier):
        return 0.0
    started = time.monotonic()
    _gauge(tier, +1)
    try:
        while _blocked(tier):
            cancellation.check()
            limit = MAX_WAIT_S if tier == P2 else AGING_S[tier]      # P2: the earlier name, still honoured
            if time.monotonic() - started >= limit and _aged.acquire(blocking=False):
                # waited long enough: this one call goes now
                _count(tier, "aged")
                threading.Timer(1.0, _aged.release).start()
                break
            time.sleep(POLL_S)
    finally:
        _gauge(tier, -1)
    waited = time.monotonic() - started
    _local.waited = waited
    _record(tier, "waits", waited)
    return round(waited, 1)


# ------------------------------------------------------------
# METRICS
# ------------------------------------------------------------

_metrics_lock = threading.Lock()
_metrics = {}
RECENT = 200                         # durations kept per tier and kind


def _tier_metrics(tier):
    if tier not in _metrics:
        _metrics[tier] = {"calls": 0, "aged": 0, "waiting": 0, "cancelled": 0, "failed": 0,
                          "waits": deque(maxlen=RECENT), "durations": deque(maxlen=RECENT)}
    return _metrics[tier]


def _count(tier, name, amount=1):
    with _metrics_lock:
        _tier_metrics(tier)[name] += amount


def _gauge(tier, amount):
    _count(tier, "waiting", amount)


def _record(tier, kind, seconds):
    with _metrics_lock:
        _tier_metrics(tier)[kind].append(seconds)


def record_call(seconds, ok=True, cancelled=False):
    """The model call just made by this thread took `seconds` (llm/ollama_backend.py)."""
    tier = tier_of(cancellation.current())
    tier = P0 if tier is None else tier
    _record(tier, "durations", seconds)
    if cancelled:
        _count(tier, "cancelled")
    elif not ok:
        _count(tier, "failed")


_loads = deque(maxlen=RECENT)


def record_load(seconds):
    """Ollama's load_duration of a call: the time it spent loading the model (metrics)."""
    with _metrics_lock:
        _loads.append(seconds)


def _summary(values):
    values = sorted(values)
    if not values:
        return {"count": 0, "median_s": None, "p95_s": None, "max_s": None}
    return {"count": len(values), "median_s": round(values[len(values) // 2], 2),
            "p95_s": round(values[min(len(values) - 1, int(len(values) * 0.95))], 2),
            "max_s": round(values[-1], 2)}


def metrics():
    """Per tier: calls, calls waiting now, recent waits and call durations, aged, cancelled, failed."""
    with _metrics_lock:
        tiers = {}
        for tier in (P0, P1, P2, P3, P4):
            m = _tier_metrics(tier)
            tiers[f"P{tier}"] = {"name": NAMES[tier], "calls": m["calls"], "waiting_now": m["waiting"],
                                 "aged": m["aged"], "cancelled": m["cancelled"], "failed": m["failed"],
                                 "wait": _summary(m["waits"]), "call": _summary(m["durations"])}
    with _lock:
        running = {"P0_answers": _lessons, "P1_waiting_learners": _foreground, "P2_levels": len(_background),
                   "P3_quiz_jobs": len(_prep), "P4_course_jobs": sum(1 for t in _tiers.values() if t == P4)}
    with _metrics_lock:
        loads = list(_loads)
    cold = [s for s in loads if s >= 1.0]
    return {"tiers": tiers, "running": running, "aging_s": {f"P{k}": v for k, v in AGING_S.items()},
            "model_load": {**_summary(loads), "cold_loads": len(cold),
                           "cold_median_s": round(sorted(cold)[len(cold) // 2], 2) if cold else None}}


def reset_metrics():
    """Tests."""
    with _metrics_lock:
        _metrics.clear()
        _loads.clear()
