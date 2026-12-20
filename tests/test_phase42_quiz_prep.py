"""Quizzes prepared in advance (backend/quiz_prep.py): an answer with at
least five distinct facts gets a checked quiz written in the background;
the quiz button opens it from storage. Never fewer than five facts, no
duplicate jobs, a stale quiz is never served, an older job never overwrites
a newer one, a failure never blocks anything, records survive restarts,
and preparation waits for any lesson being written.
"""

import json
import random
import queue
import threading
import time

import pytest

import app as app_module
import cancellation
import history
import priority
import quiz
import quiz_prep
from test_phase18_learning import FactLLM, fresh  # noqa: F401
from test_phase41_adaptive_quiz import BEGINNER, answer_with_levels


@pytest.fixture()
def llm(monkeypatch):
    model = FactLLM()
    monkeypatch.setattr(app_module, "get_backend", lambda: model)
    monkeypatch.setattr(app_module, "get_nli", lambda: None)
    return model


@pytest.fixture()
def client(llm):
    return app_module.app.test_client()


@pytest.fixture()
def queued_only(monkeypatch):
    """Jobs are queued but not run: no worker, an empty queue of our own."""
    monkeypatch.setattr(quiz_prep, "INLINE", False)
    monkeypatch.setattr(quiz_prep, "_queue", queue.Queue())
    monkeypatch.setattr(quiz_prep, "_pending", set())
    monkeypatch.setattr(quiz_prep, "_start_worker", lambda: None)
    return quiz_prep._queue


def stored_row(saved, level="beginner"):
    return quiz_prep._row(app_module.identity.current(), saved["interaction_id"], level)


def status(client, saved, level="beginner"):
    return client.get(f"/learning/quiz/status?interaction_id={saved['interaction_id']}&level={level}").get_json()


# ------------------------------------------------------------
# ELIGIBILITY: NEVER FEWER THAN FIVE FACTS
# ------------------------------------------------------------

def test_fewer_than_five_facts_never_qualify(client, llm):
    saved = answer_with_levels(intermediate=None)            # 3 distinct facts
    prep = status(client, saved)["prep"]
    assert prep["state"] == "NOT_ELIGIBLE" and prep["facts"] == 3
    assert llm.writes == []                                  # nothing was written
    reply = client.post("/learning/quiz", json={"interaction_id": saved["interaction_id"], "level": "beginner"})
    assert reply.status_code == 409 and reply.get_json()["prep"]["state"] == "NOT_ELIGIBLE"
    assert "fewer than five" in reply.get_json()["message"]


def test_five_facts_across_the_ready_levels_qualify(client):
    saved = answer_with_levels()                             # beginner + intermediate
    prep = status(client, saved)["prep"]
    assert prep["state"] == "READY" and prep["facts"] >= quiz.MIN_QUESTIONS
    assert "quiz" not in prep and "questions" not in json.dumps(prep)    # never the quiz itself


def test_a_later_level_finishing_makes_an_answer_eligible(client):
    saved = answer_with_levels(intermediate=None)
    assert status(client, saved)["prep"]["state"] == "NOT_ELIGIBLE"
    whole = answer_with_levels()                              # what the answer holds once intermediate is ready
    saved["variants"] = whole["variants"]
    saved["levels"] = whole["levels"]
    history.update(saved["interaction_id"], saved)
    assert status(client, saved)["prep"]["state"] == "READY"


def test_the_route_checks_its_input(client):
    assert client.get("/learning/quiz/status?interaction_id=&level=beginner").status_code == 400
    assert client.get("/learning/quiz/status?interaction_id=x&level=expert").status_code == 400
    assert client.get("/learning/quiz/status?interaction_id=missing&level=beginner").status_code == 404


# ------------------------------------------------------------
# READY, THEN OPENED FROM STORAGE
# ------------------------------------------------------------

