"""Phase 5 of the platform: opening a course lesson through the AI engine,
and the cache of verified lessons shared between learners.
"""

import os
import shutil

import pytest

import answering
import app as app_module
import config
import courses
import history
import identity
import progress

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COURSE = "object-oriented-programming"
ME, OTHER = "guest-" + "a" * 32, "guest-" + "b" * 32
PREFS = {"level": "beginner", "style": "simple", "interests": []}


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    folder = tmp_path / "courses"
    shutil.copytree(os.path.join(ROOT, "data", "courses"), folder)
    monkeypatch.setattr(config, "COURSES_DIR", str(folder))
    monkeypatch.setattr(config, "COURSES_PATH", str(tmp_path / "courses.db"))
    monkeypatch.setattr(config, "LEARNERS_PATH", str(tmp_path / "learners.db"))
    monkeypatch.setattr(config, "HISTORY_PATH", str(tmp_path / "history.db"))
    courses._sync.pop("key", None)
    courses.ensure_synced()
    answering.clear_cache()
    yield folder
    courses._sync.pop("key", None)


def first():
    module = courses.get_course(COURSE)["modules_detail"][0]
    return module["id"], module["lessons"][0]["id"], module["lessons"][0]["question"]


def lesson_body(question, backend="ollama", verified=True, complete=True, learner=None, prefs=PREFS,
                verdict="partially_reliable"):
    variant = {"status": "ready", "content": {"content": "Object-oriented code groups state and behaviour. " * 6},
               "generator": {"backend": backend, "model": "qwen2.5:3b"},
               "verification": {"available": verified},
               "reliability": {"validation": {"verdict": verdict}}}
    return {"status": "success", "topic": question,
            "preferences": {**prefs, **({"learner": learner} if learner else {})},
            "content": variant["content"], "levels": ["beginner"],
            "variants": {"beginner": variant}, "variants_complete": complete}


def save_as(learner, body):
    with identity.acting_as(learner):
        return app_module.save_interaction(dict(body))["interaction_id"]


def open_as(learner, prefs=PREFS):
    module_id, lesson_id, _ = first()
    with identity.acting_as(learner):
        return progress.open_lesson(learner, COURSE, module_id, lesson_id, prefs, app_module.save_interaction)


# ------------------------------------------------------------
# OPENING
# ------------------------------------------------------------

def test_a_lesson_opens_only_for_an_enrolled_learner_and_in_order():
    module_id, lesson_id, _ = first()
    with pytest.raises(progress.ProgressError) as error:
        open_as(ME)
    assert error.value.reason == "not_enrolled"
    progress.enroll(ME, COURSE)
    second = courses.get_course(COURSE)["modules_detail"][0]["lessons"][1]["id"]
    with pytest.raises(progress.ProgressError) as error:
        with identity.acting_as(ME):
            progress.open_lesson(ME, COURSE, module_id, second, PREFS, app_module.save_interaction)
    assert error.value.status == 409


def test_a_new_lesson_asks_for_generation_with_its_question():
    progress.enroll(ME, COURSE)
    opened = open_as(ME)
    assert opened == {"status": "generate", "question": first()[2]}


def test_your_own_lesson_comes_back():
    progress.enroll(ME, COURSE)
    module_id, lesson_id, question = first()
    mine = save_as(ME, lesson_body(question))
    with identity.acting_as(ME):
        progress.start_lesson(ME, COURSE, module_id, lesson_id, mine)
        opened = open_as(ME)
    assert opened["status"] == "ready" and opened["source"] == "yours"
    assert opened["interaction"]["interaction_id"] == mine


# ------------------------------------------------------------
# THE VERIFIED-LESSON CACHE
# ------------------------------------------------------------

@pytest.mark.parametrize("change, cached", [
    ({}, True),
    ({"backend": "rules"}, False),                  # an offline fallback
    ({"backend": "evidence"}, False),
    ({"verified": False}, False),                   # nothing was checked
    ({"complete": False}, False),                   # levels still being written
    ({"learner": {"weak": ["loops"]}}, False),      # adapted to one learner's quiz results
    ({"verdict": "misleading"}, False),             # the verifier found contradicted claims
    ({"verdict": "fabricated"}, False),
    ({"verdict": "trustworthy"}, True),
    ({"verdict": "unverifiable"}, True),            # nothing contradicted; limits are shown with it
])
def test_only_complete_verified_model_lessons_are_cached(change, cached):
    question = first()[2]
    assert progress.cacheable(lesson_body(question, **change), question) is cached


def test_an_answer_to_another_question_is_never_cached_for_the_lesson():
    assert progress.cacheable(lesson_body("Explain something else."), first()[2]) is False


def test_another_learner_gets_their_own_copy_of_a_verified_lesson():
    module_id, lesson_id, question = first()
    progress.enroll(ME, COURSE)
    mine = save_as(ME, lesson_body(question))
    with identity.acting_as(ME):
        progress.start_lesson(ME, COURSE, module_id, lesson_id, mine)

    progress.enroll(OTHER, COURSE)
    opened = open_as(OTHER)
    assert opened["status"] == "ready" and opened["source"] == "cache"
    copy_id = opened["interaction"]["interaction_id"]
    assert copy_id != mine
    with identity.acting_as(OTHER):
        assert history.get(copy_id) is not None and history.get(mine) is None
    lesson = progress.course_view(OTHER, COURSE)["modules"][0]["lessons"][0]
    assert lesson["status"] == "in_progress" and lesson["interaction_id"] == copy_id


def test_other_preferences_get_a_new_lesson():
    module_id, lesson_id, question = first()
    progress.enroll(ME, COURSE)
    with identity.acting_as(ME):
        progress.start_lesson(ME, COURSE, module_id, lesson_id, save_as(ME, lesson_body(question)))
    progress.enroll(OTHER, COURSE)
    assert open_as(OTHER, {**PREFS, "level": "advanced"})["status"] == "generate"
    assert open_as(OTHER, {**PREFS, "interests": ["Sports"]})["status"] == "generate"


def test_a_changed_lesson_does_not_reuse_the_old_one(fresh):
    module_id, lesson_id, question = first()
    progress.enroll(ME, COURSE)
    with identity.acting_as(ME):
        progress.start_lesson(ME, COURSE, module_id, lesson_id, save_as(ME, lesson_body(question)))
    path = fresh / f"{COURSE}.json"
    path.write_text(path.read_text(encoding="utf-8").replace("Compare procedural and object-oriented code",
                                                             "Contrast procedural and object-oriented code"),
                    encoding="utf-8")
    courses._sync.pop("key", None)
    courses.ensure_synced()
    progress.enroll(OTHER, COURSE)
    assert open_as(OTHER)["status"] == "generate"


def test_the_open_route(monkeypatch):
    monkeypatch.setattr(identity, "set_current", lambda learner: identity._current.set(ME))
    client = app_module.app.test_client()
    module_id, lesson_id, question = first()
    url = f"/api/v1/courses/{COURSE}/lessons/{module_id}/{lesson_id}/open"
    assert client.post(url, json={"preferences": PREFS}).status_code == 409          # not enrolled
    client.post(f"/api/v1/courses/{COURSE}/enroll")
    assert client.post(url, json={"preferences": PREFS}).get_json() == {"status": "generate", "question": question}
    assert client.post(url, json={"preferences": "x"}).status_code == 400
