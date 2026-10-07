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

**Honest status:** the Dockerfile and docker-compose.yml were written for the
submission but have not been built or run, because Docker was not installed on
the development machine. Things to check on first use: the CPU build of torch
installs from the PyTorch index; the NLI model directory is mounted at
`/app/models`; for an NVIDIA GPU, uncomment the `deploy` block of the `ollama`
service and use a CUDA base image for `nexora`.

## Configuration

Environment variables (see `backend/config.py`), for example:

| Variable | Default | |
|---|---|---|
| `NEXORA_OLLAMA_HOST` | `http://127.0.0.1:11434` | Ollama server |
| `NEXORA_LLM_MODEL` | `qwen2.5:3b` | answer model |
| `NEXORA_NLI_DEVICE` | `auto` | `cpu` to keep the verifier off the GPU |
| `NEXORA_HOST` | `127.0.0.1` | bind address (`0.0.0.0` in Docker) |
| `NEXORA_LEARNERS_PATH` | `data/learners.db` | PS4 learner store |
| `NEXORA_STUDENT_ID` | `local-learner` | the learner using this installation |

## Privacy

Learner data stays in `data/learners.db` and `data/history.db` on the machine;
nothing is sent to any external service. Synthetic data is labelled
`synthetic`; imported data carries its `--source` label.
