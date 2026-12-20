# NEXORA architecture

![NEXORA architecture](architecture.png)

The diagram is drawn by `tools/render_architecture.py` (matplotlib) into
`docs/architecture.png`; re-run it after a change. Every box names the
module that implements it. Components marked **(added in this phase)** are
being added in the PS2/PS4 compliance phase (see
`NEXORA_COMPLIANCE_AUDIT.md`); everything else was checked against the code
at commit `deb8f31`.

NEXORA joins two HackWithAMYPO 2026 problem statements into one loop:

**PERSONALIZE → RECOMMEND → GENERATE → VERIFY → EXPLAIN → ASSESS → ADAPT**

| Role | Question it answers | Code |
|---|---|---|
| Recommendation engine (PS4) | *What* should this learner learn next, and why? | `recommender.py`, `mastery.py`, `content_index.py`; `content_embedding.py`, `ranking_model.py`, `adaptive.py` (added in this phase) |
| Content generator | *How* should they learn it (personalized explanation) | `understanding.py`, `answering.py`, `prompts.py`, `personalization.py`, `llm/ollama_backend.py`, `diagram.py`, `visuals.py` |
| Verification (PS2) | *Whether* the generated content can be trusted | `claims.py`, `evidence/`, `nli.py`, `verification.py`, `reliability.py`, `trust.py`; `citations.py`, `claim_kinds.py` (added in this phase) |
| Assessment | Did they understand it? | `quiz.py`, `quiz_prep.py`, `course_assessments.py` |
| Learner model | What do they know now? | `learner_store.py`, `learner_events.py`, `learning.py`, `paths.py`; `migrations.py` (added in this phase) |
| Courses | Structured learning | `courses.py`, `course_prep.py`, `progress.py`, `slides.py`, `certificates.py` |

## Server and processes

Everything runs on one machine, in one server process:

* `backend/fastapi_app.py` (uvicorn, port **8000**, `NEXORA_FASTAPI_PORT`):
  typed endpoints with Pydantic models (`/health`, `/generate`, `/adapt`,
  `/analyze/input`, `/analyze/content`) and the OpenAPI documentation at
  `/docs`. Its typed endpoints call the Flask views in-process
  (`call_web_app`), so the pipeline exists once.
* The Flask app `backend/app.py`, with the blueprint `backend/api_v1.py`
  (all `/api/v1/*` routes, including the official ones) and
  `backend/accounts.py` (`/api/v1/auth/*`), is mounted under FastAPI at `/`
  through `a2wsgi`. `python backend/app.py` still runs it alone on port 5000
  as a fallback.
* The language model runs in **Ollama** (a separate local process, or the
  `ollama` service in `docker-compose.yml`), reached only at
  `NEXORA_OLLAMA_HOST` (default `http://127.0.0.1:11434`).
* The NLI verifier (`nli.py`) runs inside the server process, from
  `models/nli-deberta-v3-base-mnli-fever-anli/`, on the GPU when available
  (fp16) or the CPU (`NEXORA_NLI_DEVICE`).
* Background threads in the same process: model warm-up, quiz preparation
  (`quiz_prep.py`), course preparation (`course_prep.py`).

```
Browser ──► uvicorn: fastapi_app.py
              ├─ typed endpoints (Pydantic) ── call the web app's views in-process
              └─ everything else ──► Flask app.py + api_v1.py (pages, streamed answers,
                                     /api/v1/verify, /api/v1/recommend, accounts, courses, ...)
                                        │
   question ─► understanding ─► input claim analysis (wording rules + evidence check)
            ─► evidence (BM25 + the subject's article) ─► local model (Ollama)
            ─► claims ─► NLI verification ─► self-correction ─► code/maths checks
            ─► reliability (the answer's own claims) ─► three levels, streamed
```

## Official endpoints

| Endpoint | Implemented in | Pipeline |
|---|---|---|
| `POST /api/v1/verify` | `api_v1.verify` | `trust.verify_text` (PS2) |
| `POST /api/v1/recommend` | `api_v1.recommend` | `recommender.recommend` (PS4) |
| `GET /api/v1/students/{id}/mastery` | `api_v1.student_mastery` | `recommender.student_mastery` |
| `GET /api/v1/students/{id}/adaptive-plan?goal=` | `api_v1` (added in this phase) | `adaptive.plan` (added in this phase) |
| `GET /api/v1/health` | `api_v1.health` | component states |

