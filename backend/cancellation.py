# ============================================================
# NEXORA - STOPPING A GENERATION
# ============================================================
#
# A generation (all learning levels of one question) can be stopped by
# the reader (POST /generate/cancel) or by the browser going away (the
# stream is closed). Each generation has a CancelToken, bound to the
# thread that runs it; the pipeline calls check() at every point where
# stopping is safe:
#
#   - while the local model writes (each streamed token); leaving the
#     request also stops the generation inside Ollama
#   - at every pipeline stage, and between NLI batches
#   - before each queued learning level
#   - while waiting for an earlier generation to finish
#
# GenerationCancelled derives from BaseException, like
# asyncio.CancelledError, so the pipeline's "except Exception" handlers
# (which turn failures into fallbacks or "failed" levels) let it pass.

import threading
import uuid


class GenerationCancelled(BaseException):
    """The generation was stopped; not an error."""


class CancelToken:

    def __init__(self):
        self._event = threading.Event()

    def cancel(self):
        self._event.set()

    @property
    def cancelled(self):
        return self._event.is_set()

    def check(self):
        if self._event.is_set():
            raise GenerationCancelled()


_local = threading.local()


def current():
    """The token of the generation running in this thread, or None."""
    return getattr(_local, "token", None)


def bind(token):
    """Makes token the current one for this thread (None unbinds)."""
    _local.token = token


def check():
    """Raises GenerationCancelled if this thread's generation was stopped."""
    token = current()
    if token is not None:
        token.check()


# Running generations by job id, so a separate request can stop one.
_jobs = {}
_jobs_lock = threading.Lock()


def register(token):
    import identity
    job_id = uuid.uuid4().hex
    with _jobs_lock:
        _jobs[job_id] = (token, identity.current())     # only its learner may stop it
    return job_id


def release(job_id):
    with _jobs_lock:
        _jobs.pop(job_id, None)


def cancel(job_id):
    """Stops a running generation. False if it is not running (any more)."""
    import identity
    with _jobs_lock:
        job = _jobs.get(job_id)
    if job is None or job[1] != identity.current():
        return False
    job[0].cancel()
    return True
