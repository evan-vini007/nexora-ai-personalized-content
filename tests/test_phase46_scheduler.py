"""Central scheduling at the local model (backend/priority.py): five tiers,
lower ones wait between calls for higher ones, aging so nothing starves,
course jobs stopped by a learner's question, and measured metrics.
"""

import threading
import time

import pytest

import app as app_module
import cancellation
import priority


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(priority, "POLL_S", 0.01)
    priority.reset_metrics()
    yield
    priority.reset_metrics()


def call_as(tier, results, key, before=None):
    """A model call of this tier on its own thread: records how long it waited."""
    token = cancellation.CancelToken()

    def run():
        cancellation.bind(token)
        priority.mark(token, tier)
        try:
            if before:
                before()
            results[key] = priority.wait_turn()
        except cancellation.GenerationCancelled:
            results[key] = "cancelled"
        finally:
            priority.unmark(token)
            cancellation.bind(None)
    thread = threading.Thread(target=run)
    thread.start()
    return thread, token


def test_interactive_calls_never_wait():
    with priority.lesson(), priority.foreground():
        assert priority.wait_turn() == 0.0            # no tier: a learner's own request


@pytest.mark.parametrize("tier, blocker", [
    (priority.P2, "foreground"), (priority.P3, "lesson"), (priority.P3, "foreground"),
    (priority.P4, "lesson"), (priority.P4, "foreground"),
])
def test_lower_tiers_wait_for_higher_work(tier, blocker):
    results = {}
    context = priority.lesson() if blocker == "lesson" else priority.foreground()
    with context:
        thread, _ = call_as(tier, results, "w")
        time.sleep(0.3)
        assert "w" not in results                       # still waiting
    thread.join(5)
    assert results["w"] >= 0.25


def test_answer_levels_do_not_wait_for_another_answer():
    results = {}
    with priority.lesson():
        thread, _ = call_as(priority.P2, results, "levels")
        thread.join(5)
    assert results["levels"] == 0.0


def test_course_preparation_waits_for_a_quiz_being_prepared():
    results = {}
    quiz_token = cancellation.CancelToken()
    priority.mark(quiz_token, priority.P3)
    try:
        thread, _ = call_as(priority.P4, results, "course")
        time.sleep(0.3)
        assert "course" not in results
    finally:
        priority.unmark(quiz_token)
    thread.join(5)
    assert results["course"] >= 0.25


def test_a_quiz_does_not_wait_for_course_preparation():
    results = {}
    course_token = cancellation.CancelToken()
    priority.mark(course_token, priority.P4)
    try:
        thread, _ = call_as(priority.P3, results, "quiz")
        thread.join(5)
    finally:
        priority.unmark(course_token)
    assert results["quiz"] == 0.0


def test_aging_lets_starved_background_work_through(monkeypatch):
    monkeypatch.setitem(priority.AGING_S, priority.P4, 0.2)
    results = {}
    with priority.lesson():                             # a learner asking question after question
        thread, _ = call_as(priority.P4, results, "course")
        thread.join(5)
        assert 0.18 <= results["course"] < 2           # went after waiting AGING_S, while still busy
    assert priority.metrics()["tiers"]["P4"]["aged"] == 1


def test_a_stopped_job_stops_waiting():
    results = {}
    with priority.lesson():
        thread, token = call_as(priority.P3, results, "quiz")
        time.sleep(0.1)
        token.cancel()
        thread.join(5)
    assert results["quiz"] == "cancelled"


def test_an_explicit_tier_wins_over_the_background_mark():
    token = cancellation.CancelToken()
    priority.mark(token, priority.P4)
    priority.mark_background(token)                     # app.py marks later levels P2
    try:
        assert priority.tier_of(token) == priority.P4
    finally:
        priority.unmark(token)
    assert priority.tier_of(token) is None


def test_a_learners_question_stops_a_course_job_at_once():
    course_token = cancellation.CancelToken()
    asked = cancellation.CancelToken()
    with app_module.preemptible(course_token):
        cancellation.bind(asked)
        try:
            assert app_module._preempt_background() is True
        finally:
            cancellation.bind(None)
    assert course_token.cancelled


def test_metrics_measure_waits_and_calls_per_tier():
    results = {}
    with priority.foreground():
        thread, _ = call_as(priority.P2, results, "levels")
        time.sleep(0.2)
    thread.join(5)
    token = cancellation.CancelToken()
    cancellation.bind(token)
    priority.mark(token, priority.P3)
    try:
        priority.record_call(1.5)
        priority.record_call(0.5, ok=False)
        priority.record_call(0.2, cancelled=True)
    finally:
        priority.unmark(token)
        cancellation.bind(None)
    m = priority.metrics()
    assert m["tiers"]["P2"]["wait"]["count"] == 1 and m["tiers"]["P2"]["wait"]["max_s"] >= 0.15
    p3 = m["tiers"]["P3"]
    assert p3["call"]["count"] == 3 and p3["failed"] == 1 and p3["cancelled"] == 1
    assert set(m["running"]) == {"P0_answers", "P1_waiting_learners", "P2_levels", "P3_quiz_jobs", "P4_course_jobs"}


def test_many_waiting_jobs_all_go_once_the_learner_is_done():
    results = {}
    with priority.lesson():
        threads = [call_as(priority.P3 if n % 2 else priority.P4, results, n)[0] for n in range(6)]
        time.sleep(0.2)
        assert results == {}
        assert priority.metrics()["tiers"]["P3"]["waiting_now"] + priority.metrics()["tiers"]["P4"]["waiting_now"] == 6
    for thread in threads:
        thread.join(5)
    assert len(results) == 6


def test_model_loading_time_is_recorded():
    priority.record_load(0.01)
    priority.record_load(4.2)
    load = priority.metrics()["model_load"]
    assert load["count"] == 2 and load["cold_loads"] == 1 and load["cold_median_s"] == 4.2