The contract is `docs/openapi.yaml`. `POST /analyze/content` (FastAPI) runs
the same check as `/api/v1/verify`; the official endpoint is
`POST /api/v1/verify`.

## The combined loop

```mermaid
flowchart TD
    L[Learner] --> P[Profile + mastery<br/>learner_store, mastery]
    P --> G[Gap analysis + prerequisite graph]
    G --> R[Recommendation ranking<br/>recommender: WHAT to learn]
    R -->|"Learn this with NEXORA"| Q[Question understanding]
    L -->|any question| Q
    Q --> A[Personalized generation<br/>local LLM + learner record: HOW]
    A --> C[Claim extraction]
    C --> V[Source verification<br/>local knowledge base + NLI]
    V --> X[Contradiction detection<br/>evidence + self-consistency]
    X --> S[Reliability scoring + validation report<br/>WHETHER to trust it]
    S --> D[Explainable answer:<br/>verdict, flagged claims, evidence]
    D --> Z[MCQ quiz on the answer<br/>quiz.py, keys checked by NLI + blind re-answer]
    Z --> U[Assessment -> mastery update]
    U --> P
    U -->|weak points| A
```

The loop closes twice: quiz results update mastery, which re-ranks the
recommendations; and the next answer on a weak topic is generated more simply,
with the missed points explained (`learning.learner_context` →
`prompts.learner_guidance`).

## PS2 pipeline

```mermaid
flowchart LR
    T[Response text] --> CE[Claim extraction<br/>claims.py: sentences to atomic claims]
    CE --> CK[Claim kind<br/>claim_kinds.py *<br/>fact / assumption / opinion / inference]
    T --> CI[Citation check<br/>citations.py *<br/>URL, DOI, author-year, numeric, attribution]
    CTX[source_context] --> EV
    KB[(Local knowledge base<br/>curated notes + Simple English<br/>Wikipedia, BM25 / FTS5)] --> EV[Evidence selection<br/>verification.select_premises]
    CK -->|facts only| EV
    EV --> NLI[NLI model nli.py<br/>entailment / contradiction<br/>two-way check for contradictions]
    NLI --> VD[Per-claim verdict<br/>SUPPORTED / CONTRADICTED / UNCERTAIN]
    CE --> SC[Self-consistency<br/>claim pairs]
    VD --> RS[Reliability engine<br/>reliability.py]
    SC --> RS
    CI --> VR
    RS --> VR[Validation report<br/>trust.py: verdict, decision,<br/>hallucination probability,<br/>flagged spans + evidence + explanation]
    VR --> OUT[POST /api/v1/verify<br/>Reliability page]
```
(`*` added in this phase)

1. **Claim extraction** (`claims.py`): sentence and table-row claims; headings,
   code, questions, opinions and instructions set aside with a reason.
   **Claim kind** (`claim_kinds.py`, added in this phase): every claim is
   classified fact / assumption / opinion / inference / citation /
   unverifiable; only facts are judged true or false.
2. **Citation check** (`citations.py`, added in this phase): URLs, DOIs,
   "(Author, Year)", "[n]" and "according to X" are detected, their format
   validated and their existence checked against the source context and the
   local knowledge base. Offline, a citation that cannot be found is
   *unverified*, not *fabricated*, unless it is malformed or contradicted.
3. **Evidence retrieval** (`evidence/store.py`, `verification.py`): lexical
   BM25 search over SQLite FTS5 (curated notes in `knowledge/curated/`,
   uploaded documents in `knowledge/user/`, optionally Simple English
   Wikipedia), plus the request's `source_context`; passages are cut into
   sentence windows about the claim's subject. Retrieval is lexical, not
   semantic.
4. **NLI contradiction detection** (`nli.py`, `verification.py`): DeBERTa-v3
   NLI scores each (premise, claim) pair; a contradiction must hold in both
   directions. Claims are also checked against each other
   (`check_consistency`).
5. **Reliability scoring** (`reliability.py`, `RELIABILITY.md`): expected share
   of correct claims and the verification confidence. Heuristic and not
   calibrated (the report says so in `methodology`).
6. **Explainability** (`trust.py`): verdict (official enum), five-way
   classification, accept / review / reject, hallucination probability, and
   flagged spans with reason, evidence, source reference, explanation and
   confidence.

The same `trust.report` serves `/api/v1/verify` and the answers in the app,
so the API and the page never disagree. Unverified is kept apart from false.

## PS4 pipeline

