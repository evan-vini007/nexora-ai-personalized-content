"""Adaptive quizzes: made from the answer itself (all its ready levels),
sized to what it says (a short quiz of 3-4 questions rather than none),
never by first learning another topic; a waiting quiz goes before an
answer's background levels at the local model; a quiz on the learner's
weak points.
"""

import json
import random
import threading
import time

import pytest

import app as app_module
import cancellation
import learning
import priority
import quiz
from test_phase18_learning import FactLLM, fresh  # noqa: F401

BEGINNER = ("Recursion is when a method calls itself to solve a smaller copy of the same problem it was given. "
            "Every recursive method needs a base case that stops the calls before they go on forever. "
            "Each call waits on the call stack until the smaller call it made returns its result.")
INTERMEDIATE = ("A recursive method in Java keeps one stack frame for every call that has not returned yet. "
                "Too many nested calls throw a StackOverflowError at run time. "
                "Java does not perform tail-call optimization, so even tail-recursive methods use one frame per call. "
                "A loop can replace recursion when each step depends only on the previous one. "
                "Divide and conquer algorithms such as merge sort are naturally written with recursion.")


def answer_with_levels(beginner=BEGINNER, intermediate=INTERMEDIATE, advanced=None):
    """An answer saved with its ready levels, as the app saves one."""
    variants = {"beginner": {"status": "ready", "content": {"content": beginner}}}
    if intermediate:
        variants["intermediate"] = {"status": "ready", "content": {"content": intermediate}}
    if advanced:
        variants["advanced"] = {"status": "ready", "content": {"content": advanced}}
    return app_module.save_interaction({
        "status": "success", "topic": "What is recursion in Java?",
        "preferences": {"level": "beginner", "style": "simple", "interests": []},
        "understanding": {"subject": "Recursion", "domain": "Computer Science",
                          "subdomain": "Programming", "intent": "explanation"},
        "content": {"content": beginner}, "levels": list(variants), "variants": variants})


# ------------------------------------------------------------
# SIZE AND MATERIAL
# ------------------------------------------------------------

@pytest.mark.parametrize("facts, size", [(0, 0), (2, 0), (3, 3), (4, 4), (5, 5), (8, 5), (9, 6), (20, 8)])
def test_the_quiz_size_follows_the_facts(facts, size):
    assert quiz.quiz_size(facts) == size


def test_material_is_the_level_read_first_then_the_others():
    saved = answer_with_levels(advanced="Advanced text about recursion and memoization in depth.")
    assert [lv for lv, _ in quiz.material_of(saved, "beginner")] == ["beginner", "intermediate", "advanced"]
    assert [lv for lv, _ in quiz.material_of(saved, "intermediate")] == ["intermediate", "beginner", "advanced"]
    # a level still being written is not material
    saved["variants"]["advanced"]["status"] = "preparing"
    assert [lv for lv, _ in quiz.material_of(saved, "beginner")] == ["beginner", "intermediate"]


def test_a_small_level_is_quizzed_with_its_answers_other_levels():
    saved = answer_with_levels()
    assert len(quiz.knowledge_targets(BEGINNER)) < quiz.MIN_QUESTIONS        # alone: too small before
    made = quiz.create(saved, "beginner", FactLLM(), rng=random.Random(1))
    assert len(made["questions"]) >= quiz.MIN_QUESTIONS
    assert made["material_levels"] == ["beginner", "intermediate"] and made["short"] is False
    # the level the learner read is asked about first; every source is in the answer
    sources = [q["source"] for q in made["questions"]]
    assert sum(1 for s in sources if s in BEGINNER) == len(quiz.knowledge_targets(BEGINNER))
    assert all(s in BEGINNER or s in INTERMEDIATE for s in sources)


def test_a_small_topic_gets_a_short_quiz_rather_than_none():
    saved = answer_with_levels(intermediate=None)
    made = quiz.create(saved, "beginner", FactLLM(), rng=random.Random(1))
    assert len(made["questions"]) == 3 and made["short"] is True


def test_a_quiz_below_the_minimum_gets_its_replacement_round_late(monkeypatch):
    # real photosynthesis answer: 2 kept, the round skipped at 50 s, no quiz
    from test_phase18_learning import _three_options
    monkeypatch.setattr(quiz, "REPLACE_WITHIN_S", 0)          # the usual time for it is over
    llm = FactLLM(broken={(0, 1): _three_options, (0, 2): _three_options})
    saved = answer_with_levels(intermediate=None)
    made = quiz.create(saved, "beginner", llm, rng=random.Random(1))
    assert len(llm.writes) == 2 and len(made["questions"]) == 3


def test_too_little_to_ask_about_says_why():
    two = ("Recursion is when a method calls itself to solve a smaller problem. " * 3
           + "Every recursive method needs a base case that stops the calls. " * 3)
    saved = answer_with_levels(beginner=two, intermediate=None)
    with pytest.raises(quiz.QuizError, match=r"only 2 distinct facts across its 1 level; a quiz needs at least 3"):
        quiz.create(saved, "beginner", FactLLM())


# ------------------------------------------------------------
# THE ROUTE: NO CONNECTED TOPIC UNLESS ASKED, THE REAL REASON
# ------------------------------------------------------------

