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
| PS2, 54 labelled responses | TODO(orchestrator) (before this phase: precision 1.00, recall 0.958, FPR 0.00, tuned on the set; first run recall 0.875) | `evaluation/ps2_responses_v2.md` |
| PS4, 300 synthetic learners, NDCG@10 | TODO(orchestrator) (before this phase: 0.493 vs popularity 0.096) | `evaluation/ps4_recommender_synthetic.md` |
| Latency p95: verify / recommend over HTTP | TODO(orchestrator) | `evaluation/` |
| RAM: recommender / full server (NLI on CPU) | TODO(orchestrator) (recommender before this phase: 23.1 MB) | `docs/model_card.md` |

**Limitations.** Evidence is only as broad as the local knowledge base and is
found by keywords; some name and date swaps are missed by the NLI model;
citations cannot be confirmed to exist on the web offline; the small model is
slow on CPU; PS4 results are on synthetic learners.

More: `README.md`, `docs/architecture.md` (+ `architecture.png`),
`docs/model_card.md`, `docs/openapi.yaml`, `docs/security.md`,
`NEXORA_JUDGE_GUIDE.md`.