```mermaid
flowchart LR
    I[CSV / JSON data<br/>ingest.py] --> MG[Schema version + backup<br/>migrations.py *]
    MG --> DB[(learners.db<br/>students, assessments,<br/>engagement, content, topics)]
    APP[NEXORA app events<br/>learner_events.py] --> DB
    DB --> M[Mastery tracker<br/>recency-weighted scores<br/>+ level prior]
    DB --> ENG[Engagement summary<br/>per format *]
    M --> GAP[Gap detection<br/>+ prerequisite graph]
    CAT[Content catalog<br/>metadata] --> EMB[Content embedding *<br/>TF-IDF -> truncated SVD<br/>content_embedding.py]
    CAT --> TI[Topic index<br/>TF-IDF, content_index.py<br/>free text -> topic]
    GAP --> F[Candidate filtering<br/>completed / blocked / redundant]
    F --> RK[Ranking model *<br/>ranking_model.py: weights fitted<br/>from interactions, hand-set prior]
    EMB --> RK
    ENG --> RK
    TI --> F
    RK --> E[Reason per item<br/>recommender.py]
    E --> API[POST /api/v1/recommend]
    M --> AD[Adaptive plan *<br/>adaptive.py: diagnostic, gaps,<br/>learn / reinforce / skip / advance]
    AD --> API2[GET /api/v1/students/id/adaptive-plan]
```
(`*` added in this phase)

* **Ingestion and preprocessing** (`ingest.py`, `tools/ingest_learning_data.py`):
  column aliases, timestamp normalization, score clamping, de-duplication,
  topic from content, every dropped row reported with its reason; every row
  carries a `source` label. Schema versioning and backup before migrating:
  `migrations.py` (added in this phase).
* **Mastery** (`mastery.py`): deterministic, recency-weighted and shrunk to a
  level prior; see `docs/model_card.md`.
* **Content representation**: `content_index.py` (existing) maps free text to
  catalog topics with TF-IDF. `content_embedding.py` (added in this phase)
  gives every catalog **resource** a dense vector (TF-IDF over its text and
  metadata, reduced with truncated SVD, numpy only, no model download), used
  as a similarity signal in ranking. It is a content representation for
  recommendations, not semantic evidence search for PS2.
* **Ranking**: candidate filtering and diversity in `recommender.py`; the
  feature weights come from `ranking_model.py` (added in this phase), which
  fits them from logged interactions when there are enough and otherwise keeps
  the documented hand-set weights as the prior. The response names the model
  and version in `ranking`.
* **Explainability**: every recommendation carries a non-empty reason written
  from the learner's own numbers, plus the factor contributions.
* **Adaptive plan** (`adaptive.py`, added in this phase): diagnostic topics for
  a learner with no evidence, gaps, then a prerequisite-ordered sequence with
  learn / reinforce / skip / advance actions.

## Storage

| File | Contents |
|---|---|
| `data/history.db` | every answer with its full analysis; quizzes and quiz attempts (`learning.py`) |
| `data/learners.db` | PS4 store: students, topics, content, assessments, engagement, mastery cache, recommendation log; learning paths; accounts (scrypt hashes), sessions (token hashes), enrollments, progress, badges, certificates |
| `data/courses.db` | course catalogue synced from `data/courses/*.json`, and the prepared lessons |
| `data/index/nexora.db` | evidence index (SQLite FTS5) |
| `data/catalog/catalog.json` | demo content catalog loaded into an empty learner store |
| `data/secret.key` | session signing key (created once) |
| `data/backups/` | copies made before a schema migration (added in this phase) |

Raw events are the source of truth; mastery, topic states, the profile and the
recommendations are derived from them. None of these files is in git
(`.gitignore`) or in the Docker image (`.dockerignore`).

## Concurrency

Generations run one at a time (one GPU). The chosen level of an answer is
produced first; the other levels follow in the background. A new question
stops those background levels instead of waiting for them
(`app._preempt_background`). One learner may have at most 2 answers waiting or
running and one network address at most 4 (`NEXORA_MAX_JOBS_PER_LEARNER`,
`NEXORA_MAX_JOBS_PER_ADDRESS`).

## Deployment

`docker compose up --build`: service `ollama` (model pulled once into a named
volume, healthy only when the model is installed) and service `nexora`
(FastAPI on `127.0.0.1:8000`, 4 GB RAM cap, `./models` read-only and `./data`
mounted). See `docs/deployment.md`.
