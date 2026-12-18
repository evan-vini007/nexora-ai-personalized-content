# NEXORA web app + API (Flask). The language model runs in the separate
# "ollama" service (docker-compose.yml); the NLI verifier runs in this
# container on the CPU (mount a CUDA build of torch for a GPU).
#
# Built and tested with Docker Desktop 29.10 (2026-12-18); see docs/deployment.md.

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    NEXORA_OLLAMA_HOST=http://ollama:11434 \
    NEXORA_HOST=0.0.0.0 \
    NEXORA_NLI_DEVICE=cpu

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
# the other pins as in requirements.txt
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
EXPOSE 5000
CMD ["python", "backend/app.py"]
