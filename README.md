# Nexora

**A local AI tutor that checks its own answers.** Nexora answers
educational questions in the learner's level and style, then breaks its
answer into individual factual claims, checks each claim against a local
knowledge base, corrects or removes what the evidence contradicts, and
shows exactly which parts are supported, uncertain or wrong.

Everything runs on the local machine: no hosted AI service is used.

Around the tutor, NEXORA is a **learning platform**: 9 structured courses
(200 lessons) whose lessons the AI writes for the learner's level and
verifies; lesson quizzes, module and final assessments graded on the
server; a knowledge graph that recommends what to learn next; daily
streaks and badges earned from real activity; guest learning or an
account; and a PDF certificate with a QR code for every completed course,
verifiable by anyone. See [Using NEXORA](#using-nexora).

Built for **HackWithAMYPO 2026**, combining two problem statements in one
loop:

**PERSONALIZE → RECOMMEND → GENERATE → VERIFY → EXPLAIN → ASSESS → ADAPT**

| | Problem statement | In NEXORA |
|---|---|---|
| **PS4** | AI-powered personalized content suggestion engine | learner profiles, topic mastery (0-1), gap detection on a prerequisite graph, ranked next resources with a reason each, learning path, data ingestion, `POST /api/v1/recommend`, `GET /api/v1/students/{id}/mastery`, **Learning Path** page |
| **PS2** | AI hallucination detection and reliability scoring | claim extraction, source verification (local knowledge base + given context, local NLI model), contradiction detection (evidence and self-consistency), reliability, confidence, hallucination probability, verdict, accept / review / reject, flagged spans with evidence, `POST /api/v1/verify`, **Reliability Score** page |
| Both | The loop | the recommender chooses *what* to learn; the generator writes *how* (personalized); PS2 decides *whether* it can be trusted; a quiz measures understanding; the result updates mastery and the next recommendations and answers |

```
question → understanding → evidence → answer (streamed live)
         → claims → verification against evidence → self-correction
         → code run / maths recomputed → reliability → validation report
         → quiz → mastery → recommendations
```

Documents: [quick start](#quick-start) ·
[official endpoints](#official-endpoints) ·
[architecture](docs/architecture.md) ([diagram](docs/architecture.png)) ·
[model and technique card](docs/model_card.md) ·
[API (OpenAPI)](docs/openapi.yaml) · [deployment](docs/deployment.md) ·
[security and privacy](docs/security.md) · [one-page summary](docs/summary.md) ·
[judge guide](NEXORA_JUDGE_GUIDE.md) · [demo script](docs/demo_script.md) ·
[evaluation](evaluation/README.md) · [compliance audit](NEXORA_COMPLIANCE_AUDIT.md)

## Quick start

### Requirements

* Windows, macOS or Linux, Python 3.12
* [Ollama](https://ollama.com) for the answer model (or Docker, which runs it for you)
* Optional, for code checks: a JDK (`javac`, `java`) and Node.js
* 16 GB RAM; an NVIDIA GPU with 4 GB is enough (the answer model and the
  verifier share it). CPU-only works, more slowly. Close other heavy
  applications for a demo.

### 1. Setup (native)

```bash
python -m venv .venv
.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt   # see the file for the CUDA build of torch
pip install psutil pyyaml         # Operations page metrics

ollama pull qwen2.5:3b            # the answer model, about 1.9 GB
```

**Verification model** (required for PS2; about 369 MB) into
`models/nli-deberta-v3-base-mnli-fever-anli/`, as listed in
[models/README.md](models/README.md). A one-time download, for example:

```bash
python -c "from huggingface_hub import snapshot_download; snapshot_download('MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli', local_dir='models/nli-deberta-v3-base-mnli-fever-anli', allow_patterns=['config.json','model.safetensors','tokenizer.json','tokenizer_config.json','special_tokens_map.json','added_tokens.json','spm.model'])"
```

**Knowledge index**: curated notes and your documents are indexed
automatically on start. Simple English Wikipedia is optional but strongly
recommended (about 10 minutes):

```bash
# https://dumps.wikimedia.org/simplewiki/latest/simplewiki-latest-pages-articles.xml.bz2
python tools/build_index.py --wikipedia data/dumps/simplewiki-latest-pages-articles.xml.bz2
```

**Demo learners** (optional, PS4): synthetic learners and four personas
(`demo-new`, `demo-weak`, `demo-intermediate`, `demo-advanced`), loaded
through the ingestion pipeline and labelled `synthetic`:

```bash
python tools/make_demo_learners.py --load
```

### 2. Run (native)

```powershell
# PowerShell, in the project folder (the venv activated or not)
.\.venv\Scripts\python.exe backend\fastapi_app.py     # http://127.0.0.1:8000   (API docs: /docs)
```

macOS/Linux: `.venv/bin/python backend/fastapi_app.py`. The Flask app alone
(`backend/app.py`, port 5000) is a fallback without the typed endpoints.

Open http://127.0.0.1:8000. The bottom of the sidebar shows **Loading
local models…** for up to about a minute after start, then **Ready ·
qwen2.5:3b**. Wait for "Ready" before the first question.

### 3. Run with Docker (one command)

```bash
# once: the NLI model in ./models (step 1); optionally the index in ./data/index
docker compose up --build
```

Starts `ollama` (pulls qwen2.5:3b on the first start; healthy once the model
is installed) and `nexora` (FastAPI on http://127.0.0.1:8000, 4 GB RAM cap,
`./models` and `./data` mounted). Details, variants (host Ollama, offline,
GPU) and the verification status of the Docker setup:
[docs/deployment.md](docs/deployment.md).

### 4. Real learner data (PS4)

```bash
python tools/ingest_learning_data.py --dir export/ --source amypo --dry-run   # check and count only
python tools/ingest_learning_data.py --dir export/ --source amypo             # the five official files
python tools/ingest_learning_data.py --purge amypo                            # delete the dataset afterwards
```

Formats and column aliases are in the script; any subset of files may be
given (`--topics` adds a prerequisite graph; `topic_mastery.csv` of the
official set is a reference for evaluation, never a substitute for computed
mastery). The data stays in `data/learners.db`; `--purge` deletes the
dataset's learners and rows and compacts the file
([docs/security.md](docs/security.md), S8).

### 5. Event edition (on by default)

Fully preparing a course with the local model takes hours, so for live
demonstrations NEXORA runs in **event mode** (`NEXORA_EVENT_MODE=1`, the
default):

* Every course in the catalogue can be started now. A lesson has content
  when it was prepared and verified by the pipeline, or when it has a
  **curated** lesson in `data/curated/<course>.json` (written by the team,
  stored locally and labelled *Curated, not AI-verified*). Lessons without
  either show as **Coming soon** and cannot be opened.
* Opening a prepared or curated lesson makes **no model call**: the text,
  slides and activity are read from disk and the databases.
* Lessons with content open in any order. To complete one, the learner
  views all its slides (when it has any) and answers its learning activity
  correctly (a prepared lesson takes it from its verified quiz). Progress is
  saved in `data/learners.db` and survives a refresh or restart.
* Background course preparation stays paused (`NEXORA_COURSE_PREP=0`);
  queued jobs are kept. Set `NEXORA_COURSE_PREP=1` to resume it after the
  event.
* The catalogue API reports these courses as `EVENT_READY`; a course is
  `FULLY_PREPARED` (published) only when every lesson passed the pipeline.
  Curated content never counts toward that.

| Course | Lessons | With content | With slides |
|---|---|---|---|
| Java Programming | 29 | 26 (25 prepared + 1 curated) | 20 |
| Python Programming | 25 | 6 curated | 2 |
| C Programming | 21 | 6 curated | 1 |
| C++ Programming | 23 | 6 curated | 0 |
| DBMS | 20 | 6 curated | 1 |
| Full-Stack Development | 23 | 6 curated | 2 |
| Object-Oriented Programming | 17 | 6 curated | 1 |
| Operating Systems | 22 | 6 curated | 2 |
| UI/UX Design | 20 | 6 curated | 3 |

Start it as in step 2 (`.\.venv\Scripts\python.exe backend\fastapi_app.py`).
Ask AI, quizzes and Content Verification still use Ollama; when the model
is not running they show a message, and the course pages keep working.
`NEXORA_EVENT_MODE=0` restores the strict rule (a course opens only when
every lesson is prepared, lessons in order). The browser check of the event
journey is `python tools/ui_test/event_scenarios.py`.

Settings are environment variables; the main ones are under
[Configuration](#configuration).

## Official endpoints

The contract is [docs/openapi.yaml](docs/openapi.yaml); the running server
documents itself at http://127.0.0.1:8000/docs. Examples (bash; in
PowerShell use `curl.exe` and escape the inner quotes, or `Invoke-RestMethod`):

**PS2: `POST /api/v1/verify`** → `reliability_score`, `hallucination_probability`,
`verdict` (trustworthy / partially_reliable / misleading / fabricated),
`flagged_spans` (text, reason, classification, evidence, source reference,
explanation), `claims`, `citations`.

```bash
curl -s -X POST http://127.0.0.1:8000/api/v1/verify -H "Content-Type: application/json" \
     -d '{"response_text": "Water boils at 50 degrees Celsius at sea level.", "source_context": ["At sea level, water boils at 100 degrees Celsius."]}'
```

**PS4: `POST /api/v1/recommend`** → ranked `recommendations` (content_id,
title, score, reason, kind, factors) and `ranking` {model, version}.

```bash
curl -s -X POST http://127.0.0.1:8000/api/v1/recommend -H "Content-Type: application/json" \
     -d '{"student_id": "demo-weak", "top_k": 5, "context": {"current_topic": "recursion"}}'
```

**PS4: mastery and the adaptive plan**

```bash
curl -s http://127.0.0.1:8000/api/v1/students/demo-weak/mastery
curl -s "http://127.0.0.1:8000/api/v1/students/demo-weak/adaptive-plan?goal=recursion"   # added in this phase
```

**Health**

```bash
curl -s http://127.0.0.1:8000/api/v1/health
```

`POST /analyze/content` (FastAPI) runs the same check as `/api/v1/verify`;
the official endpoint is `/api/v1/verify`. The full list of `/api/v1`
routes is under [API v1](#api-v1).

## Measured results

All results are on **our own test sets** (internal results); the official
PS2 benchmark and PS4 dataset were not available. Details:
[evaluation/README.md](evaluation/README.md) and
[docs/model_card.md](docs/model_card.md).

| Measure | Result | Source |
|---|---|---|
| PS2 detection, 54 labelled responses: accuracy / precision / recall / FPR | 0.977 / 1.00 / 0.958 / 0.00 (0 of 20 correct responses flagged); flagged-span precision 1.00. The set was used while tuning earlier phases | `evaluation/ps2_responses_v2-2026-12-21-integrated.md` |
| PS2 detection, 24 labelled responses | 0.958 / 1.00 / 0.929 / 0.00 | `evaluation/ps2_responses_v1-2026-12-21-integrated.md` |
| PS2 calibration of hallucination_probability (54 set) | ECE 0.041, Brier 0.029: descriptive only (few items per bin); the scores are heuristic, not calibrated probabilities | same file |
| PS2 citation checks | 37 unit tests (`tests/test_phase48_ps2_citations.py`); real check: "(2031)" flagged malformed, an unknown DOI left unverified (not called fabricated) | — |
| PS2 `/api/v1/verify` latency over HTTP, p95 (max) | GPU 0.74 s (0.76 s); CPU 3.10 s (3.59 s); in Docker (CPU) 6.78 s (7.31 s). All under 10 s once the verifier is warm (30 s after start on this CPU, 217 s in Docker); a request sent during warm-up waits for it | `evaluation/bench_api-2026-12-21-{gpu,cpu,docker}.md` |
| PS4 NDCG@10 / P@5, 300 synthetic learners | 0.513 / 0.369 vs popularity 0.096 / 0.062 (before this phase 0.493 / 0.338). Replay: captured completion rate 0.450 vs popularity 0.126 (lift 3.56). Synthetic: not evidence of real learning gains | `evaluation/ps4_recommender_synthetic-2026-12-20-integrated.md` |
| PS4 `/api/v1/recommend` latency over HTTP, p95 | 70.9 ms (server with GPU verifier), 65.1 ms (CPU), 281.5 ms (Docker); 500/300/200 requests, all contract checks passed | `evaluation/bench_api-2026-12-21-*.md` |
| PS4 recommend-only process RSS (limit 4 GB) | 42.8 MB peak | `evaluation/bench_memory-2026-12-21-recommend-only.md` |
| Full server RSS (whole NEXORA, verifier loaded) | CPU 2.23 GB peak; GPU 1.69 GB peak (GPU memory not counted; Windows private bytes 3.6 / 4.8 GB); Docker 2.56 GiB | `evaluation/bench_memory-2026-12-21-{cpu,server-gpu}.md` |
| Automated tests | see `FINAL_NEXORA_COMPLIANCE_REPORT.md` (1116 passing at `51f1fa4`) | `pytest` |

## What it does

| Step | How |
|---|---|
| Understanding | Rules detect intent (definition, comparison, coding, maths, statement to fact-check, …); the local model classifies domain and difficulty |
| Evidence | Keyword search (SQLite FTS5, BM25) over curated notes, Simple English Wikipedia (157,745 articles) and documents you upload |
| Answer | Local model (`qwen2.5:3b` via Ollama), personalised by level (depth), style (framing) and interests (examples); revised once if it misses a required table, code block or length |
| Claims | The answer is split into factual claims; stories, instructions, code and sentences about the answer's own code are set aside, each with a reason |
| Verification | A local NLI model (DeBERTa-v3, trained on MNLI, FEVER and ANLI) compares each claim with evidence sentences: supported, likely supported, uncertain, contradicted or not verified |
| Self-correction | Strongly contradicted sentences are rewritten from the evidence (the rewrite must itself be supported) or removed; unsupported absolute wording is qualified |
| Code & maths | Code blocks are compiled and run in an isolated temporary folder (Python, Java, JavaScript; 10 s limit). The question's maths is solved independently with SymPy, the answer's result compared and every written step recomputed |
| Visual explanation | With the Visual style (or on request, for any saved answer or lesson) the answer is drawn in the format that suits the concept: hierarchy, pipeline, timeline, table split, memory layout, layers, comparison, cycle, user journey, flowchart or concept map. Every label must be worded in the answer, or it is left out; when nothing can be drawn, the answer's key ideas are shown. See [Visual explanations](#visual-explanations) |
| Reliability | Expected share of correct claims, reported next to verification confidence (how much the evidence could decide). Explained in [RELIABILITY.md](RELIABILITY.md) |

Every number on the dashboard is computed from the claim verdicts. Claims
with no evidence are never shown as supported.

## The interface

A dashboard with a collapsible sidebar (an icon rail on desktop, a
drawer with a menu button on phones and tablets) and one page per
feature:

| Page | What it shows |
|---|---|
| **Home** (start page) and **Explore Courses** | Introduction, course and topic search, categories, beginner courses; the catalogue with filters; one page per course (see *Courses*) |
| **Question Generation** | Question box, personalization controls (level, style, interests; always visible, with *Save as default*), the live pipeline while an answer is produced, the answer (with the Visual style, its visual explanation: zoom, fit, full screen and a text version; other styles offer one on request), and a short summary linking to the analysis pages |
| **Hallucination Detection** | The selected answer's overall finding, every claim with its verdict and evidence, code and maths checks, self-correction, and the evidence passages |
| **Reliability Score** | Gauge, verification confidence, verdict breakdown, the factors behind the score and warnings |
| **Learning Path** (PS4) | Ranked next resources with the reason for each and its ranking factors, the learning path (prerequisites in order) and topic mastery; any learner in the store can be viewed (synthetic demo learners are labelled) |
| **My Progress** | The learner profile, a knowledge map of everything studied, quiz history, repeated mistakes, improvement over time (see below) |
| **Content Verification** | Paste text from any source (another AI tool, a website, notes, a textbook): every factual claim checked against the local evidence, classified, explained, with corrections only where the evidence supports one (see *Content verification*) |
| **Operations** (administrators) | Course preparation (state per course, lessons ready, failures and why, *Prepare*), the local model's scheduler per priority, queues, CPU, RAM, GPU and model loading time (see *Scheduling*) |
| **History** | Every saved question, newest first, with search, open (on any page), delete and clear-all with confirmation |
| **About** | What NEXORA is, and *This installation*: the answer model, verifier, knowledge base, code execution and saved history of the running server |

All pages show the same **selected interaction**. It is part of the URL
(`#/reliability?id=…`), so switching pages, refreshing or reopening the
browser shows the same answer. Opening a saved question shows exactly
what was produced then; nothing is regenerated.

**History** is saved by the server in `data/history.db` (SQLite), once
per completed answer, with the full analysis. The sidebar's (collapsible) recent
questions and the History page read the same data.

| Endpoint | |
|---|---|
| `GET /history?q=&limit=` | saved questions, newest first; `q` matches every word |
| `GET /history/<id>` | one saved interaction, exactly as it was returned |
| `DELETE /history/<id>` | delete one |
| `DELETE /history` with `{"confirm": true}` | delete all |

`/generate`, `/adapt` and `/generate/stream` save the finished answer
and return its `interaction_id`; a failed generation is not saved.

**Stop generating.** While an answer is produced, *Stop generating*
replaces the Generate button. It stops the work on the server, not just
the page: the local model stops writing (the request to Ollama is
closed), no further learning level starts, and verification, checks and
scoring of the unfinished level are not run. Levels that had already
finished stay saved and viewable; the others are marked as stopped, and
if none had finished nothing is saved. The page is free for a new
question at once, and nothing late from the stopped question can replace
the new one.

| Endpoint | |
|---|---|
| `POST /generate/cancel` with `{"job_id"}` | stop a running generation (the id is the first event of `/generate/stream`; closing the stream stops it too) |
| `POST /visuals` with `{"interaction_id", "level"}` | a visual explanation for one level of a saved answer, made from the saved text and saved with it; `{diagram, saved}` (`saved: true` when it was already there). 404 for another learner's answer, 409 for a level that has no answer |

## Using NEXORA

A learner's way through the platform, from the first visit:

1. **Home** (the start page): search courses and topics, or **Explore
   Courses** to filter the 9 courses by category and level. No account is
   needed: the first visit gets a guest learner whose progress is kept in
   that browser.
2. **A course page** shows its objectives, curriculum, milestones and
   rules. **Enroll**, then **Start** the first lesson.
3. **A lesson** is written by the local AI for your level, checked
   against evidence (claims marked supported, uncertain or contradicted)
   and saved; **Show a visual explanation** draws it. **Test your
   understanding** gives a 5-8 question quiz on that lesson. **Mark lesson
   complete** opens the next lesson.
4. When a module's lessons are completed, its **module assessment**
   (prepared in the background from what you studied) unlocks the next
   module. After every module, the **final assessment** completes the
   course.
5. **My Learning** lists your courses, the current lesson of each and
   recommendations with their reasons; **Achievements** shows the streak
   (one qualifying activity a day: a lesson completed, a quiz or an
   assessment submitted), the activity calendar and badges.
6. **Sign up** (top right) to keep everything on any browser of this
   installation: what you did as a guest can be brought along. Keep the
   8 recovery codes shown once: there is no e-mail reset.
7. A completed course shows **Your certificate**: issue it, download the
   PDF and share the verification link or QR code. **Profile** lists
   courses, results, strong and weak topics, badges and certificates, and
   holds the display name (printed on certificates), avatar and time zone
   (for streak days).
8. Under **AI Learning**, the **Content Generator** answers any question at
   three levels with the full verification shown on **Hallucination
   Detection** and **Reliability Score**; **Learning Path** and **My
   Progress** follow topics learned outside the courses.

Teachers and maintainers: courses are JSON files in `data/courses/`
(validated at start-up, see [Courses](#courses)); badges and the daily
goal are in `data/achievements.json`.

## Configuration

Environment variables, all optional:

| Variable | Default | |
|---|---|---|
| `NEXORA_HOST` | `127.0.0.1` | address to listen on (`0.0.0.0` to serve a network; port 5000) |
| `NEXORA_FASTAPI_PORT` | `8000` | port of the FastAPI server (`backend/fastapi_app.py`) |
| `NEXORA_CORS_ORIGINS` | the local addresses | browser origins allowed to call the FastAPI endpoints cross-origin (comma-separated) |
| `NEXORA_PUBLIC_URL` | the address the page was opened on | the address other people use, printed on certificates for verification |
| `NEXORA_HTTPS` | `0` | `1` behind HTTPS: session cookies are sent over HTTPS only |
| `NEXORA_SECRET_KEY` | a random key in `data/secret.key`, created once | signs the session cookie; set the same value on every server of one installation |
| `NEXORA_LLM_MODEL` | `qwen2.5:3b` | the Ollama model (`NEXORA_OLLAMA_HOST`, default `http://127.0.0.1:11434`) |
| `NEXORA_LLM_BACKEND` | `ollama` | `rules`: no model at all (curated notes and evidence only) |
| `NEXORA_NLI_ENABLED` / `NEXORA_NLI_DEVICE` | `1` / `auto` | the claim verifier, and `cpu` or `cuda` |
| `NEXORA_CODE_EXECUTION` | `1` | `0`: syntax checks only, code in answers is never run |
| `NEXORA_CODE_MEMORY_MB` | `512` | memory one run of code from an answer may use |
| `NEXORA_VISUAL_DEADLINE` | `90` | seconds a visual may take before the simpler fallback |
| `NEXORA_MAX_JOBS_PER_LEARNER` / `NEXORA_MAX_JOBS_PER_ADDRESS` | `2` / `4` | answers one learner / one network address may have waiting or being written at once (they are written one at a time); more get "wait". Behind a reverse proxy every request has the proxy's address: raise the second, or `0` for no limit |
| `NEXORA_HISTORY_PATH`, `NEXORA_LEARNERS_PATH`, `NEXORA_COURSES_PATH` | `data/*.db` | where the databases live |
| `NEXORA_REQUIRE_PREPARED_COURSES` | `1` | a course opens only when every lesson is prepared and verified; `0` (tests of the earlier flow only) writes unprepared lessons on open |
| `NEXORA_EVENT_MODE` | `1` | event edition: courses open in the lessons that have prepared or curated content, others are "coming soon" ([5. Event edition](#5-event-edition-on-by-default)); `0`: the strict rule |
| `NEXORA_COURSE_PREP` | `0` in event mode, else `1` | `1`: the server resumes queued course preparation at start-up; `0`: jobs stay queued |
| `NEXORA_ADMIN_TOKEN` | none | the Operations page and `/api/v1/admin/*` answer requests from this computer, or with the header `X-Nexora-Admin` set to this token |
| `NEXORA_DEBUG` | `0` | Flask debug mode (never on a shared network) |

## Data, backups and privacy

Everything stays on this computer, in `data/`:

| File | Holds |
|---|---|
| `data/history.db` | answers, quizzes and quiz results (each with its learner) |
| `data/learners.db` | accounts (scrypt password hashes), sessions (token hashes), enrollments, lesson progress, assessments, mastery, streak days, badges, certificates |
| `data/courses.db` | the catalogue, synced from `data/courses/*.json` at start-up, and the **prepared lessons** (text of all three levels, verification results, slide decks, lesson quizzes): hours of model time, so back it up |
| `data/secret.key` | the session signing key |

To back up an installation, stop the app and copy `data/` (the
databases, `secret.key`, `courses/` and `achievements.json`). None of
these files is in git. No learner data is sent anywhere: the language
model and the verifier run locally, and the only outgoing requests are
the ones you make (model downloads).

## Security

The full static review, with severities, open items and the PS4
data-handling procedure, is [docs/security.md](docs/security.md).

* Every record belongs to one learner (an account, a guest, or the
  pre-account learner of this computer) and is read and changed only by
  that learner: answers, quizzes, assessments, learning paths, course
  progress and certificate PDFs of others are simply not found (tested
  route by route in `tests/test_phase32_security.py`).
* Scores, progress, streaks, badges and certificates are computed on the
  server from graded records; the page cannot report them. Quizzes and
  assessments are graded on the server, once.
* Passwords: scrypt, at least 10 characters, common passwords refused;
  login attempts rate-limited per name and per address. Sessions are
  random tokens stored as hashes, in an HttpOnly, SameSite=Lax cookie
  (Secure with `NEXORA_HTTPS=1`). Requests that change data and carry the
  session cookie from another site are refused.
* Responses carry `X-Content-Type-Options: nosniff`, `X-Frame-Options:
  DENY`, `Referrer-Policy: same-origin` and a Content-Security-Policy that
  forbids framing, plugins and foreign form targets. Failures show the
  learner a plain sentence; details go to the server log only.
* Code in answers runs in a temporary folder with a time limit and a
  minimal environment. Python runs under an audit hook
  (`backend/code_guard.py`): it can read and write only its own folder
  (plus reading the Python installation and the system fonts), and
  cannot start processes, open sockets, or call ctypes or the registry
  itself. JavaScript runs under Node's permission model (`--permission`:
  reads only its folder, no writes, no child processes). Java has no
  sandbox of its own, so its compiled class files are read before a run
  and it is not run if they use files, the network, reflection, method
  handles, native code, threads, class loaders or the environment (the
  class file names every class and method used, however the source spelt
  it). Every run is one process with a memory limit
  (`backend/code_limits.py`: a Windows job object of 512 MB,
  `NEXORA_CODE_MEMORY_MB`, that may not start other processes; on Linux an
  address-space limit, tested in the Docker image). Escape attempts and memory bombs
  are tested in `tests/test_phase37_security_audit.py`.
* For more than one computer, run NEXORA behind HTTPS (a reverse proxy)
  with `NEXORA_HTTPS=1`, and on a server other people can reach set
  `NEXORA_CODE_EXECUTION=0` (syntax checks only) unless you trust everyone
  who can ask questions.

## Demo script (about 5 minutes)

The buttons under the question box fill in each of these. After each
answer, open **Hallucination Detection** and **Reliability Score** from the
sidebar; every page shows the same answer.

1. **Fact-check a claim**: *TCP is always faster than UDP.* The statement
   itself is marked contradicted, with the exact evidence sentence; the
   answer opens with a verdict.
2. **Compare TCP & UDP**: watch the pipeline steps light up as the
   backend completes them and the answer appear word by word; the
   comparison table's cells are checked one by one.
3. **Write code**: *Write binary search in Java.* The code is compiled
   (and run when it has a `main`); **Code & Maths Checks** shows valid
   syntax / compiled / ran separately, with the output.
4. **Solve an equation**: *Solve 2x + 3 = 11.* SymPy solves it
   independently; the final result and every written step are checked.
   A wrong result is flagged above the answer.
5. **Photosynthesis** with the *Story-based* style, then **Adapt
   Content** with *Advanced*: same facts, different depth and framing.
6. Open **Reliability Score**: the gauge, verification confidence,
   verdict bar, and *Why this score*. On **Hallucination Detection**,
   expand any claim's **Evidence**.
7. Open **History**, search for a question and reopen it: the saved
   answer and analysis come back without regenerating.
8. **Add your own reference document** (.md or .txt, on the
   Hallucination Detection page) and ask about it.

Answers take about 30-60 s end to end on a laptop GPU; the answer starts
appearing after a few seconds and the checks finish while it is read.

## FastAPI server

`backend/fastapi_app.py` is one server for everything: typed endpoints with
request/response models, validation, consistent errors and OpenAPI
documentation, and the web app (`backend/app.py`) mounted under it, so the
pages, streamed answers, accounts and courses work exactly as with Flask.
The typed endpoints run the same code as the web app (its views, called
in-process with the request's session cookie and address), so the pipeline
exists once.

| Method | Path | What it does |
|---|---|---|
| GET | `/health` | the model, verifier and knowledge base: ready or not |
| POST | `/generate` | a personalised answer at three levels, verified, with its reliability |
| POST | `/adapt` | the same with a one-click change (`simpler`, `practical`, `story`, `visual`) |
| POST | `/analyze/input` | a learner's statement on its own: wording signals + evidence check |
| POST | `/analyze/content` | any answer text: claims checked, verdict, flagged spans |
| GET | `/docs`, `/redoc`, `/openapi.json` | the API, documented and testable in the browser |
| | everything else | the web app (`/`, `/generate/stream`, `/api/v1/...`, accounts, ...) |

Example (PowerShell):

```powershell
$body = @{ topic = "Java recursion is 100% guaranteed to be faster than loops and can never cause memory problems."
           preferences = @{ level = "beginner"; style = "simple"; interests = @() } } | ConvertTo-Json
Invoke-RestMethod -Uri http://127.0.0.1:8000/generate -Method Post -ContentType "application/json" -Body $body
```

The answer keeps the **learner's input** apart from the **answer's own
reliability**:

```jsonc
{
  "status": "success",
  "topic": "Java recursion is 100% guaranteed ...",
  "preferences": {"level": "beginner", "style": "simple", "interests": []},
  "input_claim_analysis": {                 // the learner's statement
    "claim_detected": true, "risk": "MEDIUM",
    "issues": ["1 input claim(s) use unusually strong certainty.",
               "1 input claim(s) make absolute performance claims.",
               "1 input claim(s) contain numerical information requiring verification."],
    "evidence_check": {"status": "CONTRADICTED", "evidence": {"text": "Recursion is not always faster than iteration. ..."}}
  },
  "reliability_score": 90, "risk_level": "LOW",   // the answer, from its own verified claims
  "selected_level": "beginner",
  "variants": {"beginner": {"content": {"content": "Verdict: Inaccurate. ..."}, "claims": {...}, "reliability": {...}},
               "intermediate": {...}, "advanced": {...}},
  "interaction_id": "..."
}
```

Invalid requests get **422** with the same shape as every other error:

```json
{"status": "error", "message": "topic: enter a question or topic",
 "errors": [{"field": "topic", "message": "Value error, enter a question or topic"}]}
```

Status codes: 200 success · 422 invalid request · 429 too many answers being
written for this learner/address · 503 local model or verifier unavailable ·
500 unexpected (the message never shows internal details).

Wording signals in `input_claim_analysis` and `/analyze/input` are a
**screening** ("strong certainty detected"), not a fact check. Whether a
claim is true is decided by the evidence check: the NLI verifier against the
knowledge base, which reports supported, contradicted, uncertain or not
verifiable.

CORS: the app is served by the same server, so it needs none. Browsers on
`http://127.0.0.1:8000`, `localhost:8000` and the Flask ports may call the
API cross-origin with credentials; in production set `NEXORA_CORS_ORIGINS`
to the site's own `https://` address (comma-separated).

Tests: `tests/test_phase39_fastapi.py` (unit, no model server needed) and
`python tools/check_fastapi.py` (the final-round Tests 1-7 with the real
models, results in `evaluation/fastapi_checks.md`). The browser tests run
through it with `NEXORA_TEST_SERVER=fastapi`.

## API v1

| Endpoint | |
|---|---|
| `GET /api/v1/health` | components (verifier, generator, knowledge base, learner store) |
| `POST /api/v1/verify` | `{"response_text", "source_context": [...]}` → reliability_score, hallucination_probability, verdict, decision, flagged_spans, claims |
| `POST /api/v1/recommend` | `{"student_id", "top_k", "context": {"current_topic"}}` → ranked recommendations, each with score and reason, plus the learning path |
| `GET /api/v1/students/{id}/mastery` | topic mastery, gaps, mastered topics |
| `GET /api/v1/students/{id}/adaptive-plan?goal=` | adaptive plan: diagnostic, gaps, sequence (learn / reinforce / skip / advance), next recommendations (added in this phase) |
| `PUT /api/v1/students/{id}` | learner profile |
| `POST /api/v1/students/{id}/assessments` | record a score; mastery is recomputed |
| `POST /api/v1/students/{id}/engagement` | record content accessed |
| `GET /api/v1/content` | the content catalog |
| `GET /api/v1/courses?q=&category=&level=` | the course catalogue, searched (courses and the lessons inside them) and filtered |
| `GET /api/v1/courses/{id}` | one course: modules, lessons, milestones, assessment and certificate rules |
| `POST /api/v1/courses/{id}/enroll` | enroll (idempotent: 201 the first time, then 200) |
| `GET /api/v1/courses/{id}/progress` | lesson and module states, progress, milestones, final assessment, next activity |
| `POST /api/v1/courses/{id}/lessons/{module}/{lesson}/start` with `{"interaction_id"}` | link the generated AI lesson (409 locked, 422 no lesson content) |
| `POST /api/v1/courses/{id}/lessons/{module}/{lesson}/open` with `{"preferences"}` | your lesson, a verified cached copy saved as yours, or `{"status": "generate", "question"}` |
| `POST /api/v1/courses/{id}/lessons/{module}/{lesson}/complete` | complete a studied lesson (409 when not studied or locked) |
| `GET /api/v1/me/courses` | the learner's enrolled courses with progress and next step |
| `GET /api/v1/courses/{id}/certificate` | whether the certificate can be issued (`ready`, `needs_account`, `not_completed`, `not_offered`) or the issued one |
| `POST /api/v1/courses/{id}/certificate` | issue it (201, then 200 with the same one; 403 for a guest, 409 when not completed) |
| `GET /api/v1/me/certificates` | the learner's certificates and completed courses still waiting for one |
| `GET /api/v1/me/certificates/{cid}/pdf` | the PDF (its owner only) |
| `GET /api/v1/certificates/{cid}` | public verification: name, course, completion date |

Full specification: [docs/openapi.yaml](docs/openapi.yaml).

```bash
curl -s -X POST http://127.0.0.1:8000/api/v1/recommend -H "Content-Type: application/json" \
     -d '{"student_id": "demo-weak", "top_k": 5, "context": {"current_topic": "recursion"}}'
```

## Evaluation

Measured, not asserted: see [evaluation/README.md](evaluation/README.md).

* **PS2** (`tools/eval_ps2.py`, 24 labelled responses we wrote; not the official
  benchmark): hallucination detection precision 1.00, recall 0.86, false-positive
  rate 0.00; flagged-span precision 0.95, recall 0.84; latency p95 3.4 s.
* **PS4** (`tools/eval_recommender.py`, 300 synthetic learners, temporal split):
  NDCG@10 0.49 against 0.23 for a mastery-gap baseline, 0.10 popularity, 0.07
  random; Precision@5 0.34 vs 0.16; p95 latency well under 1 s; ~23 MB. Synthetic
  data: see the caveat in the report.
On 40 claims written after all tuning, the verifier marked 94% of its
"supported" and 100% of its "contradicted" verdicts correctly (first run;
after a safety fix it marks no false claim as supported, at the cost of
more "uncertain" verdicts). End to end, 25 of 27 questions from the
project brief passed every automatic check with qwen2.5:3b.

```bash
pytest                                             # unit tests (no models needed)
python tools/ui_test/scenarios.py                  # the pages in headless Chrome (no models needed)
python tools/ui_test/multilevel_scenarios.py       # the three learning levels in the browser
python tools/ui_test/diagram_scenarios.py          # Visual-style diagrams in the browser
python tools/ui_test/visual_scenarios.py           # every visual format, phone width, visuals on request
python tools/ui_test/assessment_scenarios.py       # assessments, lesson quiz, recommendations in the browser
python tools/ui_test/achievement_scenarios.py      # streak chip, Achievements page, badges in the browser
python tools/ui_test/certificate_scenarios.py      # certificate: sign up, issue, PDF, profile, verification page
python tools/ui_test/platform_audit.py             # every page at 4 widths: overflow, contrast, names, tap targets
python tools/ui_test/course_scenarios.py           # catalogue, search, course page
python tools/ui_test/progress_scenarios.py         # enrollment, lessons, modules, milestones
python tools/ui_test/lesson_scenarios.py           # the lesson page
python tools/ui_test/account_scenarios.py          # guests, sign up, import, log in, profile
python tools/ui_test/verification_scenarios.py     # verification results reach the pages
python tools/check_certificate_pdf.py              # sample certificate PDFs; their QR codes decoded
python tools/check_course_assessments.py --final   # course assessments with the real local models
python tools/check_visuals.py                      # visual formats and timings with the real local model
python tools/ui_test/stop_scenarios.py             # Stop generating in the browser
python tools/ui_test/learning_scenarios.py         # quiz, profile, knowledge map in the browser
python tools/ui_test/ps4_scenarios.py              # Learning Path, PS2 report, the loop in the browser
python tools/eval_verification.py --set holdout_v2  # verifier accuracy (claims)
python tools/eval_ps2.py                           # PS2 response-level benchmark
python tools/eval_recommender.py --generate        # PS4 ranking vs baselines (synthetic)
python tools/eval_end_to_end.py                    # full pipeline, real models
python tools/e2e_loop.py                           # the whole PS2+PS4 loop, real models
```

## Courses

NEXORA has a catalogue of structured courses: Java, Python, C, C++,
Full-Stack Development, UI/UX Design, DBMS, Operating Systems and
Object-Oriented Programming (9 courses, 200 lessons). **Home** introduces
the platform and searches courses and topics; **Explore Courses** filters
by category and level; each course page shows what you will learn, the
prerequisites, the curriculum (modules, lessons and their objectives),
milestones, assessment rules and the certificate rule. Browsing needs no
account.

Each course is one JSON file in `data/courses/` (structure and
objectives only). At start-up `backend/courses.py` validates every file
(unique ids, modules that require only earlier modules, milestones that
name real modules, sensible pass marks and attempts, prerequisite courses
that exist) and syncs it into `data/courses.db`; an invalid file is
reported and skipped, an unchanged one is left alone. To add a course,
add a file: the pages and the API pick it up. Estimated times are
computed, not authored: lesson minutes, plus 10 min per lesson quiz,
15 min per module assessment and 45 min for the final assessment.

Lesson bodies are not stored in the files: they are **prepared before the
course is published** (see *Prepared courses*), so a student never waits
for a lesson to be written.

### Prepared courses

A predefined course is taught from lessons written, verified, illustrated
and quizzed **before** any student opens it (`backend/course_prep.py`);
Ask AI stays on demand, since there the student asked for that answer.

For every lesson, one background job: `QUEUED` -> `GENERATING` (the same
pipeline as every answer, all three levels, default style, no interests)
-> `VERIFYING` (the publication check: every level written by the local
model and verified, none found misleading or fabricated after correction,
at most 2 statements held back, no offline fallback) ->
`PREPARING_VISUALS` (a slide deck when a picture helps) ->
`PREPARING_ASSESSMENTS` (the lesson quiz at the course's level, every quiz
check kept) -> `READY`. `FAILED` after 3 attempts (retried after 60 s, the
reason kept); `STALE` when the lesson's definition (question, objectives,
level) changed: never served, prepared again. A course is **published**
only when every lesson is `READY` for its current definition; until then
the catalogue says *Preparing: x of y lessons written and verified*, the
course page shows the curriculum but no Enroll button, and the server
refuses enrolment (`409`, reason `preparing`).

Opening a prepared lesson copies it into the learner's history and links
it, at the learner's level: no model call. Its prepared quiz becomes the
learner's READY quiz when it was made for that level; for another level
the quiz is prepared for the learner in the background. **Personalize to
my interests** writes, on request, a version adapted to the learner's
interests and style (the earlier on-demand flow; another learner's copy
with the same preferences is reused). Records survive restarts; interrupted
jobs are queued again when the server starts.

Priority: course preparation is the lowest (P4, see *Scheduling*): a job
starts only after nothing of higher priority has run for 3 s, its model
calls wait for learners, and a question asked meanwhile stops it at once;
the lesson is queued again 20 s later with no attempt counted.

Prepare courses from the Operations page, `POST /api/v1/admin/course-prep/<id>`,
or `python tools/prepare_courses.py java-programming [--all]` (in its own
process, into `data/courses.db`; per-lesson timings in
`evaluation/course_prep-<id>.json`). Run one preparation process at a time:
duplicate jobs are prevented within a process, and across processes a
finished job writes only if the record is still its own (compare-and-set),
so a second process can waste model time but cannot corrupt a lesson.

Measured preparing Java with qwen2.5:3b (`evaluation/course_prep-java-programming.json`):
24 of 29 lessons READY (17 on the first attempt) after about 5 hours of
background runs in 22-minute chunks, so **Java is not published yet**.
A ready lesson took 214-634 s (median 321 s; 2.1 h of model time for the
24); 20 got a slide deck (5-7 slides), 22 a prepared quiz (3-8
questions, 12 of them short quizzes); across their three levels 404 claims
were supported, 654 had insufficient evidence, none was left contradicted
and 17 statements were held back. The 5 lessons still failing (arrays,
try-catch, checked-unchecked, custom-exceptions, reading-files) are refused
for their Java code: an example that does not compile (an unreported
IOException, a symbol not found) or that throws when run. Preparing them
surfaced and fixed five problems: retries reusing a cached answer,
self-contradictions not handled, teaching fragments compiled one by one,
fragments without their imports, and a verifier tokenizer error.

### Slides

Some lessons are understood better with a picture; those get a short deck
(`backend/slides.py`), the others are read as text. A deck is built only
when the lesson yields a structured, grounded picture (hierarchy,
pipeline, timeline, table split, memory, layers, comparison, cycle,
journey, flowchart: `visuals.build_visual`; a generic concept map is not
enough) and at least 4 slides with content. Every slide is cut from the
verified lesson (its sections, lists, code, tables and summary) or the
curriculum (title, objectives); the picture's labels are grounded in the
lesson text. Kinds, used only when the lesson has the material: title,
objectives, concept, diagram, steps, example (with code), comparison
table, practical application, quick revision.

The viewer (lesson page) has previous/next, slide *n of N*, a progress
bar, dots to revisit any slide, and records each slide seen
(`POST .../lessons/<m>/<l>/slides {"slide": n}`, `slide_progress` in
`learners.db`). A lesson with a deck can be marked complete only after
every slide was seen (`409 slides_not_seen`); opening the deck is not
enough. Lessons without a deck complete as before.

### Progress

Enroll on a course page (free, saved on this computer; accounts come
later). `backend/progress.py` derives everything from records in
`data/learners.db`:

* **Lessons** open in order inside a module; the first modules open on
  enrollment. *Start lesson* opens the **lesson page**
  (`#/lesson?c=&m=&l=`), where NEXORA's AI engine writes the lesson from its
  own question (title, module and objectives) at your level, style and
  interests - the same pipeline as every answer: evidence, generation,
  claim verification, correction and reliability. The page streams the
  lesson as it is written, has a working *Stop*, shows the verification
  verdict with a link to the full check, offers the other levels as they
  finish in the background, and keeps running while you use other pages.
  The written lesson is linked to the course lesson at once; *Mark lesson
  complete* follows after studying it. A lesson can be completed only after its AI lesson was
  generated (a "no explanation" fallback does not count) - never by a
  click alone. Completion is not mastery: mastery comes only from quiz and
  assessment scores.
* **Modules** are completed when every lesson is completed and the
  module assessment is passed; a module opens when every module it
  requires is completed.
* **The final assessment** opens when every module is completed, with
  the course's attempt limit and wait between attempts; passing it
  completes the course.
* **Progress** counts every requirement once (each lesson, each module
  assessment, the final assessment). Milestones show when they were
  achieved; the next activity says why it is next; the remaining time
  uses the same estimate as the course page.

**Verified-lesson cache**: a lesson that the local model wrote completely
and NEXORA verified is kept (`lesson_cache` in `data/courses.db`, keyed by
the exact lesson question and the level, style and interests). The next
learner with the same preferences gets a copy saved to their own history
and linked to their progress, at once (measured: 0.15 s instead of 143 s
to write it). Never cached: offline fallbacks, unverified answers, answers
still being written, answers in which the verifier found contradicted
claims (misleading or fabricated), and answers adapted to one learner's
quiz results (they could reveal that learner's mistakes).
Editing a lesson's title or objectives changes its question, so the old
entry is no longer used.

**My Learning** lists your courses with progress and the current lesson,
and *What to learn next*; Home shows *Recommended for you* and *Continue
learning*.

### Assessments

* **Lesson quiz**: under every course lesson, the same quiz as under any
  answer (5-8 checked multiple-choice questions, widened with a connected
  topic when the lesson is too short). Its score also counts for that
  lesson's mastery.
* **Module and final assessments** (`backend/course_assessments.py`,
  page `#/assessment?c=&m=` or `&final=1`). The rules are shown first:
  questions, pass mark, attempts and wait (final), what it covers. The
  questions are written for you from the lessons you studied, aligned
  with the curriculum: for each lesson objective the fact of your lesson
  that matches it best is asked first, so every objective is covered
  before any lesson gets a second question. A module assessment spreads
  over its lessons; the final over every module (each at least once),
  extra questions going to the lessons you are weakest in. Facts asked in
  your last two attempts are used last.
* They go through the quiz checks (validation, duplicates, NLI key check
  against your lessons, blind re-answer), a few questions per model call,
  with one replacement round, in the background: the page shows progress,
  and you can leave and come back. An assessment is **never shortened**:
  with fewer verified questions than the course's count it is not offered,
  and it can be prepared again. An unsubmitted assessment is reopened, not
  re-rolled.
* **Graded on the server**: the pass, the attempt count and the wait are
  progress.py's; a score per lesson updates mastery; the result names the
  lessons to revise and shows each question's explanation.

### Knowledge graph and recommendations

`backend/knowledge_graph.py` builds a graph from every curriculum in
`data/courses/` (nothing is hand-wired): courses, modules, lessons (with
objectives, minutes, difficulty and role), concepts (the lessons' topic
tags) and assessments, linked by *contains*, *prerequisite* (lesson order
and module requirements), *covers*, *assesses*, *applies* (applied modules
to the modules they build on) and *related* (lessons of different courses
with similar titles, objectives and concepts, TF-IDF cosine >= 0.22).
Difficulty comes from the course level and the module's place in it.

Recommendations are built from the graph and your own records only:
revise a lesson whose results are below 60% (first when what comes next
builds on it), an assessment that is ready, the next lesson, a related
lesson of another course once you mastered one (>= 80%, and within your
level), or, before any course, courses that need nothing before them.
Each comes with its reason. Mastered lessons are never recommended, and a
recommendation shown several times without being acted on moves down.
The course page lists its lessons' connections to other courses.

## Streaks and achievements

`backend/achievements.py`, page **Achievements** (`#/achievements`) and the
streak chip in the top bar.

* **What counts**: completing a course lesson, submitting a quiz with
  every question answered, submitting a module or final assessment.
  Opening pages, reloading, asking questions or generating answers never
  counts.
* **From records**: every activity is read from its stored record (lesson
  progress, quiz attempts, assessment attempts), one event per record, so
  nothing is counted twice, and a restored or merged record comes back
  while a deleted one drops out.
* **Local days**: an activity keeps the calendar date it had in the
  learner's time zone when it was first seen (an account's own time zone,
  otherwise the browser's, otherwise UTC); a later time-zone change does
  not move old days. A day counts once however many activities it has.
* **Streaks**: the current streak is the run of consecutive active days
  ending today, or yesterday while today is still open (the chip then
  says to learn today to keep it). A missed day ends it; there is no
  streak freeze. The page shows current and longest streak, today's goal
  (one qualifying activity), a 26-week activity calendar, milestones (3,
  7, 14, 30, 100 days), badges and recent activity.
* **Badges** are configured in `data/achievements.json` (one rule each:
  a metric of verified records at least N, for example lessons completed,
  quizzes submitted, perfect scores, module assessments passed, courses
  completed, longest streak). A badge is awarded once, with the date its
  requirement was met, and kept; locked badges show how to earn them and
  how far along you are. Earned badges also appear on the profile.
* Guests keep their streak in their browser's guest session; an account
  keeps it on any device (an account merge moves it, keeping the earlier
  award date).

## Certificates

`backend/certificates.py`. A certificate is issued by the server, never
by the page, and only when all of these hold:

* the course is **completed in the learner's records**: every lesson
  completed, every module assessment passed and the final assessment
  passed (`progress.py`);
* the course offers a certificate (`"certificate": {"available": true}`
  in its `data/courses/*.json`, the default);
* the learner has an **account** (a guest is asked to sign up or log in
  and bring the guest's learning along, after which the certificate can
  be issued).

On the course page a completed course shows **Your certificate**: the name
it will carry (the account's display name, which is frozen once issued)
and **Issue my certificate**. A course gets one certificate per learner;
asking again returns the same one. Each has a random id such as
`NXC-7K2D-9QFM-3XHT` (60 random bits) and the completion date in the
learner's time zone.

* **PDF** (reportlab, A4 landscape): the learner's name, the course, the
  completion date, the id and a QR code with the verification address.
  Only its owner can download it. A Unicode font of the computer is used,
  and for a name in another script the font that has its letters.
* **Verification** is public: `/verify/<id>` (or `/verify` to type an id;
  case, spaces and O/0, I/L/1 mix-ups are forgiven) shows the name, the
  course and the date, nothing else of the learner, and says plainly when
  no certificate has the id. `GET /api/v1/certificates/<id>` gives the same
  as JSON.
* The verification address printed on the PDF is `NEXORA_PUBLIC_URL` when
  set (the address other people can reach, e.g.
  `NEXORA_PUBLIC_URL=https://learn.example.org`), otherwise the address the
  app was opened on (e.g. `http://localhost:5000`, which only works on
  this computer).
* Certificates are listed on the profile and reached from My Learning.

`python tools/check_certificate_pdf.py` renders sample certificates (a
long course title, accented, Tamil and Chinese names), opens them in
Chrome's PDF viewer and decodes each QR code with OpenCV.

## Guests, accounts and profiles

No one has to sign up. The first visit of a browser gets a **guest**
learner (a random id in a signed, HttpOnly, SameSite=Lax session cookie):
answers, quizzes, learning paths and course progress are saved under it in
that browser. **Log in / Sign up** at the top right creates an account
(`backend/accounts.py`), so the same learning is there on any browser using
this installation; certificates require one.

* **Passwords** are hashed with scrypt (werkzeug) and never stored or
  logged in plain text; at least 10 characters, not a common or trivial
  password. **Sessions** are random tokens of which only the SHA-256 is
  stored: logging out deletes the token, changing the password ends every
  other session. **Recovery**: there is no e-mail server, so sign-up shows
  eight one-time recovery codes (stored hashed) to reset a forgotten
  password; new codes can be made from the profile.
* **Limits**: five failed log-ins or recovery attempts per username per 15
  minutes (twenty per address); the error never says whether the username
  or the password was wrong. A state-changing request that carries the
  session cookie from another site is refused (the public API without the
  cookie stays usable from other origins).
* **Every record belongs to one learner** (`backend/identity.py`): answers
  and quizzes (an `owner` column in `history.db`), learning paths, course
  progress, assessments and mastery (keyed by learner in `learners.db`).
  Another learner's records answer 404, and the PS4 student API answers 403
  for another app learner (the synthetic demo learners stay open). Work on
  a background thread keeps the identity of the request that started it;
  only that learner can stop a running generation.
* **Moving learning into an account**: after signing up or logging in,
  NEXORA offers to move the guest's learning into the account, and - once
  for the whole installation - the learning saved before accounts existed.
  Nothing moves unless chosen; when a course is in both, its progress is
  combined (the better state of each lesson) after confirmation; mastery
  is recomputed from the moved evidence, never copied.
* **Profile** (`#/profile`, `GET /api/v1/me/profile`): name, avatar and time
  zone (editable), password and recovery codes, courses in progress and
  completed, assessment and quiz history, topic strengths, areas to revise,
  recent activity and the next action - all from stored records.

The session signing key is `NEXORA_SECRET_KEY`, or a random key created
once in `data/secret.key`. Set `NEXORA_HTTPS=1` when serving over HTTPS to
mark the cookie Secure.

| Endpoint | |
|---|---|
| `GET /api/v1/auth/me` | guest or account; for an account, what can be imported |
| `POST /api/v1/auth/signup` | `{username, password, display_name, timezone?}` → logged in, recovery codes (shown once) |
| `POST /api/v1/auth/login` · `/logout` | log in / out (401 on wrong credentials, 429 when limited) |
| `POST /api/v1/auth/password` | `{current_password, new_password}`; other sessions end |
| `POST /api/v1/auth/recover` | `{username, recovery_code, new_password}`; the code works once |
| `POST /api/v1/auth/recovery-codes` | `{password}` → new codes |
| `PUT /api/v1/auth/profile` | `{display_name?, avatar?, timezone?}` |
| `GET` / `POST /api/v1/auth/import` | what can be moved; `{sources: ["guest", "local"], confirm?}` (409 asks to confirm combined courses) |
| `GET /api/v1/me/profile` | the profile page data |

## Visual explanations

A visual is made from the finished answer, by `backend/visuals.py`:

1. **Format.** The local model chooses the format that explains the
   concept best and says why. Structural cues in the question and answer
   (*extends*, *vs*, *burst time*, *stack and heap*, *layers*...) decide
   when the model is not available, and are tried first when the model
   settles for a generic flowchart or concept map.
2. **Draft.** The model fills a JSON schema for that format: a parent
   class and its subclasses, inputs → steps → outputs, processes on a
   time axis, a table and the tables it splits into, memory regions,
   layers, two things side by side, the steps of a cycle, or the stages
   of a user journey with how the user feels.
3. **Grounding.** Every label must be worded in the answer (timeline
   numbers too); unsupported labels are removed and listed, and a draft
   that invents too much is not used. A hierarchy whose parent is the
   topic itself (*Inheritance in Java* above *Animal*) is drafted again
   with its names limited to the things the answer names.
4. **Fallback, never blank.** If the format cannot be drawn, the answer's
   flowchart or concept map is used, and if that fails too, a card of the
   answer's own headings and key terms.

Visuals are SVG drawn in the browser (`nexora-visual.js`), with zoom, a
text version and a note on what grounding removed. On a phone the picture
keeps a readable size and scrolls inside its own box.

**Time limit.** A visual has `NEXORA_VISUAL_DEADLINE` seconds (90). Every
model call it makes is given the time left, queue wait included; a call
that reaches it ends with its own *deadline* error, which, unlike a model
timeout, does not make the rest of the request give up on the model. With
`qwen2.5:3b` on a 4 GB GPU, `tools/check_visuals.py` measured a median
of 7.0 s and a maximum of 12.4 s over nine concepts, none over the limit.

Answers in other styles, and course lessons, offer **Show a visual
explanation**: the picture is made from the saved answer
(`POST /visuals`), saved with it, and shown again without asking when the
answer is reopened.

## Learning loop: profile, quizzes, knowledge map

Under every answer, **Test your understanding** opens a multiple-choice
quiz on that answer (`quiz.py`): 5 to 8 questions, 4 options each, one
correct. An answer whose ready levels state fewer than five distinct facts
has no quiz. When an answer has its five facts but only 3 or 4 questions
pass every check, they are offered as a short quiz rather than none; fewer
than 3 is no quiz.

* **Prepared in advance** (`backend/quiz_prep.py`): as soon as an answer
  qualifies, its quiz is written and checked in the background (every
  check kept: validation, repeats, the NLI key check, the blind
  re-answer) and stored. The button appears only when a checked quiz is
  `READY`; opening it reads it from storage (no model call on the
  request), and the next quiz on the answer is prepared at once. No
  timer and no spinner: until then the card is simply not shown.
* **States**, per learner, answer and level, enforced on the server
  (`GET /learning/quiz/status`): `NOT_ELIGIBLE` (fewer than five facts),
  `QUEUED`, `PREPARING`, `READY`, `FAILED` (retried after 30 s, at most 3
  attempts per content version; each retry asks first about other facts
  than the ones whose questions failed), `STALE` (the answer's material
  changed: the old quiz is never served, a new one is prepared).
* **Content versions**: a quiz is stored with a hash of its material; a
  finished job writes only if the record still has that hash and is still
  its job (compare-and-set), so an older job never overwrites a newer
  quiz. One job per answer and level at a time (no duplicates). Records
  survive refreshes and restarts; interrupted jobs are queued again at
  start-up.
* **Lessons first** (`backend/priority.py`): preparation is the lowest
  priority at the local model. A job starts only when no answer or lesson
  is being written and no learner is waiting, and its model calls pause
  while one is; so it never delays a lesson.
* **Material**: the level the learner read first, then the answer's other
  levels that are ready (the same question, already written and
  verified). Questions and their checks use only this material; no
  connected-topic lesson is written to reach five facts.
* **Measured** with qwen2.5:3b (`tools/check_quiz_prep_timing.py`,
  `evaluation/quiz_prep_timing-run*.json`; three questions asked back to
  back, each as soon as the previous answer was complete). Opening a
  ready quiz: 103-552 ms over 6 quizzes (HTTP, the stored quiz). Final
  version (run 3): all 3 quizzes READY, 5-7 questions, 48-99 s of
  preparation each, ready 301-654 s after their answer was complete,
  because they waited for the next answers to be written and one in two
  first attempts failed the checks and was retried. Not instant after an
  answer: the button appears when the quiz is ready. Before the two fixes
  of this round, runs 1 and 2 ended with 1 and 2 of 3 quizzes ready (the
  replacement round never ran in the background, since its time limit
  counted the pauses for lessons; retries repeated the same facts).
* **Weak points**: on **My Progress**, every topic that needs practice has
  **Practise**: a quiz on the facts the learner answered wrongly there, each
  asked again from another angle (`POST /learning/quiz/weak`), recorded on
  that topic like any quiz (real model: 3 questions on 3 missed facts in
  28 s, `tools/check_weak_quiz.py`).

1. **Facts.** The answer is split into its distinct facts (sentences;
   repeats such as a Key Takeaways list, meta sentences and stated
   misconceptions left out). Each question is assigned its own fact, so
   questions cover different parts of the answer.
2. **5 questions in one call.** The difficulty mix follows the answer's
   level (one step easier if the learner's recent results on the topic
   were below 50%, one step harder at 80% or more); question kinds rotate
   (concept, understanding, application, scenario, cause and effect,
   comparison, practical use).
3. **Normalize, then validate, each question on its own.** Options as a
   list or `{"A": ...}`; the key as a letter, an index or the option's
   text, under `correct_answer`, `answer`, `correct`, ...; a reply cut off
   by the token limit keeps its complete questions. Then: 4 distinct,
   non-empty options, exactly one correct, no true/false or "all of the
   above", related to the answer, and not the same question as another
   one (compared on content words, options and correct answers; not on
   the model's concept label).
4. **Key checks.** The NLI model must find the key supported by the
   answer (and, for "which is true" or "what is the difference"
   questions, no second option supported too); the model, answering again
   without the key, must pick it.
5. **Only invalid questions are replaced:** one more call, one new
   attempt each (plus 2 spare) on the unused facts least like those
   already asked (a restated fact gives the same question). With 5 valid questions the
   quiz is complete; questions 6-8 are added only when the answer has
   more distinct facts and the quiz is still quick. No other retries.

Measured with qwen2.5:3b on 7 real answers: 6 gave 5 valid questions in
42-84 s (the NLI model on the CPU); the TCP vs UDP comparison passed in
one run (7 questions) and failed in another, with ambiguous
"difference" questions. The answer key stays on the server; the quiz is
graded there and counted once (a repeated submission returns the stored
result).

The result updates the **learner profile** and **knowledge map** on the
*Learning Intelligence* page. Both are derived on every read from two
recorded event types (`learning.py`): the questions asked and the
submitted quizzes. Topic states: *Learning* (studied, not tested),
*Strong* (80%+ correct in the last two quizzes), *Developing* (50-79%),
*Needs practice* (below 50%), *Not started* (suggested as a next topic
after a quiz). Recommendations follow from these states and quote the
results they rest on. With no data, the page says so instead of showing
numbers.

The loop closes in the next answer: a question on a topic with quiz
results tells the model which points the learner missed (and which they
know well), and the answer header says *Adapted to your quiz results*.

Learning data is stored in the history database (`data/history.db`,
tables `study_events`, `quizzes`, `quiz_attempts`); clearing the history
keeps it, *Reset profile* deletes it.

| Endpoint | |
|---|---|
| `GET /learning` | profile, knowledge map and recommendations |
| `DELETE /learning` with `{"confirm": true}` | reset learning data |
| `GET /learning/quiz/status?interaction_id=&level=` | the preparation state of the answer's quiz (`NOT_ELIGIBLE`, `QUEUED`, `PREPARING`, `READY`, `FAILED`, `STALE`); queues one when the answer qualifies |
| `POST /learning/quiz` with `{"interaction_id", "level", "new"?}` | the unfinished quiz on one answer, or (with `new`, or none open) the prepared quiz from storage; `409` with the state when none is `READY` (nothing is written on the request) |
| `GET /learning/quiz/latest?interaction_id=&level=` | the latest quiz on an answer, with its result if submitted |
| `GET /learning/quiz/<id>` | one quiz (no key before submission) |
| `POST /learning/quiz/<id>/submit` with `{"answers": {question id: option}}` | grade, record and return the result (with the learning path, when the answer is on one) |
| `POST /learning/path` with `{"interaction_id", "path_id"?, "topic_id"?}` | the answer's place in its learning path (made by the local model for a new subject); the topic is marked learned |
| `GET /learning/paths` · `GET /learning/paths/<id>` | the learner's paths: topics, progress, milestones, mastery, recommendation |
| `POST /learning/paths/<id>/assessment` with `{"kind", "new"?}` | a cumulative assessment (`topic_check`, `module`, `challenge`, `final`) once its milestone is reached; 409 while locked |

### Learning journeys

Every answered question becomes a step in a learning path for its subject
(`backend/paths.py`). The first question on a subject asks the local model
for the whole module: 8-12 topics in learning order, each with its
prerequisites, a kind (core, enrichment, advanced) and one sentence on how
it builds on what came before. The model sees the learner's level, the
topics they already learned and their weak topics, so the path fits them.
Nothing is hard-coded per subject. Later questions on the subject are
placed on the stored path by their words, with no model call.

* **Progress** = learned topics / topics in the path. A topic is learned
  when the learner has an answer on it.
* **Milestones** unlock cumulative assessments: 20% Topic Check, 50% Module
  Assessment, 75% Challenge Assessment, 100% Final Assessment (each needs
  at least two learned topics).
* **Assessments** follow a hidden blueprint: one question per studied
  topic (spread over the path when there are more than 8), then extra
  questions on the weakest topics, 5-8 in all. Questions are written from
  the learner's own answers and checked like quiz questions (validation,
  duplicates, NLI key check, blind re-answer). One writing round and at
  most one replacement round keep it to about 90 seconds.
* **Mastery** per path topic comes from assessment and quiz scores
  (recency-weighted, starting from the learner's level, as in
  `mastery.py`); below 0.6 a topic is marked for revision.
* **Recommendation**, in this order: a missing prerequisite of the topic
  being studied; a weak topic; a topic that builds directly on the one
  just studied; the next core topic; enrichment; advanced. Each says why,
  from the learner's own data and the model's connection sentence.
* **Combined quizzes** (`backend/connect.py`), on request only
  (`POST /learning/quiz` with `"widen": true`; before, every answer with
  fewer than 7 facts was widened, which made a quiz depend on writing
  another topic's lesson first and took 1-3 minutes). NEXORA picks the most connected topic for this learner from the
  learning path (missing prerequisite, then a topic building directly on
  this one, a prerequisite studied but not mastered, the next core topic,
  an application; never a mastered topic) or, off a path, asks the local
  model for one. Its lesson is the learner's own earlier answer, or a short
  lesson written by the local model and checked by the claim verifier
  (contradicted sentences removed). The learner reads it, then takes ONE
  5-8 question quiz over both topics; a thin lesson brings in the next
  connected topic too. Mastery is updated for each topic, and the connected
  topic joins the learning path. Bounded: at most one lesson call per topic
  (two topics), one writing round and one replacement round (measured
  53-68 s with qwen2.5:3b).

## Content verification

**Content Verification** checks text from anywhere (`backend/content_check.py`),
independently of the course generator, trusting nothing because of its
source: the text's factual claims (rules), each checked against the local
knowledge base by the NLI verifier, claims of the text that contradict
each other, and a status per claim:

| Status | Meaning |
|---|---|
| Verified | strong supporting evidence (support probability 0.85 or more) |
| Supported | supporting evidence, less direct |
| Misleading | absolute wording (always, never, 100%) the evidence does not back |
| Contradicted | the evidence states something different |
| Insufficient evidence | nothing decisive found: **not** a sign that the claim is false |

The overall assessment and reliability score come from the same report as
`/api/v1/verify` (the score summarises the evidence found; it is not a
calibrated probability). Corrections are offered only for contradicted
and misleading sentences, and only from evidence: the local model rewrites
the sentence using words of the sentence and the evidence, and the rewrite
is verified again; otherwise the evidence passage itself is shown, with
its source. No reference is invented. Limits: 20 to 20,000 characters; one
check at a time with up to 3 waiting (each up to 120 s), more are told to
try again. Checks are stored per learner (`content_checks` in
`history.db`, the latest 50), readable only by their owner.

| Endpoint | |
|---|---|
| `POST /api/v1/content-checks` with `{"text", "corrections"?}` | check and store; 400 empty/too short, 413 too long, 503 verifier unavailable or busy |
| `GET /api/v1/content-checks`, `GET`/`DELETE /api/v1/content-checks/<id>` | your checks |

Measured on the real models (`tools/check_content_verification.py`,
`evaluation/content_verification.json`; three texts, with and without
corrections): all 4 planted false claims were found contradicted (Java "by
Microsoft in 1991", the Moon larger than the Earth, Python "never uses an
interpreter", photosynthesis in the mitochondria); one true claim was
wrongly contradicted ("merge sort divides a list into halves"); claims the
knowledge base does not cover came out as insufficient evidence (Python
indentation, Mount Everest). Corrections: one verified rewrite ("Python is
an interpreted language that does not require compilation before
running"), the other contradicted claims were shown with their evidence
because no rewrite passed the checks. Time: 0.9-6.3 s per check (a 3-35
sentence text, corrections included) once the verifier is loaded; the first
check of a fresh server, loading it, took 24 s.

## What NEXORA publishes of its own answers

After verification and the sentence corrections, every generated answer
passes a publication decision (`backend/publication.py`) before it is
shown: with no contradicted claim it is *verified* (or *corrected*); a
claim still contradicted gets its section rewritten by the local model
with the evidence (at most 2 sections, one attempt each, words only from
the section and the evidence, every claim of the new section verified
again, kept only if none is contradicted); what is still contradicted is
**held back** from the published text and listed under the answer with
its evidence and the reason, never shown inside the lesson as if it were
part of it. Claims without decisive evidence are not acted on. Answers
whose claims could not be verified are shown as unverified, never as
verified.

## Scheduling

Ollama answers one request at a time on this hardware (one model, a 4 GB
GPU, `OLLAMA_NUM_PARALLEL` unset): more workers would only queue inside
Ollama. Every model call waits for its turn in `backend/priority.py`:

| | Work | Waits for |
|---|---|---|
| P0 | an answer a learner asked for (Ask AI, a personalized lesson) | nothing |
| P1 | a learner waiting for a quiz, an assessment, a content check's corrections | nothing |
| P2 | an answer's later levels | P1 |
| P3 | quiz preparation | P0, P1 |
| P4 | course preparation | P0, P1, a quiz being prepared; stopped at once by a new question |

Waits happen between calls, never inside one. Aging: a call that has
waited 5 min (P2), 15 min (P3) or 30 min (P4) goes anyway, one at a time,
so background work is never starved. Bounded: per-learner and per-address
job limits (429), the content-check queue (503), one worker per background
queue with duplicate jobs refused. Metrics (`GET /api/v1/admin/metrics`,
the Operations page): calls, calls waiting, wait and call times (median,
p95), aged, cancelled and failed calls per priority, model loading time,
queue lengths, running generations, CPU, RAM and GPU (nvidia-smi).

Measured on the real models in one server (`tools/check_mixed_workload.py`,
`evaluation/mixed_workload.json`): a question asked while a Java lesson was
being prepared stopped the course job at once (one P4 call cancelled,
`preempted: 1`) and reached its first level in 63.5 s, all levels in 186 s
(a different question with nothing else running: 41.5 s and 158 s); a
content check sent while it was written answered in 0.6 s (the verifier
does not use the model queue); the answer's quiz was READY 58 s after the
answer; the stopped lesson was queued again and finished with no attempt
counted, no duplicate rows. During it the GPU was 98% busy and 0.7 GB of RAM
was free: running preparation alongside other heavy programs on this 16 GB
laptop is what limits it.

## Database changes (migrations)

All are additive and applied automatically on first use (`CREATE TABLE IF
NOT EXISTS`, `ALTER TABLE ... ADD COLUMN` when missing); no existing table
or column is changed or dropped, so older databases keep working.

| Database | Table | Holds |
|---|---|---|
| `courses.db` | `prepared_lessons` | one row per lesson: question, definition version, state, the prepared result, slides, quiz, checks, attempts, error, timings |
| `courses.db` | `course_prep` | when a course was requested and published |
| `history.db` | `quiz_prep` (+ column `avoid`) | quizzes prepared in advance per learner, answer and level |
| `history.db` | `content_checks` | content verification results per learner |
| `learners.db` | `slide_progress` | slides seen per learner, lesson and deck version |

## Known limitations

* Verification is only as broad as the knowledge base. Claims it cannot
  match stay **uncertain**, so reliability is often in the 60-80% range for
  correct answers; verification confidence says how much was decided.
* Evidence search is by keywords: paraphrases can be missed. The NLI
  model can be fooled by sentences about a related but different thing;
  several rules guard against this (see RELIABILITY.md), and a few false
  alarms remain.
* Running code shows it works on one input, not that it is correct.
  Methods without a `main` are compiled but not run, and code that uses
  files, the network, processes or keyboard input is not run. Python and
  JavaScript are also confined at run time, Java is checked on its
  compiled classes, and every run has a memory limit (see Security). This
  is a strong screen, not a virtual machine: set `NEXORA_CODE_EXECUTION=0`
  to keep syntax checks only.
* Maths is read from plain text and LaTeX; unusual notation is reported
  as "not found" rather than guessed.
* Visuals show the answer's structure, not new facts: a label not worded
  in the answer is removed, but how labels are arranged (which class is the
  parent, which side of a comparison a point is on) is the model's reading
  of the answer and is not verified. The small model sometimes picks a
  less fitting format (a process's memory as layers rather than a memory
  layout). Without the model, the cues choose the format, and formats
  that need a draft fall back to a flowchart, concept map or key-ideas
  card.
* Quiz answer keys are checked twice, but both checks can miss: the NLI
  model judges statements, not every option in the context of its
  question, and the blind re-answer comes from the same small model that
  wrote the question. An answer that is mostly one comparison (TCP vs UDP)
  sometimes yields fewer than 5 questions that pass; the quiz then says so
  instead of grading on doubtful keys.
* Topics come from the model's classification of each question, so the
  same subject can be filed under slightly different names (for example
  "OOP" and "Object-Oriented Programming").
* Accounts have no e-mail: a forgotten password is reset with a recovery
  code; a learner who loses both cannot get in.
* The QR code on a certificate holds the address the page was opened on
  unless `NEXORA_PUBLIC_URL` is set; `localhost` only works on this computer.
* The primary buttons use the palette's #43BD75 to #238B50 gradient with
  #111111 text: 4.39:1 at the darkest end of the gradient (WCAG AA asks
  4.5:1 for small text) and above 4.5:1 over most of the button.
* An earlier Docker image (Flask, port 5000) was built and run (tests
  passed inside it) against the host's Ollama. The current compose setup
  (FastAPI on 8000, the `ollama` service with its model healthcheck, memory
  caps) is not yet verified by a run (see docs/deployment.md, "Status"). The
  image has no Node, so it does not run JavaScript in answers.
* Preparing a course takes the local model hours (about 5 to 6 minutes per
  lesson here, measured); only the courses that were prepared open. Course
  lessons are prepared once, with the default style and no interests; a
  version for the learner's interests is written on request (minutes).
* A course lesson whose verifier found contradicted claims is written again
  (up to 3 attempts); a lesson that still fails stays FAILED and keeps its
  course unpublished until an administrator prepares it again.
* Held-back statements are those the NLI verifier found contradicted; it
  can be wrong (a true sentence contradicted by a passage about something
  related), so they are listed with their evidence rather than hidden.
* Content verification is limited by the local knowledge base: much of a
  text from another subject is reported as insufficient evidence.
* Preemption, priorities and duplicate-job prevention work within one
  server process; run course preparation in the server or one tool process
  at a time.
* `qwen2.5:3b` is under the Qwen Research License (non-commercial use).
