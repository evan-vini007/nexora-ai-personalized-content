# ============================================================
# NEXORA - CONFIGURATION
# ============================================================
#
# Every setting can be overridden with an environment variable,
# so the model or backend can be swapped without code changes.

import os


def _env(name, default):
    return os.environ.get(name, default)


ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Knowledge sources: one sub-folder per origin (curated/, user/).
KNOWLEDGE_DIR = _env(
    "NEXORA_KNOWLEDGE_DIR", os.path.join(ROOT_DIR, "knowledge")
)

# Built index. Generated from KNOWLEDGE_DIR, so it is not committed.
INDEX_PATH = _env(
    "NEXORA_INDEX_PATH", os.path.join(ROOT_DIR, "data", "index", "nexora.db")
)

# Passages retrieved per question and given to the model.
EVIDENCE_PER_QUESTION = int(_env("NEXORA_EVIDENCE_PER_QUESTION", "4"))

# Claim verification (natural language inference).
NLI_ENABLED = _env("NEXORA_NLI_ENABLED", "1") == "1"

NLI_MODEL_DIR = _env(
    "NEXORA_NLI_MODEL_DIR",
    os.path.join(ROOT_DIR, "models", "nli-deberta-v3-base-mnli-fever-anli")
)

# "auto" uses the GPU when one is available, else the CPU.
NLI_DEVICE = _env("NEXORA_NLI_DEVICE", "auto")

# Upload limit for user documents.
MAX_UPLOAD_BYTES = int(_env("NEXORA_MAX_UPLOAD_BYTES", str(2 * 1024 * 1024)))

# Answers are written one at a time: how many may wait or run at once for
# one learner, and for one network address (guests are new learners for
# every cleared cookie). Behind a reverse proxy every request has the
# proxy's address: raise the second, or 0 for no limit.
MAX_JOBS_PER_LEARNER = int(_env("NEXORA_MAX_JOBS_PER_LEARNER", "2"))
MAX_JOBS_PER_ADDRESS = int(_env("NEXORA_MAX_JOBS_PER_ADDRESS", "4"))


# "ollama" uses the local model server; "rules" forces the
# rule-based fallback generator (no model required).
LLM_BACKEND = _env("NEXORA_LLM_BACKEND", "ollama")

OLLAMA_HOST = _env("NEXORA_OLLAMA_HOST", "http://127.0.0.1:11434")

LLM_MODEL = _env("NEXORA_LLM_MODEL", "qwen2.5:3b")

# Seconds to wait for a full answer. A 3B model on a laptop GPU
# needs roughly 5-20 s for a long answer; the margin covers a
# cold start, when the model is first loaded into VRAM.
LLM_TIMEOUT = float(_env("NEXORA_LLM_TIMEOUT", "180"))

# Longest wait for the next token before a generation counts as stalled.
LLM_STALL_TIMEOUT = float(_env("NEXORA_LLM_STALL_TIMEOUT", "60"))

# Longest wait for the FIRST token: Ollama answers one request at a time,
# so a request may queue behind another one or behind a cold model load.
LLM_QUEUE_TIMEOUT = float(_env("NEXORA_LLM_QUEUE_TIMEOUT", "300"))

# How long Ollama keeps the model loaded between requests.
LLM_KEEP_ALIVE = _env("NEXORA_LLM_KEEP_ALIVE", "30m")

# Context window. 4096 tokens keeps a 3B Q4 model plus its
# KV cache inside 4 GB of VRAM.
LLM_NUM_CTX = int(_env("NEXORA_LLM_NUM_CTX", "4096"))

# Number of recent answers kept in memory for repeated questions.
ANSWER_CACHE_SIZE = int(_env("NEXORA_ANSWER_CACHE_SIZE", "64"))

# Code in answers is compiled and run in a temporary folder with a time
# limit (backend/code_check.py). "0" keeps the syntax check only.
CODE_EXECUTION = _env("NEXORA_CODE_EXECUTION", "1") == "1"

# Saved questions and their full results (backend/history.py).
HISTORY_PATH = _env("NEXORA_HISTORY_PATH", os.path.join(ROOT_DIR, "data", "history.db"))

# PS4 learner data: students, assessments, engagement, mastery, content
# catalog (backend/learner_store.py). Local only.
LEARNERS_PATH = _env("NEXORA_LEARNERS_PATH", os.path.join(ROOT_DIR, "data", "learners.db"))

# The address other people use to reach this app (printed on certificates
# for verification), e.g. https://learn.example.org. Empty: the address the
# request came in on.
PUBLIC_URL = _env("NEXORA_PUBLIC_URL", "").strip() or None

# The content catalog loaded into an empty learner store.
CATALOG_PATH = _env("NEXORA_CATALOG_PATH", os.path.join(ROOT_DIR, "data", "catalog", "catalog.json"))

# Visual explanations (backend/visuals.py): the time a visual may take
# before a simpler, rule-based picture is used instead.
VISUAL_DEADLINE_S = float(_env("NEXORA_VISUAL_DEADLINE", "90"))

# Courses: curricula authored as JSON files (one per course), loaded into
# a course database at start-up (backend/courses.py).
COURSES_DIR = _env("NEXORA_COURSES_DIR", os.path.join(ROOT_DIR, "data", "courses"))
COURSES_PATH = _env("NEXORA_COURSES_PATH", os.path.join(ROOT_DIR, "data", "courses.db"))

# Course lessons are prepared before publication (backend/course_prep.py):
# a course opens only when every lesson is prepared and verified. "0" (tests
# of the earlier on-demand flow only) lets unprepared lessons be generated
# on open. NEXORA_COURSE_PREP=0 stops the background preparation worker
# from resuming at start-up (jobs stay queued).
REQUIRE_PREPARED_COURSES = _env("NEXORA_REQUIRE_PREPARED_COURSES", "1") != "0"
# Event mode: a course that is not fully prepared can still be studied in
# the lessons that have content (prepared lessons, or curated lessons from
# data/curated/, see curated.py); lessons without content show as "coming
# soon", and lessons with content open in any order. 0 restores the strict
# rules (a course opens only when every lesson is prepared; lessons in order).
EVENT_MODE = _env("NEXORA_EVENT_MODE", "1") != "0"
# In event mode the hours-long background preparation stays paused unless
# NEXORA_COURSE_PREP=1 asks for it (queued jobs are kept for later).
COURSE_PREP_ENABLED = _env("NEXORA_COURSE_PREP", "0" if EVENT_MODE else "1") != "0"

# Administrator pages and endpoints (course preparation, scheduler metrics):
# requests from this machine, or with header X-Nexora-Admin set to this token.
ADMIN_TOKEN = _env("NEXORA_ADMIN_TOKEN", "")

# The student id of the person using this NEXORA installation.
LOCAL_STUDENT_ID = _env("NEXORA_STUDENT_ID", "local-learner")