def test_opening_takes_the_prepared_quiz_without_writing_one(client, llm, queued_only):
    saved = answer_with_levels()
    quiz_prep.INLINE = True                                  # prepare this one now
    assert status(client, saved)["prep"]["state"] == "READY"
    quiz_prep.INLINE = False
    prepared = json.loads(stored_row(saved)["quiz"])
    writes = len(llm.writes)
    started = time.monotonic()
    reply = client.post("/learning/quiz", json={"interaction_id": saved["interaction_id"], "level": "beginner"})
    took = time.monotonic() - started
    assert reply.status_code == 201
    shown = reply.get_json()["quiz"]
    assert shown["id"] == prepared["id"] and len(shown["questions"]) >= quiz.MIN_QUESTIONS
    assert len(llm.writes) == writes                         # no model call on opening
    assert took < 1.0
    assert all("answer_index" not in q for q in shown["questions"])
    # opened: the next quiz on the answer is queued at once
    assert stored_row(saved)["state"] == "QUEUED" and queued_only.qsize() == 1


def test_an_opened_quiz_is_reopened_until_it_is_submitted(client):
    saved = answer_with_levels()
    status(client, saved)
    body = {"interaction_id": saved["interaction_id"], "level": "beginner"}
    first = client.post("/learning/quiz", json=body).get_json()["quiz"]
    again = client.post("/learning/quiz", json=body).get_json()["quiz"]
    assert again["id"] == first["id"]
    # a new quiz is the one prepared while the first was open
    fresh_quiz = client.post("/learning/quiz", json={**body, "new": True})
    assert fresh_quiz.status_code == 201 and fresh_quiz.get_json()["quiz"]["id"] != first["id"]


def test_nothing_ready_is_a_409_with_the_state_not_an_error(client, queued_only):
    saved = answer_with_levels()
    reply = client.post("/learning/quiz", json={"interaction_id": saved["interaction_id"], "level": "beginner"})
    assert reply.status_code == 409 and reply.get_json()["prep"]["state"] == "QUEUED"


# ------------------------------------------------------------
# NO DUPLICATE JOBS
# ------------------------------------------------------------

def test_asking_again_never_queues_a_second_job(client, queued_only):
    saved = answer_with_levels()
    for _ in range(5):
        assert status(client, saved)["prep"]["state"] == "QUEUED"
    assert queued_only.qsize() == 1


def test_a_job_that_is_not_queued_does_nothing(llm):
    saved = answer_with_levels()
    owner = app_module.identity.current()
    assert quiz_prep.prepare(owner, saved["interaction_id"], "beginner") is None    # no record
    assert llm.writes == []


# ------------------------------------------------------------
# CONTENT VERSIONS: STALE AND COMPARE-AND-SET
# ------------------------------------------------------------

def test_a_quiz_on_changed_material_is_never_served(client, queued_only):
    saved = answer_with_levels()
    quiz_prep.INLINE = True
    status(client, saved)
    quiz_prep.INLINE = False
    saved["variants"]["beginner"]["content"]["content"] = BEGINNER + " Every recursive method in Java also needs a base case."
    history.update(saved["interaction_id"], saved)
    assert quiz_prep.status(history.get(saved["interaction_id"]), "beginner", prepare=False)["state"] == "STALE"
    reply = client.post("/learning/quiz", json={"interaction_id": saved["interaction_id"], "level": "beginner"})
    assert reply.status_code == 409
    assert reply.get_json()["prep"]["state"] == "QUEUED"     # prepared again, for the new material
    assert stored_row(saved)["quiz"] is None


def test_an_older_job_never_overwrites_a_newer_record(monkeypatch):
    saved = answer_with_levels()
    owner = app_module.identity.current()
    key = (owner, saved["interaction_id"], "beginner")

    class Overtaken(FactLLM):
        def chat(self, *args, **kwargs):
            if not self.calls:
                # while this job writes, the material changes and a new job is queued
                quiz_prep._write(*key, state=quiz_prep.QUEUED, content_hash="newer", job_id=None)
            return super().chat(*args, **kwargs)

    monkeypatch.setattr(app_module, "get_backend", lambda: Overtaken())
    monkeypatch.setattr(app_module, "get_nli", lambda: None)
    monkeypatch.setattr(quiz_prep, "_enqueue", lambda key: None)
    quiz_prep.status(saved, "beginner")                      # QUEUED, not run
    made = quiz_prep.prepare(*key)
    row = stored_row(saved)
    assert made is None
    assert row["state"] == "QUEUED" and row["content_hash"] == "newer" and row["quiz"] is None


# ------------------------------------------------------------
# FAILURES NEVER BLOCK
# ------------------------------------------------------------

