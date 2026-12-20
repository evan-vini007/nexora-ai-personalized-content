# NEXORA — PS2 + PS4 compliance audit (initial, before changes)

Date: 2026-12-20. Branch `stabilization-audit`, base commit `51f1fa4`.
Sources of truth: `PS2_Hallucination_Detection.pdf`, `PS4_Personalized_Learning.pdf` (HackWithAMYPO 2026, v1.0),
and the NEXORA Judge Preparation Guide. Where the guide and the official documents differ, the official documents win.

Method: read-only inspection of the source, the tests, the evaluation reports and the Docker files. A row
says "exists" only where the code was found; behaviour still to be measured is marked as such.

Severity: **S1** a mandatory requirement or API contract fails · **S2** a requirement is partial or unproven ·
**S3** an improvement or documentation gap.

## Environment

| Item | Finding |
|---|---|
| Hardware | i5-13420H, 15.6 GB RAM (1.9 GB free at audit time), RTX 3050 4 GB |
| Stack | FastAPI (`backend/fastapi_app.py`) wrapping the Flask app (`backend/app.py`, blueprint `backend/api_v1.py`); Ollama qwen2.5:3b; DeBERTa-v3 NLI verifier; SQLite (`learners.db`, `history.db`, `courses.db`, knowledge index) |
| Tests | 50 test files, 1116 passing at `51f1fa4`; browser suites in `tools/ui_test/` |
| Docker | `Dockerfile` + `docker-compose.yml` exist. Docker Desktop is installed but not on PATH and not running; the compose `ollama` service is documented as never run |
| Official datasets | **Not available.** PS2 lists "benchmark evaluation datasets" and PS4 lists a data export (`students.csv`, `content_catalog.csv`, `assessment_scores.csv`, `engagement_logs.csv`, `topic_mastery.csv`), both handed out by AMYPO at the event. None were found in the repository or on this machine. All existing results come from our own test sets |
| Judge guide | Only as a PDF on the Desktop (`NEXORA_Judge_Guide.pdf`); there is no `NEXORA_JUDGE_GUIDE.md` in the repository |

## PS2 — hallucination detection and reliability scoring

