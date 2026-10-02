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

if real:
    nexora.warm_up_models()

nexora.app.run(host="127.0.0.1", port=5001, debug=False, threaded=True)