def test_a_failed_preparation_is_retried_a_bounded_number_of_times(client, monkeypatch):
    model = FactLLM(available=False)
    monkeypatch.setattr(app_module, "get_backend", lambda: model)
    monkeypatch.setattr(quiz_prep, "RETRY_AFTER_S", 0)
    saved = answer_with_levels()
    prep = status(client, saved)["prep"]
    assert prep["state"] == "FAILED" and prep["attempts"] == 1 and prep["retrying"] is True
    for _ in range(10):
        prep = status(client, saved)["prep"]
    assert prep["state"] == "FAILED" and prep["attempts"] == quiz_prep.MAX_ATTEMPTS
    assert prep["retrying"] is False
    # the rest of the app is unaffected
    assert client.get(f"/history/{saved['interaction_id']}").status_code == 200


def test_a_failure_waits_before_its_retry(client, monkeypatch):
    monkeypatch.setattr(app_module, "get_backend", lambda: FactLLM(available=False))
    saved = answer_with_levels()
    status(client, saved)
    assert status(client, saved)["prep"]["attempts"] == 1     # within RETRY_AFTER_S: not tried again


def test_an_unexpected_error_fails_the_job_instead_of_leaving_it_preparing(monkeypatch, llm):
    def broken(*args, **kwargs):
        raise RuntimeError("disk full")
    monkeypatch.setattr(quiz, "create", broken)
    saved = answer_with_levels()
    assert quiz_prep.status(saved, "beginner")["state"] == "FAILED"
    assert "disk full" in stored_row(saved)["error"]


def test_a_deleted_answer_drops_its_record(llm, monkeypatch):
    saved = answer_with_levels()
    monkeypatch.setattr(quiz_prep, "_enqueue", lambda key: None)
    quiz_prep.status(saved, "beginner")
    history.delete(saved["interaction_id"])
    quiz_prep.prepare(app_module.identity.current(), saved["interaction_id"], "beginner")
    assert stored_row(saved) is None


# ------------------------------------------------------------
# REFRESHES AND RESTARTS
# ------------------------------------------------------------

def test_a_ready_quiz_is_still_ready_on_the_next_visit(client, llm):
    saved = answer_with_levels()
    status(client, saved)
    writes = len(llm.writes)
    other_page = app_module.app.test_client()                # a refreshed page, same learner
    assert status(other_page, saved)["prep"]["state"] == "READY"
    assert len(llm.writes) == writes


def test_a_restart_queues_the_interrupted_jobs_again(client, queued_only, llm):
    saved = answer_with_levels()
    status(client, saved)
    owner = app_module.identity.current()
    quiz_prep._write(owner, saved["interaction_id"], "beginner", state=quiz_prep.PREPARING, job_id="lost")
    # the restart: an empty queue in a new process
    quiz_prep._pending.clear()
    while not queued_only.empty():
        queued_only.get()
    assert quiz_prep.resume() == 1
    assert stored_row(saved)["state"] == "QUEUED"
    key = queued_only.get_nowait()
    assert quiz_prep.prepare(*key) is not None
    assert stored_row(saved)["state"] == "READY"


def test_the_worker_prepares_in_the_background(client, monkeypatch):
    monkeypatch.setattr(quiz_prep, "INLINE", False)
    monkeypatch.setattr(quiz_prep, "_pending", set())
    saved = answer_with_levels()
    assert status(client, saved)["prep"]["state"] in ("QUEUED", "PREPARING", "READY")
    assert quiz_prep.wait_idle(30)
    assert status(client, saved)["prep"]["state"] == "READY"


# ------------------------------------------------------------
# LESSONS FIRST
# ------------------------------------------------------------

def test_preparation_waits_while_a_lesson_is_written(monkeypatch):
    monkeypatch.setattr(priority, "POLL_S", 0.01)
    token = cancellation.CancelToken()
    waited = {}

    def model_call():
        cancellation.bind(token)
        priority.mark_prep(token)
        try:
            waited["s"] = priority.wait_turn()
        finally:
            priority.unmark_prep(token)
            cancellation.bind(None)

    with priority.lesson():
        job = threading.Thread(target=model_call)
        job.start()
        time.sleep(0.3)
        assert job.is_alive()                               # still waiting for the lesson
    job.join(5)
    assert waited["s"] >= 0.25


