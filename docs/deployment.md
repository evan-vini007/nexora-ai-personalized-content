# Deploying NEXORA

NEXORA runs entirely on one machine. Two ways to start it.

## A. Native (tested)

Windows, macOS or Linux with Python 3.12 and [Ollama](https://ollama.com).

```bash
python -m venv .venv
.venv\Scripts\activate                 # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt        # CUDA build of torch: see requirements.txt
pip install psutil pyyaml              # only for tools/eval_recommender.py and docs checks
ollama pull qwen2.5:3b
```

Put the NLI model in `models/nli-deberta-v3-base-mnli-fever-anli/` (see
`models/README.md`). Optional but recommended: the Simple English Wikipedia
index (`python tools/build_index.py --wikipedia <dump>`; about 10 minutes).

```bash
python tools/make_demo_learners.py --load    # optional: synthetic demo learners
python backend/app.py                         # one command: http://127.0.0.1:5000
```

## B. Docker (written, not yet built)

`docker compose up --build` starts Ollama (pulling qwen2.5:3b on first start)
and NEXORA on http://localhost:5000, with `./models` and `./data` mounted.

**Status (2026-12-18):** the image was built with Docker Desktop 29.10 (WSL2)
and run: it answered a question with qwen2.5:3b (203 words, verified,
reliability 68; 300 s, the verifier on the CPU) and the test suite passed
inside it (901 passed, 6 skipped: the image has no Node, so JavaScript in
answers is not run). It was run against the host's Ollama
(`NEXORA_OLLAMA_HOST=http://host.docker.internal:11434`), so the compose
file's own `ollama` service (pulling qwen2.5:3b, ~2 GB) was not exercised.
The image is 2.2 GB. On a slow connection the build may need a second try
(downloads are retried; torch is cached in its own layer). Docker Desktop's
VM can take half the RAM while building: on 16 GB, cap it in
`%USERPROFILE%\.wslconfig` (`[wsl2]` / `memory=4GB`). For an NVIDIA GPU,
uncomment the `deploy` block of the `ollama` service and use a CUDA base
image for `nexora`.

## Configuration

Environment variables (see `backend/config.py`), for example:

| Variable | Default | |
|---|---|---|
| `NEXORA_OLLAMA_HOST` | `http://127.0.0.1:11434` | Ollama server |
| `NEXORA_LLM_MODEL` | `qwen2.5:3b` | answer model |
| `NEXORA_NLI_DEVICE` | `auto` | `cpu` to keep the verifier off the GPU |
| `NEXORA_LLM_QUEUE_TIMEOUT` | `300` | longest wait for the model's first token (Ollama answers one request at a time; a cold load took 100 s) |
| `NEXORA_LLM_STALL_TIMEOUT` | `60` | longest pause between tokens once the answer has started |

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

When the model cannot answer, NEXORA uses its curated notes or an answer quoted
from strong reference passages, both labelled as offline; otherwise it shows the
status above instead of an answer.
| `NEXORA_HOST` | `127.0.0.1` | bind address (`0.0.0.0` in Docker) |
| `NEXORA_LEARNERS_PATH` | `data/learners.db` | PS4 learner store |
| `NEXORA_STUDENT_ID` | `local-learner` | the learner using this installation |

## Privacy

Learner data stays in `data/learners.db` and `data/history.db` on the machine;
nothing is sent to any external service. Synthetic data is labelled
`synthetic`; imported data carries its `--source` label.
