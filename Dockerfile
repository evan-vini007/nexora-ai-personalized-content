# NEXORA web app + API, served by FastAPI (backend/fastapi_app.py, which
# mounts the Flask app backend/app.py) on port 8000. The language model runs
# in the separate "ollama" service (docker-compose.yml); the NLI verifier runs
# in this container on the CPU (mount a CUDA build of torch for a GPU).
#
# History: an earlier version of this image (Flask on port 5000) was built and
# run with Docker Desktop 29.10 on 2026-12-18. This version (FastAPI on port
# 8000, offline Hugging Face settings, start-up model check) has NOT yet been
# built; see docs/deployment.md, "Status".

FROM python:3.12-slim

# HF_HUB_OFFLINE / TRANSFORMERS_OFFLINE: the NLI model is loaded from the
# mounted models/ folder only; transformers never tries to reach the
# Hugging Face Hub at run time (no outbound requests from the container).
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1 \
    HF_HUB_DISABLE_TELEMETRY=1 \
    NEXORA_OLLAMA_HOST=http://ollama:11434 \
    NEXORA_HOST=0.0.0.0 \
    NEXORA_FASTAPI_PORT=8000 \
    NEXORA_NLI_DEVICE=cpu \
    NEXORA_NLI_MODEL_DIR=/app/models/nli-deberta-v3-base-mnli-fever-anli

WORKDIR /app

# Java (javac/java) lets NEXORA compile and run Java code in answers; DejaVu
# gives certificates a Unicode font for learners' names.
# (downloads are retried: slow or unreliable connections are common)
RUN apt-get -o Acquire::Retries=10 update \
 && apt-get -o Acquire::Retries=10 install -y --no-install-recommends default-jdk-headless fonts-dejavu-core \
 && rm -rf /var/lib/apt/lists/*

# CPU build of torch keeps the image small. Its own layer: a later download
# that fails does not make the next build fetch torch (190 MB) again.
RUN pip install --retries 10 --timeout 120 --index-url https://download.pytorch.org/whl/cpu torch==2.11.0
COPY requirements.txt .
# the other pins as in requirements.txt (torch==2.11.0 is already satisfied
# by the CPU build above); psutil for the Operations page metrics
RUN pip install --retries 10 --timeout 120 -r requirements.txt psutil pyyaml

COPY backend ./backend
COPY frontend ./frontend
COPY knowledge ./knowledge
COPY tools ./tools
COPY data/catalog ./data/catalog
# the courses and the badge rules (docker-compose.yml also mounts data/, which
# then provides them together with the learner databases)
COPY data/courses ./data/courses
COPY data/achievements.json ./data/achievements.json
COPY docs ./docs

# The NLI model (models/) and the knowledge index (data/index) are mounted as
# volumes: see docker-compose.yml and models/README.md.
EXPOSE 8000

# A missing NLI model does not stop the server (the app reports claims as
# "not verified" and POST /api/v1/verify answers 503), but it is said loudly
# at start-up, because PS2 verification needs it.
CMD ["sh", "-c", "if [ ! -f \"$NEXORA_NLI_MODEL_DIR/model.safetensors\" ]; then echo \"WARNING: NLI model not found in $NEXORA_NLI_MODEL_DIR (mounted from ./models). Claim verification and POST /api/v1/verify are unavailable until it is placed there; see models/README.md.\"; fi; exec python backend/fastapi_app.py"]