def test_preparation_does_not_wait_when_nothing_else_runs():
    token = cancellation.CancelToken()
    cancellation.bind(token)
    priority.mark_prep(token)
    try:
        assert priority.wait_turn() == 0.0
    finally:
        priority.unmark_prep(token)
        cancellation.bind(None)


def test_every_answer_route_runs_as_a_lesson():
    # process_generation holds priority.lesson() for the whole answer
    seen = []
    real = app_module._process_generation

    def spy(*args, **kwargs):
        seen.append(priority._lessons)
        raise RuntimeError("stop")
    app_module._process_generation = spy
    try:
        with pytest.raises(RuntimeError):
            app_module.process_generation({})
    finally:
        app_module._process_generation = real
    assert seen == [1] and priority._lessons == 0


# ------------------------------------------------------------
# MATERIAL THAT GROWS WHILE A JOB WAITS OR RUNS
# ------------------------------------------------------------

ADVANCED = ("Tail recursion places the recursive call as the very last action of the method. "
            "Memoization stores the result of each call so the same input is never computed twice. "
            "A recursive descent parser handles nested grammar rules with one method per rule.")


def add_advanced(saved):
    whole = answer_with_levels(advanced=ADVANCED)
    saved["variants"] = whole["variants"]
    saved["levels"] = whole["levels"]
    history.update(saved["interaction_id"], saved)


def test_a_job_uses_the_material_as_it_is_when_it_runs(client, queued_only, llm):
    saved = answer_with_levels()
    status(client, saved)
    queued_hash = stored_row(saved)["content_hash"]
    add_advanced(saved)                                     # a later level finished meanwhile
    key = queued_only.get_nowait()
    assert quiz_prep.prepare(*key) is not None
    current, _ = quiz_prep.content_hash(history.get(saved["interaction_id"]), "beginner")
    row = stored_row(saved)
    assert row["state"] == "READY" and row["content_hash"] == current != queued_hash
    assert status(client, saved)["prep"]["state"] == "READY"    # not stale: served as it is


def test_a_job_overtaken_while_it_runs_is_run_again_for_the_new_material(monkeypatch, client):
    saved = answer_with_levels()

    class GrowsMidway(FactLLM):
        def chat(self, *args, **kwargs):
            if not self.calls:
                add_advanced(saved)
                quiz_prep.status(history.get(saved["interaction_id"]), "beginner")   # the page asks meanwhile
            return super().chat(*args, **kwargs)

    model = GrowsMidway()
    monkeypatch.setattr(app_module, "get_backend", lambda: model)
    assert status(client, saved)["prep"]["state"] == "READY"
    current, _ = quiz_prep.content_hash(history.get(saved["interaction_id"]), "beginner")
    assert stored_row(saved)["content_hash"] == current


def test_a_persistent_error_is_not_retried_in_a_loop(monkeypatch, llm):
    monkeypatch.setattr(quiz_prep, "INLINE", False)
    monkeypatch.setattr(quiz_prep, "_pending", set())
    calls = []

    def broken_load(interaction_id):
        calls.append(interaction_id)
        raise OSError("history unreadable")
    saved = answer_with_levels()
    monkeypatch.setitem(quiz_prep._providers, "load", broken_load)
    quiz_prep.status(saved, "beginner")
    assert quiz_prep.wait_idle(10)
    time.sleep(0.3)
    assert len(calls) == 1


def test_a_job_waits_for_the_lesson_before_reading_the_material(monkeypatch, client):
    monkeypatch.setattr(quiz_prep, "INLINE", False)
    monkeypatch.setattr(quiz_prep, "_pending", set())
    monkeypatch.setattr(priority, "POLL_S", 0.01)
    saved = answer_with_levels()
    with priority.lesson():                                 # the answer's later levels are being written
        assert status(client, saved)["prep"]["state"] in ("QUEUED", "PREPARING")
        time.sleep(0.3)
        assert stored_row(saved)["state"] == "QUEUED"        # not started while the lesson is written
        add_advanced(saved)
    assert quiz_prep.wait_idle(30)
    current, _ = quiz_prep.content_hash(history.get(saved["interaction_id"]), "beginner")
    row = stored_row(saved)
    assert row["state"] == "READY" and row["content_hash"] == current


# ------------------------------------------------------------
# A RETRY IS A DIFFERENT ATTEMPT
# ------------------------------------------------------------

