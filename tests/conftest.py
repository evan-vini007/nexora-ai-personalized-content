import os
import shutil
import sys
import tempfile

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BACKEND_DIR = os.path.join(ROOT_DIR, "backend")

if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

# Unit tests must not depend on a running model server.
# Tests that exercise the model path pass a fake backend explicitly.
os.environ["NEXORA_LLM_BACKEND"] = "rules"

# Likewise for the NLI model: tests that need verification pass a fake.
# Real-model accuracy is measured by tools/eval_verification.py.
os.environ["NEXORA_NLI_ENABLED"] = "0"

# Tests use a private copy of the curated knowledge and a throwaway
# index, so uploads in tests never touch the real knowledge/ folder.
_TEST_DIR = tempfile.mkdtemp(prefix="nexora-tests-")
_TEST_KNOWLEDGE = os.path.join(_TEST_DIR, "knowledge")

shutil.copytree(
    os.path.join(ROOT_DIR, "knowledge", "curated"),
    os.path.join(_TEST_KNOWLEDGE, "curated")
)

os.environ["NEXORA_KNOWLEDGE_DIR"] = _TEST_KNOWLEDGE
os.environ["NEXORA_INDEX_PATH"] = os.path.join(_TEST_DIR, "index", "nexora.db")
os.environ["NEXORA_HISTORY_PATH"] = os.path.join(_TEST_DIR, "history.db")
os.environ["NEXORA_LEARNERS_PATH"] = os.path.join(_TEST_DIR, "learners.db")


# ------------------------------------------------------------
# WHO THE TEST CLIENT IS
# ------------------------------------------------------------
# Tests written before accounts save data outside a request (as the local
# learner) and read it through the test client. Their requests run as the
# local learner too. Tests marked real_identity get the real behaviour:
# a guest per browser session, accounts and owner checks (Phase 4).

import pytest  # noqa: E402


def pytest_configure(config):
    config.addinivalue_line("markers", "real_identity: requests get real guest/account identities")
    config.addinivalue_line("markers", "prepared_courses: courses open only once prepared (the real rule)")
    config.addinivalue_line("markers", "event_mode: curated lessons and free lesson order (config.EVENT_MODE)")


@pytest.fixture(autouse=True)
def _requests_as_local_learner(request, monkeypatch):
    if request.node.get_closest_marker("real_identity"):
        yield
        return
    import config as nexora_config
    import identity

    real = identity.set_current
    monkeypatch.setattr(identity, "set_current", lambda learner_id: real(nexora_config.LOCAL_STUDENT_ID))
    yield


# ------------------------------------------------------------
# QUIZZES PREPARED IN ADVANCE
# ------------------------------------------------------------
# A preparation job runs at once on the calling thread in tests (no worker
# thread outliving the test and its temporary databases); tests of the
# worker itself switch it back (tests/test_phase42_quiz_prep.py).

@pytest.fixture(autouse=True)
def _quiz_prep_inline(monkeypatch):
    import quiz_prep
    monkeypatch.setattr(quiz_prep, "INLINE", True)
    yield


def claim_quiz(client, interaction_id, level, new=False):
    """What the page does: reads the preparation state (which prepares the
    quiz when the answer qualifies), then opens the prepared quiz."""
    client.get(f"/learning/quiz/status?interaction_id={interaction_id}&level={level}")
    return client.post("/learning/quiz", json={"interaction_id": interaction_id, "level": level, "new": new})


# ------------------------------------------------------------
# COURSES PREPARED BEFORE PUBLICATION
# ------------------------------------------------------------
# Tests written before course preparation (phases 24-40) exercise the
# lesson flow underneath it: enrolling, generating a lesson on request
# ("Personalize"), linking and completing it. They run with the publication
# rule off; tests marked prepared_courses get the real rule
# (tests/test_phase43_course_prep.py). Preparation jobs run on the calling
# thread in tests.

@pytest.fixture(autouse=True)
def _course_preparation(request, monkeypatch):
    import config as nexora_config
    import course_prep
    monkeypatch.setattr(course_prep, "INLINE", True)
    if not request.node.get_closest_marker("prepared_courses"):
        monkeypatch.setattr(nexora_config, "REQUIRE_PREPARED_COURSES", False)
    # event mode (curated lessons, free order) only in the tests that ask for it
    if not request.node.get_closest_marker("event_mode"):
        monkeypatch.setattr(nexora_config, "EVENT_MODE", False)
    yield
