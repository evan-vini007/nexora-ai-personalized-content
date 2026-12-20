"""Test server on port 5001 with its own history database.

Usage: python server.py <history.db> [real]
  real: use the configured local models (Ollama + NLI); otherwise the
        rule-based generator and no verifier (fast, no models needed).
"""

import os
import sys

history_path = sys.argv[1]
real = len(sys.argv) > 2 and sys.argv[2] == "real"

os.environ["NEXORA_HISTORY_PATH"] = history_path
os.environ["NEXORA_LEARNERS_PATH"] = os.path.join(os.path.dirname(history_path), "learners.db")
# the test server's own course database (never the app's data/courses.db, which holds prepared courses)
os.environ.setdefault("NEXORA_COURSES_PATH", os.path.join(os.path.dirname(history_path), "courses.db"))
if not real:
    os.environ["NEXORA_LLM_BACKEND"] = "rules"
    # NEXORA_TEST_NLI=1: rule-based answers, but the real NLI verifier
    if os.environ.get("NEXORA_TEST_NLI") != "1":
        os.environ["NEXORA_NLI_ENABLED"] = "0"

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "backend"))

import app as nexora  # noqa: E402

#   NEXORA_TEST_SINGLE_LEARNER "1": every request is the local learner, as
#                              before accounts (the scenarios written then
#                              read server state without the browser's
#                              cookies); "0": real guests and accounts
if os.environ.get("NEXORA_TEST_SINGLE_LEARNER") == "1":
    import config  # noqa: E402
    import identity  # noqa: E402
    _real_set_current = identity.set_current
    identity.set_current = lambda learner_id: _real_set_current(config.LOCAL_STUDENT_ID)

# Test-only switches (never set by the app itself):
#   NEXORA_TEST_LEVEL_DELAY  seconds to wait before each background level,
#                            so "preparing" states can be observed
#   NEXORA_TEST_STAGE_DELAY  seconds to wait at each pipeline stage, so a
#                            generation can be stopped part-way through
#   NEXORA_TEST_LEVEL_LOG    file that records every level started
#   NEXORA_TEST_FAIL_LEVEL   a level whose generation raises an error
#   NEXORA_TEST_DIAGRAM_FAIL diagram extraction raises an error
# The waits can be stopped like real work (cancellation.check()).
delay = float(os.environ.get("NEXORA_TEST_LEVEL_DELAY", "0"))
stage_delay = float(os.environ.get("NEXORA_TEST_STAGE_DELAY", "0"))
level_log = os.environ.get("NEXORA_TEST_LEVEL_LOG")
fail_level = os.environ.get("NEXORA_TEST_FAIL_LEVEL")

if delay or stage_delay or level_log or fail_level:
    import time

    import cancellation
    real_answer = nexora.answer_question

    def wait(seconds):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            cancellation.check()
            time.sleep(0.05)

    def answer_question(question, preferences, progress=None, **kwargs):
        if level_log:
            with open(level_log, "a", encoding="utf-8") as log:
                log.write(f"{question}|{preferences.get('level')}\n")
        if kwargs.get("shared") is not None and delay:
            wait(delay)
        if preferences.get("level") == fail_level:
            raise RuntimeError(f"test failure for {fail_level}")

        def slow(stage, status, detail=""):
            if progress is not None:
                progress(stage, status, detail)
            if status == "active" and stage_delay:
                wait(stage_delay)

        return real_answer(question, preferences,
                           progress=slow if (progress is not None or stage_delay) else None, **kwargs)

    nexora.answer_question = answer_question

if os.environ.get("NEXORA_TEST_DIAGRAM_FAIL"):
    import diagram

    def failing_extraction(*args, **kwargs):
        raise RuntimeError("test failure in diagram extraction")

    diagram.from_answer = failing_extraction

#   NEXORA_TEST_FAKE_QUIZ    "1": quizzes are written by fake_quiz.py from the
#                            answer's sentences; "fail": the quiz writer fails
#   NEXORA_TEST_QUIZ_DELAY   seconds per fake quiz-model call
fake_quiz = os.environ.get("NEXORA_TEST_FAKE_QUIZ")
if fake_quiz:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from fake_quiz import FakeQuizLLM  # noqa: E402

    writer = FakeQuizLLM(delay=float(os.environ.get("NEXORA_TEST_QUIZ_DELAY", "0")),
                         fail=fake_quiz == "fail")
    real_create = nexora.quiz_engine.create

    def create(interaction, level, llm, nli=None, rng=None, connect=None, save=True, avoid_facts=(), waiting=True):
        # solo quizzes only: the fake writer cannot write connected lessons
        # (combined quizzes are tested in tests/test_phase22_combined_quiz.py);
        # save=False: prepared in the background (quiz_prep.py)
        return real_create(interaction, level, writer, None, rng, save=save, avoid_facts=avoid_facts,
                           waiting=waiting)

    nexora.quiz_engine.create = create

    # weak-points quizzes too
    real_create_weak = nexora.quiz_engine.create_weak

    def create_weak(topic_key, llm, nli=None, rng=None, load=None):
        return real_create_weak(topic_key, writer, None, rng, load)

    nexora.quiz_engine.create_weak = create_weak

    # course assessments (course_assessments.py) are written by the same fake writer
    import course_assessments  # noqa: E402
    real_start = course_assessments.start

    def start_assessment(learner, course_id, kind, module_id, llm_factory, nli_factory):
        return real_start(learner, course_id, kind, module_id, lambda: writer, lambda: None)

    course_assessments.start = start_assessment

#   NEXORA_TEST_PREPARED     course ids (comma-separated) prepared at start-up
#                            by a fake writer: three verified levels per lesson
#                            (fake_quiz.py writes the quizzes), a hierarchy
#                            picture so lessons get slide decks; the course
#                            preparation pipeline itself is the real one
prepared = [c for c in os.environ.get("NEXORA_TEST_PREPARED", "").split(",") if c]
if prepared:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import course_prep  # noqa: E402
    import courses as course_catalog  # noqa: E402
    import visuals  # noqa: E402
    from fake_quiz import FakeQuizLLM  # noqa: E402
    from fake_lesson import fake_generate, HIERARCHY  # noqa: E402

    course_prep.INLINE = True
    course_prep.IDLE_S = 0
    visuals.build_visual = lambda *a, **k: dict(HIERARCHY)
    quiz_writer = FakeQuizLLM()
    course_prep.configure(fake_generate, lambda: quiz_writer, lambda: None, nexora.preemptible)
    course_catalog.ensure_synced()
    for course_id in prepared:
        course_prep.request(course_id)
        course_prep.run_inline_retries()
        print("prepared", course_id, course_prep.course_state(course_id), flush=True)
    course_prep.INLINE = False

if real:
    nexora.warm_up_models()

# NEXORA_TEST_PORT lets two test runs use different ports (default 5001).
# NEXORA_TEST_SERVER=fastapi serves the same (faked) app through the FastAPI
# server (backend/fastapi_app.py, uvicorn) instead of Flask's own.
port = int(os.environ.get("NEXORA_TEST_PORT", "5001"))
if os.environ.get("NEXORA_TEST_SERVER") == "fastapi":
    import uvicorn  # noqa: E402
    import fastapi_app  # noqa: E402
    uvicorn.run(fastapi_app.api, host="127.0.0.1", port=port, log_level="warning")
else:
    nexora.app.run(host="127.0.0.1", port=port, debug=False, threaded=True)
