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
if not real:
    os.environ["NEXORA_LLM_BACKEND"] = "rules"
    os.environ["NEXORA_NLI_ENABLED"] = "0"

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "backend"))

import app as nexora  # noqa: E402

# Test-only switches (never set by the app itself):
#   NEXORA_TEST_LEVEL_DELAY  seconds to wait before each background level,
#                            so "preparing" states can be observed
#   NEXORA_TEST_FAIL_LEVEL   a level whose generation raises an error
#   NEXORA_TEST_DIAGRAM_FAIL diagram extraction raises an error
delay = float(os.environ.get("NEXORA_TEST_LEVEL_DELAY", "0"))
fail_level = os.environ.get("NEXORA_TEST_FAIL_LEVEL")

if delay or fail_level:
    import time
    real_answer = nexora.answer_question

    def answer_question(question, preferences, **kwargs):
        if kwargs.get("shared") is not None and delay:
            time.sleep(delay)
        if preferences.get("level") == fail_level:
            raise RuntimeError(f"test failure for {fail_level}")
        return real_answer(question, preferences, **kwargs)

    nexora.answer_question = answer_question

if os.environ.get("NEXORA_TEST_DIAGRAM_FAIL"):
    import diagram

    def failing_extraction(*args, **kwargs):
        raise RuntimeError("test failure in diagram extraction")

    diagram.from_answer = failing_extraction

if real:
    nexora.warm_up_models()

# NEXORA_TEST_PORT lets two test runs use different ports (default 5001).
nexora.app.run(host="127.0.0.1", port=int(os.environ.get("NEXORA_TEST_PORT", "5001")),
               debug=False, threaded=True)