| # | Requirement (official) | Existing implementation | Gap | Sev | Recommended solution |
|---|---|---|---|---|---|
| 2.1 | `POST /api/v1/verify` {response_text, source_context?} → {reliability_score, hallucination_probability, verdict, flagged_spans[{text, reason}]} | `api_v1.verify` → `trust.verify_text`; all required fields present | `verdict` can be `unverifiable`, which is outside the contract enum `trustworthy\|partially_reliable\|misleading\|fabricated` | **S1** | Keep `verdict` inside the enum and carry the five-way classification (with `unverifiable`, which the PS2 narrative names) in a separate field |
| 2.2 | `GET /api/v1/health` | Exists (components: verifier, generator, knowledge base, learner store, courses) | none | — | Contract test |
| 2.3 | AI Response Analyzer (claim extraction) | `claims.extract_claims`, sentence and table-row claims, optional model decomposition | none in function | — | — |
| 2.4 | Contradiction Detection Module | Two-way NLI against evidence (`verification.py`) and between claims (`check_consistency`) | Name and date swaps are missed (Judge guide: "Python was created by James Gosling in 1975" stays uncertain) | S2 | Entity/number/date mismatch check between the claim and its best evidence, used only to strengthen an NLI decision |
| 2.5 | Source Verification Layer; detect incorrect or fabricated references and citations | Evidence from source_context and the local knowledge base | **No citation or reference verification at all**: URLs, DOIs, "(Author, Year)", "[1]" and "according to X" are not checked | **S1** | New citation module: detect citations, validate their format, check existence against source_context and the local knowledge base, flag unsupported or fabricated citations. Offline: a citation that cannot be found is "unverifiable", not "fabricated", unless it is malformed or contradicted |
| 2.6 | Source credibility | Not reported per source | Missing | S2 | Credibility tier per evidence source (request context > curated notes > encyclopedia > user upload), documented as a fixed prior, not a learned value |
| 2.7 | Reliability Scoring Engine; probability-based indicator | `reliability.calculate_reliability`, documented in `RELIABILITY.md` | Scores are heuristic and nowhere labelled uncalibrated; no calibration measurement | S2 | Document the method and assumptions; measure calibration (ECE or reliability bins) on internal sets, labelled internal |
| 2.8 | Distinguish facts, assumptions, opinions and generated inferences | `claims.skip_reason` sets aside opinion, prediction, hedged and question sentences | No `assumption` or `inference` classes; the kind of a claim is not output per claim | S2 | Per-claim classification fact / assumption / opinion / inference / unverifiable; only facts are judged true or false |
| 2.9 | Three-way verdict; no "false" for missing evidence | Internal statuses SUPPORTED, LIKELY_SUPPORTED, CONTRADICTED, UNCERTAIN, NOT_VERIFIED; unverified is not counted as false | Not exposed as a uniform three-way field | S3 | Add `verification_verdict` ∈ SUPPORTED / CONTRADICTED / UNCERTAIN to every claim and span |
| 2.10 | Explainability: reason, evidence and recommendations for correction | Spans carry reason, evidence, type, severity and probabilities; there is a UI dashboard | Spans lack classification, an explicit source reference and confidence | S2 | Add these fields to every span; keep the existing UI |
| 2.11 | Response analysis time < 10 s | Internal sets: p95 0.98 s, max 1.34 s (warm verifier, GPU) | Cold start (24 s) and the CPU-only (Docker) path are not measured | S2 | Measure /verify over HTTP, warm and cold, on GPU and on CPU |
| 2.12 | Benchmark: precision, recall, FPR, accuracy on the fixed dataset | `tools/eval_ps2.py` on our own sets (54 responses: P 1.0, R 0.958, FPR 0) | Official dataset unavailable; detection accuracy is not reported | S2 (blocked) | Adapter for the official format with column mapping; add accuracy; keep internal results clearly separate |
| 2.13 | Submission package: OpenAPI, architecture diagram (PNG/PDF), model card, evaluation report | `docs/openapi.yaml`, `docs/architecture.md`, `docs/model_card.md` | No PNG/PDF diagram | S3 | Generate a PNG diagram |

## PS4 — personalized content suggestion engine

| # | Requirement (official) | Existing implementation | Gap | Sev | Recommended solution |
|---|---|---|---|---|---|
| 4.1 | Data Ingestion & Preprocessing | `ingest.py`, `tools/ingest_learning_data.py`; aliases, timestamp parsing, dedup, a report of rejected rows | Not verified against the exact official file set: `content_catalog.csv` (subtopic, difficulty 1–5, format, duration) and `topic_mastery.csv` (reference) | S2 | Accept all five official files; keep topic_mastery as a reference for evaluation only, never as a substitute for computed mastery |
| 4.2 | Student Profile & Mastery Tracker | `learner_store` (students, assessments, engagement); `mastery.py` (recency-weighted, shrunk to a prior); app quizzes and assessments feed it (`learner_events`, `course_assessments`, `paths`) | Time spent and engagement per content type are not summarised in the profile; no schema version or migrations | S2 | Engagement summary per format; schema_version table with backup-before-migrate |
| 4.3 | Content Representation / Embedding Layer | `content_index.py`: TF-IDF per topic, used only to map free text to a topic | No content-level representation; difficulty, format and outcomes are not in the vectors; not used in ranking | **S1** | Local content embeddings (TF-IDF → truncated SVD, numpy only, no model download) per resource plus metadata features; similarity used as a ranking signal |
| 4.4 | Recommendation Ranking Model | `recommender.py`: 9 features with hand-set weights, prerequisite blocking, redundancy filter, diversity | Weights are not justified or fitted | S2 | Pairwise or logistic learning-to-rank that fits weights from logged interactions when data exists, with the current weights as the documented prior; ablation study |
| 4.5 | Explainability: every recommendation has a reason | `_reason`: per-learner reason with the learner's own numbers | none | — | Contract test that every item has a non-empty reason |
| 4.6 | `POST /api/v1/recommend` contract | Exists: student_id, generated_at, recommendations[content_id, title, score, reason] | To be contract-tested over HTTP and in OpenAPI | S3 | Contract tests |
| 4.7 | `GET /api/v1/students/{id}/mastery` | Exists | Contract test | S3 | — |
| 4.8 | Adaptive path: initial assessment, gap identification, prerequisite sequencing, reinforcement, acceleration, engagement metrics | Learning paths with a placement assessment (`paths.py`); prerequisite readiness; reinforcement feature; redundancy skip | Not exposed as one adaptive plan through the API; engagement patterns (skips, re-reads) not used | S2 | An adaptive plan (diagnostic → gaps → sequence → reinforce/accelerate) built on mastery and prerequisites |
| 4.9 | Latency < 1 s p95 per /recommend | In-process on 300 synthetic students: p95 52 ms | Not measured over HTTP | S2 | HTTP benchmark with realistic requests |
| 4.10 | Footprint ≤ 4 GB RAM, CPU-only acceptable | Recommender process 23 MB (in-process) | The full server RSS (with the NLI model) is not measured; GPU memory is not RAM | S2 | Measure the RSS of a recommend-only process and of the full server |
| 4.11 | IR metrics (P@5, R@5, NDCG@10) vs held-out log; engagement lift vs popularity/random | `tools/eval_recommender.py` on synthetic data (NDCG@10 0.493 vs popularity 0.096) | Synthetic only; no simulated engagement-lift replay | S2 (official blocked) | Add replay-based engagement lift; accept the official files when supplied |
| 4.12 | Single-command containerised start | `docker compose up --build` documented | Not reproducible here today (Docker not on PATH, not running); the ollama service was never run | S2 | Fix compose health and model readiness; test if Docker can be started within memory limits, else report as not verified |
| 4.13 | No student PII leaves the environment | All processing local; per-learner access guard | Not audited for outbound calls or logging of PII | S3 | Security review: outbound network calls, logs, CORS, admin routes |