@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(app_module, "get_backend", lambda: FactLLM())
    monkeypatch.setattr(app_module, "get_nli", lambda: None)
    return app_module.app.test_client()


def test_a_quiz_never_starts_by_learning_another_topic(client, monkeypatch):
    def no_connector(*args, **kwargs):
        raise AssertionError("the connected topic was used")
    monkeypatch.setattr(app_module.topic_connect, "make_connector", no_connector)
    saved = answer_with_levels(intermediate=None)
    reply = client.post("/learning/quiz", json={"interaction_id": saved["interaction_id"], "level": "beginner"})
    assert reply.status_code == 201 and len(reply.get_json()["quiz"]["questions"]) == 3


def test_a_combined_quiz_only_when_asked(client, monkeypatch):
    used = []
    monkeypatch.setattr(app_module.topic_connect, "make_connector",
                        lambda *a, **k: used.append(True) or (lambda need, exclude=(): None))
    saved = answer_with_levels(intermediate=None)
    client.post("/learning/quiz", json={"interaction_id": saved["interaction_id"], "level": "beginner",
                                        "widen": True, "new": True})
    assert used == [True]


def test_no_quiz_gives_the_actual_reason(client):
    two = ("Recursion is when a method calls itself to solve a smaller problem. " * 3
           + "Every recursive method needs a base case that stops the calls. " * 3)
    saved = answer_with_levels(beginner=two, intermediate=None)
    body = client.post("/learning/quiz", json={"interaction_id": saved["interaction_id"],
                                               "level": "beginner"}).get_json()
    assert body["status"] == "too_few" and body["reason"] == "too_few" and "only 2 distinct facts" in body["message"]


# ------------------------------------------------------------
# PRIORITY: A WAITING QUIZ GOES FIRST
# ------------------------------------------------------------

def test_background_work_waits_while_a_quiz_runs(monkeypatch):
    monkeypatch.setattr(priority, "POLL_S", 0.01)
    token = cancellation.CancelToken()
    priority.mark_background(token)
    waited = {}

    def background_call():
        cancellation.bind(token)
        waited["s"] = priority.wait_turn()

    try:
        with priority.foreground():
            worker = threading.Thread(target=background_call)
            worker.start()
            time.sleep(0.3)
            assert worker.is_alive()                  # still waiting for the quiz
        worker.join(2)
        assert not worker.is_alive() and waited["s"] >= 0.25
    finally:
        priority.unmark_background(token)


def test_foreground_and_unmarked_work_never_wait():
    with priority.foreground():
        assert priority.wait_turn() == 0.0            # no generation bound: a request thread
        token = cancellation.CancelToken()
        cancellation.bind(token)
        try:
            assert priority.wait_turn() == 0.0        # a generation, but not background
        finally:
            cancellation.bind(None)


def test_background_work_is_never_starved_or_stuck_when_stopped(monkeypatch):
    monkeypatch.setattr(priority, "POLL_S", 0.01)
    monkeypatch.setattr(priority, "MAX_WAIT_S", 0.1)
    token = cancellation.CancelToken()
    priority.mark_background(token)
    cancellation.bind(token)
    try:
        with priority.foreground():
            assert 0.09 <= priority.wait_turn() < 1      # gives up after MAX_WAIT_S
            token.cancel()
            with pytest.raises(cancellation.GenerationCancelled):
                priority.wait_turn()
    finally:
        cancellation.bind(None)
        priority.unmark_background(token)


# ------------------------------------------------------------
# WEAK POINTS
# ------------------------------------------------------------

def graded(saved, wrong):
    """A graded quiz on the answer with its first `wrong` questions answered wrongly; their sources."""
    made = quiz.create(saved, "beginner", FactLLM(), rng=random.Random(1))
    missed = [q["source"] for q in made["questions"][:wrong]]
    answers = {q["id"]: (q["answer_index"] + 1) % 4 if q["source"] in missed else q["answer_index"]
               for q in made["questions"]}
    quiz.submit(made["id"], answers)
    return missed


def test_a_weak_points_quiz_asks_what_was_missed_again():
    saved = answer_with_levels()
    missed = graded(saved, 3)
    key = learning.topic_key("Recursion")
    made = quiz.create_weak(key, FactLLM(), rng=random.Random(2))
    assert made["weak_review"] is True and made["assessment_label"] == "Weak points · Recursion"
    assert sorted(q["source"] for q in made["questions"]) == sorted(missed)
    assert made["topic_key"] == key                     # recorded on the topic itself


def test_no_weak_points_says_so(client):
    saved = answer_with_levels()
    graded(saved, 0)                                    # everything right
    body = client.post("/learning/quiz/weak", json={"topic": "Recursion"}).get_json()
    assert body["status"] == "too_few" and "No weak points to practise" in body["message"]
    assert client.post("/learning/quiz/weak", json={}).status_code == 400


def test_the_weak_points_route_makes_the_quiz(client):
    saved = answer_with_levels()
    graded(saved, 4)
    reply = client.post("/learning/quiz/weak", json={"topic": "Recursion"})
    assert reply.status_code == 201
    made = reply.get_json()["quiz"]
    assert len(made["questions"]) == 4 and made["weak_review"] is True
    assert "answer_index" not in json.dumps(made["questions"])     # the key stays on the server
