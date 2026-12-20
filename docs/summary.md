# NEXORA: one-page summary

**A local AI learning platform that checks its own answers and recommends what
to learn next.** Built for HackWithAMYPO 2026: PS2 (AI hallucination detection
and reliability scoring) and PS4 (personalized content suggestion engine), in
one loop: PERSONALIZE → RECOMMEND → GENERATE → VERIFY → EXPLAIN → ASSESS →
ADAPT.

**Problem.** AI tutors state false things confidently, and learners cannot tell
which sentences to trust; generic content ignores what a learner already knows.

**PS2: verification.** `POST /api/v1/verify` takes any text (and optional source
context). It extracts atomic claims, classifies them (fact, assumption,
opinion, inference: only facts are judged), checks citations (URL, DOI,
author-year, numeric, attribution), retrieves evidence from the source context
and a local SQLite FTS5 knowledge base (curated notes, optional Simple English
Wikipedia), and judges each claim with a local DeBERTa-v3 NLI model
(SUPPORTED / CONTRADICTED / UNCERTAIN; a contradiction must hold in both
directions). It returns a reliability score, a hallucination probability, an
official verdict (trustworthy / partially_reliable / misleading / fabricated)
and flagged spans with reason, evidence, source and explanation. Missing
evidence is never counted as false. Scores are heuristic and labelled
uncalibrated.

**PS4: recommendation.** Learner data (CSV/JSON or app activity) is ingested
into a local SQLite store; mastery per topic is a recency-weighted score shrunk
to a level prior. Catalog resources get a content embedding (TF-IDF + truncated
SVD, numpy only). A ranking model scores candidates on mastery gap,
prerequisite readiness, difficulty fit, reinforcement, format, time, goal,
popularity and content similarity; its weights are fitted from logged
interactions with the documented hand-set weights as the prior. Every
recommendation has a reason with the learner's own numbers.
`POST /api/v1/recommend`, `GET /api/v1/students/{id}/mastery` and an adaptive
plan (diagnostic → gaps → learn / reinforce / skip / advance).

**Content.** A local qwen2.5:3b (Ollama) writes answers and course lessons at
the learner's level and style; every answer is verified by the PS2 pipeline;
quizzes and assessments feed mastery back into the recommendations.

**Local and private.** No paid or cloud API; the only network call goes to the
local Ollama server. Learner data stays in `data/` and is deleted with a
documented procedure (`docs/security.md`). Docker binds the API to the host's
loopback.

**Run.** `docker compose up --build` (NLI model in `./models` first), or
`python backend/fastapi_app.py` → http://127.0.0.1:8000, API docs at `/docs`.

**Results (internal test sets; the official datasets were not available).**

| | Result | Source |
|---|---|---|
| PS2, 54 labelled responses (internal) | accuracy 0.977, precision 1.00, recall 0.958, FPR 0.00 (set used during tuning; first run recall 0.875) | `evaluation/ps2_responses_v2-2026-12-21-integrated.md` |
| PS4, 300 synthetic learners, NDCG@10 | 0.513 vs popularity 0.096 (before this phase 0.493) | `evaluation/ps4_recommender_synthetic-2026-12-20-integrated.md` |
| Latency p95 over HTTP: verify / recommend | GPU 0.74 s / 70.9 ms; CPU 3.10 s / 65.1 ms; Docker 6.78 s / 281.5 ms | `evaluation/bench_api-2026-12-21-*.md` |
| RAM: recommender / full server (NLI on CPU) | 42.8 MB / 2.23 GB peak | `evaluation/bench_memory-2026-12-21-*.md` |

**Limitations.** Evidence is only as broad as the local knowledge base and is
found by keywords; some name and date swaps are missed by the NLI model;
citations cannot be confirmed to exist on the web offline; the small model is
slow on CPU; PS4 results are on synthetic learners.

More: `README.md`, `docs/architecture.md` (+ `architecture.png`),
`docs/model_card.md`, `docs/openapi.yaml`, `docs/security.md`,
`NEXORA_JUDGE_GUIDE.md`.