## Dependencies

- 4.3 embeddings → 4.4 ranking (the similarity signal) → 4.6 API fields → 4.9/4.11 evaluation.
- 2.5 citations + 2.8 classification + 2.6 credibility → 2.10 span fields → 2.1 API/OpenAPI → 2.12 evaluation.
- 4.2 schema/migrations → 4.1 ingestion → 4.11 evaluation data.
- Everything → documentation, judge guide, final report.

## Work plan: six workstreams with exclusive file ownership

| Agent | Owns (only these files may be changed) |
|---|---|
| 1 PS2 verification | `backend/trust.py`, `reliability.py`, `claims.py`, `verification.py`, new `backend/citations.py`, new `backend/claim_kinds.py`, `RELIABILITY.md`, `frontend/static/js/nexora-verify.js` (display only), new `tests/test_phase48_ps2_*.py` |
| 2 PS4 recommendation | `backend/recommender.py`, new `backend/ranking_model.py`, new `backend/adaptive.py`, `frontend/static/js/nexora-path.js` (display only), new `tests/test_phase49_ps4_*.py` |
| 3 Data and embedding | `backend/learner_store.py`, `ingest.py`, `mastery.py`, `content_index.py`, new `backend/content_embedding.py`, new `backend/migrations.py`, `tools/ingest_learning_data.py`, `tools/make_demo_learners.py`, new `tests/test_phase50_*.py` |
| 4 API and integration | `backend/api_v1.py`, `backend/fastapi_app.py`, `docs/openapi.yaml`, new `tests/test_phase51_api_*.py` |
| 5 Testing and evaluation | `tools/eval_ps2.py`, `tools/eval_recommender.py`, new `tools/official_data.py`, new `tools/bench_*.py`, `evaluation/*`, new `tests/test_phase52_eval_*.py` |
| 6 Deployment, security, docs | `Dockerfile`, `docker-compose.yml`, `.dockerignore`, `docs/deployment.md`, `docs/architecture.md`, new `docs/architecture.png`, new `docs/security.md`, `docs/model_card.md`, `README.md` (structure only; numbers filled in at integration), new `NEXORA_JUDGE_GUIDE.md` (draft) |

The shared interfaces are fixed in the agent briefs: the PS2 report fields, the embedding API and the recommendation fields. The orchestrator reviews and merges each workstream, then runs the full test suite and the real-model measurements serially, one heavy job at a time, because of the memory limit.
