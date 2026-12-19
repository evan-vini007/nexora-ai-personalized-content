"""The learning-path checklist as a navigator: a learned topic reopens the
lesson the learner read on it, read-only. Topics learned through a combined
quiz have no answer of their own; their stored lesson is served by
GET /learning/paths/<path_id>/topics/<topic_id>/lesson.
"""

import pytest

import app as app_module
import paths
from test_phase21_learning_paths import JAVA_PATH, PathLLM, STUDENT, by_id, fresh, learn  # noqa: F401


@pytest.fixture()
def client():
    return app_module.app.test_client()


def snapshot(path_id):
    """Every progress row and stored lesson of the path."""
    with paths.store.connect() as db:
        progress = [tuple(r) for r in db.execute("SELECT * FROM path_progress WHERE path_id = ? ORDER BY topic_id",
                                                 (path_id,))]
        lessons = [tuple(r) for r in db.execute("SELECT * FROM path_lessons WHERE path_id = ? ORDER BY topic_id",
                                                (path_id,))]
    return progress, lessons


def a_path_with_a_stored_lesson():
    view = learn("What are variables in Java?", "Variables and Types", PathLLM())
    path_id = view["path_id"]
    # "loops" learned through a combined quiz: no answer, its lesson stored with the path
    paths.mark_learned(path_id, "loops")
    paths.save_lesson(path_id, "loops", "A for loop repeats a block.\n\nA while loop checks its condition first.",
                      source="connected")
    return path_id


def test_the_view_gives_each_learned_topic_what_reopens_it():
    path_id = a_path_with_a_stored_lesson()
    topics = by_id(paths.view(paths.get_path(path_id), STUDENT))
    assert topics["variables"]["learned"] and topics["variables"]["interaction_id"]
    assert topics["loops"]["learned"] and topics["loops"]["interaction_id"] is None
    assert not topics["recursion"]["learned"]


def test_a_stored_lesson_is_served_read_only(client):
    path_id = a_path_with_a_stored_lesson()
    before = snapshot(path_id)
    for _ in range(3):              # reopened several times
        reply = client.get(f"/learning/paths/{path_id}/topics/loops/lesson")
        assert reply.status_code == 200
        body = reply.get_json()
        assert body["topic"] == "Loops" and "while loop" in body["lesson"]
    assert snapshot(path_id) == before


def test_a_topic_without_a_stored_lesson_says_so(client):
    path_id = a_path_with_a_stored_lesson()
    reply = client.get(f"/learning/paths/{path_id}/topics/recursion/lesson")
    assert reply.status_code == 404
    assert reply.get_json()["reason"] == "no_lesson" and reply.get_json()["topic"] == "Recursion"


def test_unknown_paths_and_topics_are_404(client):
    path_id = a_path_with_a_stored_lesson()
    assert client.get("/learning/paths/nope/topics/loops/lesson").status_code == 404
    assert client.get(f"/learning/paths/{path_id}/topics/nope/lesson").status_code == 404


def test_reopening_an_answer_writes_no_progress(client):
    path_id = a_path_with_a_stored_lesson()
    variables = by_id(paths.view(paths.get_path(path_id), STUDENT))["variables"]
    before = snapshot(path_id)
    # what the checklist does: check the saved answer exists, then show it with its path card
    assert client.get(f"/history/{variables['interaction_id']}").status_code == 200
    reply = client.post("/learning/path", json={"interaction_id": variables["interaction_id"]})
    assert reply.status_code == 200
    assert snapshot(path_id) == before
    # and marking a learned topic again never duplicates it
    paths.mark_learned(path_id, "variables", variables["interaction_id"])
    assert snapshot(path_id) == before


def test_another_learners_path_lesson_is_not_served(client):
    path_id = a_path_with_a_stored_lesson()
    with paths.store.connect() as db:
        db.execute("UPDATE learning_paths SET student_id = 'guest-someone-else' WHERE path_id = ?", (path_id,))
    assert client.get(f"/learning/paths/{path_id}/topics/loops/lesson").status_code == 404
