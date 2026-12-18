# NEXORA architecture

NEXORA joins two HackWithAMYPO 2026 problem statements into one loop:

**PERSONALIZE → RECOMMEND → GENERATE → VERIFY → EXPLAIN → ASSESS → ADAPT**

| Role | Question it answers | Code |
|---|---|---|
| Recommendation engine (PS4) | *What* should this learner learn next, and why? | `recommender.py`, `mastery.py`, `content_index.py` |
| Content generator | *How* should they learn it (personalized explanation) | `answering.py`, `prompts.py`, `personalization.py`, `diagram.py` |
| Verification (PS2) | *Whether* the generated content can be trusted | `claims.py`, `verification.py`, `reliability.py`, `trust.py` |
| Assessment | Did they understand it? | `quiz.py` |
| Learner model | What do they know now? | `learner_store.py`, `learner_events.py`, `learning.py` |

Everything runs on one machine: one server, `fastapi_app.py` (uvicorn), with
typed, documented endpoints (`/generate`, `/adapt`, `/analyze/input`,
`/analyze/content`, `/health`, docs at `/docs`) and the Flask web app
(`app.py`, `api_v1.py`) mounted under it; SQLite files in `data/`, Ollama for
the language model, a local NLI model in `models/`. `app.py` still runs on its
own (port 5000) as a fallback.

```
Browser ──► uvicorn: fastapi_app.py
              ├─ typed endpoints (Pydantic) ── call the web app's views in-process
              └─ everything else ──► Flask app.py (pages, streamed answers, accounts, courses, ...)
                                        │
   question ─► understanding ─► input claim analysis (wording rules + evidence check)
            ─► evidence (BM25 + the subject's article) ─► local model (Ollama)
            ─► claims ─► NLI verification ─► self-correction ─► code/maths checks
            ─► reliability (the answer's own claims) ─► three levels, streamed
```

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

## Learning journeys

```mermaid
flowchart LR
    Q[Answered question] --> M{On one of the<br/>learner's paths?}
    M -->|words match a topic| T[Path topic learned]
    M -->|new subject| G[Local model: module of 8-12 topics<br/>prerequisites, kind, connection<br/>fitted to level, known + weak topics]
    G --> T
    T --> V[Progress, milestones,<br/>mastery per topic]
    V --> R[Recommendation + why<br/>prerequisite > weak > builds on current<br/>> next core > enrichment > advanced]
    V -->|20 / 50 / 75 / 100%| AS[Cumulative assessment<br/>blueprint: a question per studied topic<br/>+ extra on weak ones]
    AS --> MS[Per-topic scores -> mastery]
    MS --> R
    R -->|Learn Next| Q
```

`paths.py` stores each path (`learning_paths`) and the learned topics
(`path_progress`) in `learners.db`; assessment scores go to the learner
store's `assessments` under `path:<path id>:<topic id>`, so the mastery
model is the same as PS4's. `quiz.create_assessment` builds the blueprint
and reuses the quiz engine's writing and checking rounds.

## PS4 pipeline

```mermaid
flowchart LR
    I[CSV / JSON data<br/>ingest.py] --> DB[(learners.db<br/>students, assessments,<br/>engagement, content, topics)]
    APP[NEXORA app events<br/>learner_events.py] --> DB
    DB --> M[Mastery tracker<br/>recency-weighted scores<br/>+ level prior]
    M --> GAP[Gap detection<br/>+ prerequisite graph]
    CAT[Content catalog<br/>metadata + TF-IDF<br/>content_index.py] --> F
    GAP --> F[Candidate filtering<br/>completed / blocked / redundant]
    F --> RK[Ranking: weighted features<br/>gap, relevance, difficulty fit,<br/>readiness, reinforcement,<br/>format, time, goal, popularity]
    RK --> E[Explanation per item<br/>+ learning path]
    E --> API[POST /api/v1/recommend]
```

* **Ingestion and preprocessing** (`ingest.py`): column aliases, timestamp
  normalization, score clamping, de-duplication, topic from content, every
  dropped row reported with its reason.
* **Mastery** (`mastery.py`): deterministic; see `docs/model_card.md`.
* **Content representation** (`content_index.py`): TF-IDF over topic names,
  aliases, outcomes and resource titles maps free text (questions, quiz topics,
  `current_topic`) to catalog topics; metadata (difficulty, format, duration,
  prerequisites) are the other features.
* **Ranking** (`recommender.py`): candidate filtering, then a transparent
  weighted sum of nine features; prerequisites first; diversity across topics.
* **Explainability**: every recommendation carries a reason written from the
  learner's own numbers, plus the raw feature values.

## PS2 pipeline

```mermaid
flowchart LR
    T[Response text] --> CE[Claim extraction<br/>claims.py: sentences to atomic claims]
    CTX[source_context] --> EV
    KB[(Local knowledge base<br/>curated notes + Simple English<br/>Wikipedia, BM25 / FTS5)] --> EV[Evidence selection<br/>verification.select_premises]
    CE --> EV
    EV --> NLI[NLI model<br/>entailment / contradiction<br/>two-way check for contradictions]
    NLI --> VD[Per-claim verdict<br/>supported / likely / uncertain /<br/>contradicted / not verified]
    CE --> SC[Self-consistency<br/>claim pairs]
    VD --> RS[Reliability engine<br/>reliability.py]
    SC --> RS
    RS --> VR[Validation report<br/>trust.py: verdict, decision,<br/>hallucination probability,<br/>flagged spans + evidence]
    VR --> OUT[POST /api/v1/verify<br/>Reliability page]
```

The same `trust.report` serves `/api/v1/verify` and the answers in the app,
so the API and the page never disagree. Unverified is kept apart from false:
a claim nothing could check is flagged "unverified" (low severity) and adds
nothing to the hallucination probability.

## Storage

| File | Contents |
|---|---|
| `data/history.db` | every answer with its full analysis; quizzes and quiz attempts (`learning.py`) |
| `data/learners.db` | PS4 store: students, topics, content, assessments, engagement, mastery cache, recommendation log; learning paths and their progress |
| `data/index/nexora.db` | evidence index (SQLite FTS5) |
| `data/catalog/catalog.json` | demo content catalog loaded into an empty learner store |

Raw events are the source of truth; mastery, topic states, the profile and the
recommendations are derived from them.

## Concurrency

Generations run one at a time (one GPU). The chosen level of an answer is
produced first; the other levels follow in the background. A new question
stops those background levels instead of waiting for them
(`app._preempt_background`), so the app is never locked by queued work.
