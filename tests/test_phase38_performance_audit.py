"""Stabilisation audit, Phase 7 (performance): answers are written one at
a time, so one learner or one address must not queue unlimited work in
front of everyone else.
"""

import pytest

import app as app_module
import cancellation
import config
import identity


@pytest.fixture(autouse=True)
def no_jobs():
    with cancellation._jobs_lock:
        saved = dict(cancellation._jobs)
        cancellation._jobs.clear()
    yield
    with cancellation._jobs_lock:
        cancellation._jobs.clear()
        cancellation._jobs.update(saved)


def test_a_learner_has_at_most_the_allowed_jobs():
    with identity.acting_as("guest-" + "a" * 32):
        first = cancellation.register(cancellation.CancelToken(), "1.2.3.4", per_learner=2)
        cancellation.register(cancellation.CancelToken(), "1.2.3.4", per_learner=2)
        with pytest.raises(cancellation.TooManyJobs):
            cancellation.register(cancellation.CancelToken(), "1.2.3.4", per_learner=2)
        cancellation.release(first)                     # a finished job frees its place
        cancellation.register(cancellation.CancelToken(), "1.2.3.4", per_learner=2)
    with identity.acting_as("guest-" + "b" * 32):      # another learner is not affected
        cancellation.register(cancellation.CancelToken(), "5.6.7.8", per_learner=2)


def test_new_guests_from_one_address_share_its_limit():
    for n in range(3):
        with identity.acting_as(f"guest-{n:032x}"):
            cancellation.register(cancellation.CancelToken(), "1.2.3.4", per_learner=2, per_address=3)
    with identity.acting_as("guest-" + "f" * 32):
        with pytest.raises(cancellation.TooManyJobs):
            cancellation.register(cancellation.CancelToken(), "1.2.3.4", per_learner=2, per_address=3)
        cancellation.register(cancellation.CancelToken(), "9.9.9.9", per_learner=2, per_address=3)


def test_no_limit_when_switched_off():
    with identity.acting_as("guest-" + "c" * 32):
        for _ in range(10):
            cancellation.register(cancellation.CancelToken(), "1.2.3.4")


@pytest.mark.parametrize("route", ["/generate/stream", "/generate", "/adapt"])
def test_the_routes_answer_429_beyond_the_limit(route, monkeypatch):
    monkeypatch.setattr(config, "MAX_JOBS_PER_LEARNER", 1)
    client = app_module.app.test_client()
    with identity.acting_as(config.LOCAL_STUDENT_ID):
        cancellation.register(cancellation.CancelToken(), "elsewhere")       # one already running
    body = {"topic": "What is inheritance in Java?", "level": "beginner", "style": "simple"}
    if route == "/adapt":
        body["adaptation"] = "simpler"
    reply = client.post(route, json=body)
    assert reply.status_code == 429
    assert "Wait" in reply.get_json()["message"]
