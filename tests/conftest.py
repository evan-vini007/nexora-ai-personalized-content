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