def test_replacement_facts_are_the_ones_least_like_those_asked():
    asked = ["A recursive method calls itself to solve a smaller problem."]
    spares = ["A recursive method calls itself on a smaller problem each time.",
              "Each call that has not returned keeps one stack frame.",
              "Recursion means a method calls itself on a smaller problem.",
              "Memoization stores each result so it is never computed twice."]
    assert quiz.least_like(spares, asked, 2) == [spares[1], spares[3]]
    assert quiz.least_like(spares, asked, 9) == spares


def test_facts_whose_questions_failed_are_asked_last_on_a_retry():
    saved = answer_with_levels(advanced=ADVANCED)
    first = FactLLM()
    quiz.create(saved, "beginner", first, rng=random.Random(1), save=False)
    asked_first = set(first.writes[0])
    retry = FactLLM()
    quiz.create(saved, "beginner", retry, rng=random.Random(1), save=False, avoid_facts=sorted(asked_first))
    assert not set(retry.writes[0]) & asked_first


def test_a_failed_attempt_hands_its_failed_facts_to_the_next(monkeypatch, llm):
    seen = []

    def attempt(*args, avoid_facts=(), **kwargs):
        seen.append(list(avoid_facts))
        raise quiz.QuizError("only 3 verified", "unverified", facts=[f"fact {len(seen)}"])
    monkeypatch.setattr(quiz, "create", attempt)
    monkeypatch.setattr(quiz_prep, "RETRY_AFTER_S", 0)
    saved = answer_with_levels()
    for _ in range(3):
        quiz_prep.status(saved, "beginner")
    assert seen == [[], ["fact 1"], ["fact 1", "fact 2"]]
    assert stored_row(saved)["attempts"] == quiz_prep.MAX_ATTEMPTS


def test_a_quiz_error_names_the_facts_that_failed():
    from test_phase18_learning import _three_options
    llm = FactLLM(broken={(0, i): _three_options for i in range(5)} | {(1, i): _three_options for i in range(9)})
    with pytest.raises(quiz.QuizError) as raised:
        quiz.create(answer_with_levels(), "beginner", llm, rng=random.Random(1), save=False)
    written = {fact for call in llm.writes for fact in call}
    assert raised.value.facts and set(raised.value.facts) <= written


def test_a_background_quiz_gets_its_replacement_round_however_long_it_paused(monkeypatch):
    # its calls pause while lessons are written, so its clock is no measure
    # of anyone's wait: the round a waiting learner's quiz skips still runs
    from test_phase18_learning import _three_options
    monkeypatch.setattr(quiz, "REPLACE_WITHIN_S", 0)
    monkeypatch.setattr(quiz, "RESCUE_WITHIN_S", 0)
    saved = answer_with_levels()
    waiting = FactLLM(broken={(0, 1): _three_options})
    short = quiz.create(saved, "beginner", waiting, rng=random.Random(1), save=False)
    assert len(waiting.writes) == 1 and len(short["questions"]) == 4 and short["short"]
    background = FactLLM(broken={(0, 1): _three_options})
    made = quiz.create(saved, "beginner", background, rng=random.Random(1), save=False, waiting=False)
    assert len(background.writes) >= 2 and len(made["questions"]) >= quiz.MIN_QUESTIONS



def test_three_or_four_checked_questions_make_a_short_quiz_never_fewer(monkeypatch):
    from test_phase18_learning import _three_options
    monkeypatch.setattr(quiz, "REPLACE_WITHIN_S", 0)          # no replacement round: the first five decide
    monkeypatch.setattr(quiz, "RESCUE_WITHIN_S", 0)
    saved = answer_with_levels()                              # five or more distinct facts
    three = quiz.create(saved, "beginner", FactLLM(broken={(0, 1): _three_options, (0, 2): _three_options}),
                        rng=random.Random(1), save=False)
    assert len(three["questions"]) == 3 and three["short"] is True
    with pytest.raises(quiz.QuizError, match="at least 3"):
        quiz.create(saved, "beginner", FactLLM(broken={(0, i): _three_options for i in range(1, 4)}),
                    rng=random.Random(1), save=False)


def test_fewer_than_five_facts_still_never_qualify_even_for_a_short_quiz(client, llm):
    saved = answer_with_levels(intermediate=None)             # 3 distinct facts
    assert status(client, saved)["prep"]["state"] == "NOT_ELIGIBLE" and llm.writes == []
