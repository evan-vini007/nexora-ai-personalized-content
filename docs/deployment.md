# Deploying NEXORA

NEXORA runs entirely on one machine. Two ways to start it: native (tested on
the development laptop) or Docker Compose (one command; see "Status").

What every installation needs, whichever way it starts:

| Piece | Where | Needed for | Without it |
|---|---|---|---|
| NLI model | `models/nli-deberta-v3-base-mnli-fever-anli/` (`models/README.md`) | claim verification, `POST /api/v1/verify` | the server starts; claims are "not verified"; `/api/v1/verify` answers **503**; Docker prints a warning at start |
| Language model | Ollama, `qwen2.5:3b` | answers, quizzes, lessons | answers fall back to curated notes / quoted evidence, labelled offline; PS2 and PS4 APIs still work |
| Knowledge index | `data/index/nexora.db` | evidence for verification | curated notes in `knowledge/` are indexed automatically at start; Wikipedia is optional but strongly recommended (much wider evidence) |
| Course lessons | `data/courses.db` (prepared lessons) | opening courses | the 9 courses are listed but open only once their lessons are prepared (hours of model time; Operations page) |

## A. Native (tested)

Windows, macOS or Linux with Python 3.12 and [Ollama](https://ollama.com).

```bash
python -m venv .venv
.venv\Scripts\activate                 # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt        # CUDA build of torch: see requirements.txt
pip install psutil pyyaml              # Operations page metrics; docs checks
ollama pull qwen2.5:3b
```

The NLI model (about 369 MB), into `models/nli-deberta-v3-base-mnli-fever-anli/`
(the file list is in `models/README.md`). With `huggingface_hub`, installed
with transformers:

```bash
python -c "from huggingface_hub import snapshot_download; snapshot_download('MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli', local_dir='models/nli-deberta-v3-base-mnli-fever-anli', allow_patterns=['config.json','model.safetensors','tokenizer.json','tokenizer_config.json','special_tokens_map.json','added_tokens.json','spm.model'])"
```

This is a one-time setup download; the server itself never downloads
(set `HF_HUB_OFFLINE=1` and `TRANSFORMERS_OFFLINE=1` to make sure).

Optional, recommended: the Simple English Wikipedia index (about 10 minutes):

```bash
# https://dumps.wikimedia.org/simplewiki/latest/simplewiki-latest-pages-articles.xml.bz2
python tools/build_index.py --wikipedia data/dumps/simplewiki-latest-pages-articles.xml.bz2
```

Start:

```bash
python tools/make_demo_learners.py --load    # optional: synthetic demo learners (labelled synthetic)
python backend/fastapi_app.py                 # http://127.0.0.1:8000  (API docs: /docs)
```

`python backend/app.py` serves the same app without the typed endpoints on
port 5000 (fallback).

## B. Docker Compose (one command)

```bash
# once: the NLI model in ./models (see A); optionally the index in ./data/index
docker compose up --build
```

Then open http://127.0.0.1:8000 (API docs: http://127.0.0.1:8000/docs).

What happens:

1. `ollama` starts its server, waits until it answers, then pulls the model
   (`NEXORA_LLM_MODEL`, default `qwen2.5:3b`, about 1.9 GB) into the named
   volume `ollama`; a failed pull is retried every 10 s. It reports
   **healthy only when the model is installed** (`ollama show`), with a 30-minute
   start period for the first download. Later starts reuse the volume.
2. `nexora` (built from the `Dockerfile`: python:3.12-slim, CPU build of
   torch, JDK for Java code checks) starts when `ollama` is healthy, runs
   `backend/fastapi_app.py` on port 8000 and prints a warning if the NLI model
   is missing. Its healthcheck asks `GET /api/v1/health` (200 whenever the
   server runs; component states are in the body).
3. `./models` is mounted read-only at `/app/models`, `./data` at `/app/data`
   (learner databases, the index, `secret.key`, courses): data stays on the
   host and survives rebuilds.

| Setting | Value | Why |
|---|---|---|
| Port | `127.0.0.1:8000:8000` | loopback of the host only: learner data is not exposed to the network (`docs/security.md`, S6) |
| `mem_limit` nexora | `4g` (`NEXORA_MEM_LIMIT`) | PS4 footprint ≤ 4 GB RAM; the NLI model on the CPU, the recommender and code runs fit inside it (to be confirmed by a run) |
| `mem_limit` ollama | `4g` (`OLLAMA_MEM_LIMIT`) | qwen2.5:3b Q4 on the CPU with a 4096-token context (to be confirmed by a run) |
| `pids_limit` nexora | 1024 | generated code runs in this container; on Linux only its memory is limited per run |
| `no-new-privileges` | on | defence in depth |
| `HF_HUB_OFFLINE`, `TRANSFORMERS_OFFLINE` | `1` (Dockerfile) | no Hugging Face requests from the container |
| `NEXORA_ADMIN_TOKEN` | empty | from the host, requests come from the Docker network, not 127.0.0.1: the Operations page and `/api/v1/admin/*` need this token (header `X-Nexora-Admin`) |

Both caps together need a Docker VM with at least about 8 GB plus overhead.
Docker Desktop's WSL2 VM may take half the RAM by default; cap or raise it
in `%USERPROFILE%\.wslconfig` (`[wsl2]` / `memory=10GB`). For building only,
`memory=4GB` was enough for the earlier image.

Variants:

* **The host's Ollama instead of the compose service** (for example with a GPU):
  `NEXORA_DOCKER_OLLAMA_HOST=http://host.docker.internal:11434 docker compose up --build --no-deps nexora`
  (`--no-deps` skips waiting for the `ollama` service).
* **No network at the venue and no model in the volume yet**: the `ollama`
  service cannot become healthy. Start NEXORA alone with
  `docker compose up --no-deps nexora`: PS2 verification and PS4
  recommendations work; answers fall back to curated notes.
* **NVIDIA GPU for Ollama**: uncomment the `deploy` block of the `ollama`
  service. For the verifier on the GPU, use a CUDA base image and torch build
  for `nexora`.
* **Course preparation** is paused in the container by default
  (`NEXORA_COURSE_PREP=0` in docker-compose.yml): on a CPU-only container it
  would keep the model busy for hours. Set `NEXORA_COURSE_PREP=1` to resume it.

### Status

| Item | State |
|---|---|
| Earlier image (Flask, port 5000) | built and run with Docker Desktop 29.10 (WSL2) on 2026-12-18 against the host's Ollama: it answered a question with qwen2.5:3b (203 words, verified, reliability 68; 300 s, the verifier on the CPU); the test suite passed inside it (901 passed, 6 skipped: no Node in the image); image 2.2 GB |
| This version (FastAPI on 8000, healthchecks, memory caps, offline HF settings, start-up warning) | **verified 2026-12-21** for the `nexora` service: `docker compose build nexora` (3 min, layers cached) and `docker compose up -d --no-deps nexora` with `NEXORA_DOCKER_OLLAMA_HOST=http://host.docker.internal:11434` (the host's Ollama, so qwen2.5:3b was not downloaded again). The container became `healthy`; the verifier (CPU) was warm 217 s after start; `/api/v1/health` reported every component ok, including the generator through the host's Ollama. Over HTTP in the container: `/api/v1/recommend` p95 281.5 ms, `/api/v1/verify` p95 6.78 s, max 7.31 s (`evaluation/bench_api-2026-12-21-docker.md`; Docker Desktop's VM had 12 CPUs and 3.8 GB) |
| Compose `ollama` service (pull, healthcheck on the installed model) | **not verified**: not run, to avoid downloading the 1.9 GB model a second time on this machine |
| Memory cap of `nexora` (4 GB) | **verified**: `docker stats` 1.50 GiB after warm-up, 2.56 GiB after the benchmark (limit shown 3.825 GiB: the VM's memory) |
| `pids_limit` with Java code checks | **not verified** |

Not verified: the full `docker compose up --build` with the `ollama` service on
a clean machine.

## Configuration

Environment variables (see `backend/config.py`), for example:

| Variable | Default | |
|---|---|---|
| `NEXORA_HOST` | `127.0.0.1` | bind address (`0.0.0.0` inside Docker; the published port stays on the host's loopback) |
| `NEXORA_FASTAPI_PORT` | `8000` | port of `backend/fastapi_app.py` |
| `NEXORA_OLLAMA_HOST` | `http://127.0.0.1:11434` | Ollama server (keep it local: prompts contain learners' questions) |
| `NEXORA_LLM_MODEL` | `qwen2.5:3b` | answer model |
| `NEXORA_LLM_BACKEND` | `ollama` | `rules`: no model at all (curated notes and evidence only) |
| `NEXORA_NLI_DEVICE` | `auto` | `cpu` to keep the verifier off the GPU |
| `NEXORA_NLI_MODEL_DIR` | `models/nli-deberta-v3-base-mnli-fever-anli` | verifier folder |
| `NEXORA_LLM_QUEUE_TIMEOUT` | `300` | longest wait for the model's first token (Ollama answers one request at a time) |
| `NEXORA_LLM_STALL_TIMEOUT` | `60` | longest pause between tokens once the answer has started |
| `NEXORA_LEARNERS_PATH` | `data/learners.db` | PS4 learner store |
| `NEXORA_STUDENT_ID` | `local-learner` | the learner using this installation |
| `NEXORA_CORS_ORIGINS` | the local addresses | browser origins allowed cross-origin |
| `NEXORA_ADMIN_TOKEN` | none | admin routes from other addresses (header `X-Nexora-Admin`) |
| `NEXORA_CODE_EXECUTION` | `1` | `0`: code in answers is never run (use on any server other people reach) |
| `NEXORA_COURSE_PREP` | `1` | `0`: do not resume queued course preparation at start |

## Is the local model working?

`GET /api/v1/health?deep=1` (or the status at the bottom of the sidebar)
reports the generator's state:

| State | Meaning | Fix |
|---|---|---|
| `ready` | Ollama answers, the model is installed (`generation: ok` with `deep=1`) | — |
| `busy` | Ollama is reachable but slow; requests queue | wait |
| `service_unreachable` | nothing answers at `NEXORA_OLLAMA_HOST` | start Ollama |
| `model_missing` | the model in `NEXORA_LLM_MODEL` is not installed (`installed_models` lists what is) | `ollama pull <model>` |
| `rules_mode` | `NEXORA_LLM_BACKEND=rules` | unset it |

`components.verifier.status` is `unavailable` when the NLI model is missing.
The overall `status` is `ok` when the verifier, knowledge base and learner
store are ready (the generator is not required for verify and recommend).

## Privacy

Learner data stays in `data/` on the machine; nothing is sent to any external
service (`docs/security.md`). Synthetic data is labelled `synthetic`;
imported data carries its `--source` label. An official dataset must be
deleted after the evaluation: `docs/security.md`, S8.
