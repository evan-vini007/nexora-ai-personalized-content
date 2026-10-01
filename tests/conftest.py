import os
import sys

BACKEND_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "backend"
)

if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

# Unit tests must not depend on a running model server.
# Tests that exercise the model path pass a fake backend explicitly.
os.environ["NEXORA_LLM_BACKEND"] = "rules"
