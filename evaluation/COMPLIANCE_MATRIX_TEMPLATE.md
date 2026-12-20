# NEXORA — PS2 + PS4 compliance matrix (template)

Every mandatory requirement of the two official problem statements (HackWithAMYPO 2026, v1.0:
`PS2_Hallucination_Detection.pdf`, `PS4_Personalized_Learning.pdf`), with the evidence that would prove it.
**Status is left blank** for the orchestrator, filled only from evidence produced on the integrated build.

Status values: **MET** (the evidence exists and passes) · **PARTIAL** (some of it) · **NOT MET** ·
**BLOCKED** (needs the official data, handed out at the event) · **NOT VERIFIED** (no evidence produced yet).

Evidence rules:
- A number is quoted only with its report file and the command that produced it.
- Internal and synthetic results are labelled INTERNAL / SYNTHETIC and are never quoted as official
  benchmark results. The official datasets are not on this machine (see `NEXORA_COMPLIANCE_AUDIT.md`).
- Heavy measurements (real NLI model, the server, Docker) run one at a time on the integrated build.
- `tests/test_phase48_*` .. `test_phase51_*` are the workstreams' new test files; fill in their exact
  test names when merged.

Commands used below (from the repository root, with the venv's Python):

| Key | Command |
|---|---|
| T-PS2 | `python -m pytest tests/test_phase19_ps2_ps4.py tests/test_phase23_verification.py tests/test_phase33_verification_audit.py tests/test_phase48_ps2_*.py tests/test_phase52_eval_ps2.py -q` |
| T-PS4 | `python -m pytest tests/test_phase19_ps2_ps4.py tests/test_phase49_ps4_*.py tests/test_phase50_*.py tests/test_phase52_eval_recommender.py -q` |
| T-API | `python -m pytest tests/test_phase39_fastapi.py tests/test_phase51_api_*.py -q` |
| T-BENCH | `python -m pytest tests/test_phase52_eval_bench.py -q` |
| E-PS2 | `python tools/eval_ps2.py --data tests/data/ps2_responses_v2.json --json evaluation/ps2_responses_v2-<date>.json --markdown evaluation/ps2_responses_v2-<date>.md` (INTERNAL; real NLI model) |
| E-PS2-OFF | `python tools/eval_ps2.py --data <official file> --official --name "<name>" --map response=..,label=..,context=.. --json evaluation/ps2_official-<date>.json --markdown evaluation/ps2_official-<date>.md` (first `--check-only`) |
| E-PS4 | `python tools/eval_recommender.py --generate --json evaluation/ps4_recommender_synthetic-<date>.json --markdown evaluation/ps4_recommender_synthetic-<date>.md` (SYNTHETIC) |
| E-PS4-OFF | `python tools/eval_recommender.py --official-dir <export> --official [--heldout-engagement <file> \| --split per-student] --json evaluation/ps4_official-<date>.json --markdown evaluation/ps4_official-<date>.md` |
| B-API | `python tools/bench_api.py --base-url http://127.0.0.1:8000` (server already running) → `evaluation/bench_api-<date>.json/.md` |
| B-MEM | `python tools/bench_memory.py --in-process` and `python tools/bench_memory.py --pid <server pid> --during "python tools/bench_api.py --skip-verify"` → `evaluation/bench_memory-<date>.json/.md` |

## PS2 — AI hallucination detection and reliability scoring

| # | Requirement (official wording, shortened) | Evidence that proves it | Status | Notes |
|---|---|---|---|---|
| 2.1 | `POST /api/v1/verify` request `{response_text, source_context?}` | T-API contract tests; `tests/test_phase19_ps2_ps4.py::test_api_verify_contract`, `::test_api_verify_rejects_bad_requests`; `docs/openapi.yaml` | | |
| 2.2 | Response `{reliability_score, hallucination_probability, verdict, flagged_spans[{text, reason}]}` | T-API; field-presence test over HTTP (Flask test client); B-API `contract` section for /verify | | |
| 2.3 | `verdict` only `trustworthy\|partially_reliable\|misleading\|fabricated` | T-PS2 enum test (phase48); E-PS2 report row "Verdict inside the official enum" = 1.0 | | |
| 2.4 | `GET /api/v1/health` | `test_phase19_ps2_ps4.py::test_api_health`; T-API | | |
| 2.5 | Estimates hallucination probability, factual consistency, confidence, semantic correctness, overall reliability | Report fields in T-PS2; E-PS2 per-item JSON | | semantic correctness: name the field that carries it |
| 2.6 | Five-way classification incl. unverifiable | `classification` field test (phase48); E-PS2 "Label x classification" table | | |
| 2.7 | Identifies the portions of the response that contributed (flagged spans with offsets) | `test_phase19_ps2_ps4.py::test_a_contradicted_claim_is_misleading_and_rejected_with_its_span`; E-PS2 span precision/recall | | |
| 2.8 | Validates against trusted reference sources / knowledge repositories | `test_phase19_ps2_ps4.py::test_verify_text_checks_against_the_given_context`; `tests/test_phase3_evidence.py` | | |
| 2.9 | Probability-based reliability indicator; calibration stated honestly | `RELIABILITY.md`; `methodology.calibrated == false` test; E-PS2 calibration section (ECE/Brier, INTERNAL, descriptive) | | never claim "calibrated" |
| 2.10 | Explains why statements were flagged | Span `reason`/`explanation` tests (phase48); E-PS2 "Explainability coverage" (share of spans with reason, explanation, evidence, source reference) | | rubric: explainability 25% |
| 2.11 | Identifies unsupported or contradictory claims | `tests/test_phase5_verification.py`, `test_phase23_verification.py`, `test_phase33_verification_audit.py` | | |
| 2.12 | Detects incorrect or fabricated references and citations | Citation tests (phase48: URL, DOI, author-year, numeric, attribution; offline unknown = unverified, not fabricated) | | |
| 2.13 | Distinguishes fact / assumption / opinion / inference | Claim-kind tests (phase48); E-PS2 "Opinions/predictions checked as fact" = 0 of N | | |
| 2.14 | Validation report: reliability, confidence, hallucination probability, factual consistency, source credibility, evidence, explanation, correction recommendations, classification | Report-shape test (phase48) listing every field; sample report in docs | | |
| 2.15 | Accept / review / reject decision | `test_phase19_ps2_ps4.py` (`decision` asserts) | | |
| 2.16 | Mandatory component: AI Response Analyzer | `tests/test_phase4_claims.py`; `docs/architecture.md` | | |
| 2.17 | Mandatory component: Reliability Scoring Engine | `tests/test_phase6_reliability.py`; `RELIABILITY.md` | | |
| 2.18 | Mandatory component: Contradiction Detection Module | `test_phase19_ps2_ps4.py::test_a_self_contradiction_flags_both_sentences`; entity/number/date mismatch tests (phase48) | | |
| 2.19 | Mandatory component: Source Verification Layer | Evidence + citation tests; per-source credibility tests (phase48) | | |
| 2.20 | Mandatory component: Explainability Dashboard | UI test or screenshot (`tools/ui_test/`); demo video | | |
| 2.21 | Response analysis time < 10 s | B-API /verify: max < 10 s (warm) and the first (cold) call reported separately; E-PS2 latency p50/p95/max; CPU-only figure if Docker is CPU | | state device (GPU/CPU) |
| 2.22 | Benchmark dataset fixed: precision/recall of detection (45%) | E-PS2-OFF report (OFFICIAL) — **BLOCKED** until the dataset is handed out; INTERNAL: E-PS2 (accuracy, P, R, F1, confusion matrix) | | harness: `tools/eval_ps2.py` + `tools/official_data.py`, tested in `tests/test_phase52_eval_ps2.py` |
| 2.23 | False-positive rate (15%): correct, verified statements flagged unreliable | E-PS2(-OFF): response-level FPR and claim-level "correct statements flagged false" | | |
| 2.24 | No paid third-party APIs | Security review (`docs/security.md`): no outbound calls; T-PS2 runs offline | | |
| 2.25 | Submission: Git repo with readable history | `git log` | | |
| 2.26 | Submission: README with exact setup/run | `README.md` walk-through on a clean checkout | | |
| 2.27 | Submission: Dockerfile / docker-compose one-command start | `docker compose up --build` log + `/api/v1/health` 200 | | NOT VERIFIED if Docker cannot run here |
| 2.28 | Submission: OpenAPI spec of every endpoint | `docs/openapi.yaml`; spec-vs-routes test (phase51) | | |
| 2.29 | Submission: architecture diagram PNG/PDF | `docs/architecture.png` | | |
| 2.30 | Submission: model / technique card incl. resource footprint | `docs/model_card.md` with B-MEM numbers | | |
| 2.31 | Submission: evaluation report from the evaluation harness | `evaluation/ps2_*-<date>.md` | | the "provided" harness may be AMYPO's own: run it too if supplied |
| 2.32 | Submission: 3–5 min demo video; one-page summary | files in the submission | | outside the code |

## PS4 — personalized content suggestion engine

| # | Requirement (official wording, shortened) | Evidence that proves it | Status | Notes |
|---|---|---|---|---|
| 4.1 | `POST /api/v1/recommend` `{student_id, top_k, context.current_topic?}` | `test_phase19_ps2_ps4.py::test_api_recommend_contract_and_mastery`; T-API | | |
| 4.2 | Response `{student_id, generated_at (ISO-8601), recommendations[{content_id, title, score, reason}]}` | T-API; B-API "Contract problems: none" over all measured requests | | |
| 4.3 | `GET /api/v1/students/{id}/mastery` | `test_phase19_ps2_ps4.py::test_api_recommend_contract_and_mastery`; T-API | | |
| 4.4 | `GET /api/v1/health` | `test_phase19_ps2_ps4.py::test_api_health` | | |
| 4.5 | Uses past quiz/assignment performance | `test_phase19_ps2_ps4.py::test_a_weak_topic_is_reinforced_with_the_learners_numbers`, `::test_api_assessment_updates_mastery_and_recommendations` | | |
| 4.6 | Uses topic-wise mastery levels | `test_phase19_ps2_ps4.py::test_mastery_is_a_recency_weighted_mean_shrunk_to_the_prior`; mastery vs `topic_mastery.csv` (E-PS4-OFF "reference_mastery", reference only) | | |
| 4.7 | Uses time spent and engagement patterns per content type | `store.engagement_summary` tests (phase50); ranking feature test (phase49) | | |
| 4.8 | Uses content difficulty and format metadata | `test_phase19_ps2_ps4.py::test_preferences_change_the_ranking`; phase49 | | |
| 4.9 | Recommends next lesson, practice set or revision material | `kind` field tests (phase49) | | |
| 4.10 | Adaptive path: initial assessment and learner profile | `adaptive.plan` diagnostic tests (phase49); `tests/test_phase21_learning_paths.py` (placement) | | |
| 4.11 | Adaptive path: curriculum graph with prerequisites; gap identification; prioritised sequencing | `test_phase19_ps2_ps4.py::test_weak_prerequisites_come_before_the_requested_topic`; adaptive-plan sequence tests (phase49) | | |
| 4.12 | Real-time adaptation: reinforcement when struggling | `test_phase19_ps2_ps4.py::test_api_assessment_updates_mastery_and_recommendations` | | |
| 4.13 | Real-time adaptation: acceleration / skip redundant content on mastery | `test_phase19_ps2_ps4.py::test_mastered_topics_skip_easy_material_and_advance` | | |
| 4.14 | Engagement metrics (skips, re-reads) adjust delivery | engagement-signal tests (phase49/50) | | |
| 4.15 | Mandatory component: Data Ingestion & Preprocessing for the five files | `test_phase19_ps2_ps4.py::test_ingestion_preprocesses_and_reports_dropped_rows`; five-file ingestion tests (phase50); `tests/test_phase52_eval_recommender.py::test_find_and_load_the_official_files` | | |
| 4.16 | Mandatory component: Student Profile & Mastery Tracker | phase50 tests; `/mastery` contract | | |
| 4.17 | Mandatory component: Content Representation / Embedding Layer | `content_embedding` tests (phase50); `info()` in B-MEM child report | | |
| 4.18 | Mandatory component: Recommendation Ranking Model, local | phase49 ranking tests; ablation report | | |
| 4.19 | Mandatory component: Explainability — no recommendation without a reason | contract test over every item (T-API); B-API contract check over all measured requests | | |
| 4.20 | Mandatory component: REST API Layer | T-API; `docs/openapi.yaml` | | |
| 4.21 | Mandatory: documentation, deployment package, automated test suite, evaluation harness | `docs/`, `Dockerfile`, full pytest run count, `tools/eval_recommender.py` | | |
| 4.22 | IR metrics vs held-out log: Precision@5, Recall@5, NDCG@10 (40%) | E-PS4-OFF — **BLOCKED** (held-out log withheld for judging); SYNTHETIC: E-PS4; formulas hand-checked in `tests/test_phase52_eval_recommender.py::test_precision_recall_hit_rate_by_hand`, `::test_ndcg_by_hand` | | |
| 4.23 | Simulated engagement lift: offline replay vs popularity/random, logged completion as proxy reward (20%) | E-PS4(-OFF) "Simulated engagement lift" section with bootstrap 95% CIs; `::test_replay_by_hand`, `::test_replay_summary_lift_and_zero_baseline` | | synthetic logs are completion-only: replay completion rate is 1 by construction |
| 4.24 | Human judge panel: 3 mentors rate 20 sampled sets (30%) | 20 sampled recommendation sets exported with reasons (e.g. `GET /api/v1/recommend` over 20 students) | | outside automated tests |
| 4.25 | Latency < 1 s per /recommend at p95 | B-API /recommend p95 (HTTP, warm-up excluded); in-process figure from E-PS4 / B-MEM is supporting only | | |
| 4.26 | Footprint ≤ 4 GB RAM, CPU-only acceptable | B-MEM: recommend-only process peak RSS; full server peak RSS during B-API; GPU memory listed apart | | the full server includes the NLI model (PS2) |
| 4.27 | No third-party paid APIs anywhere | security review; offline test run | | |
| 4.28 | Single-command containerised start | `docker compose up --build` log + health 200 | | |
| 4.29 | No student PII leaves the local environment | `docs/security.md`: outbound-call audit, logging review | | |
| 4.30 | Data handling: no re-identification; delete data after the event | `docs/security.md` / deployment doc: data location and deletion command | | |
| 4.31 | Submission package items 1–9 (as PS2 2.25–2.32) | as above | | |

## Measured facts to copy into the README / model card (fill from the report files only)

| Fact | Value | Report file | Command |
|---|---|---|---|
| PS2 internal detection accuracy / P / R / F1 / FPR | | | E-PS2 |
| PS2 /verify latency warm p95 / max; cold first call | | | B-API |
| PS4 synthetic P@5 / R@5 / NDCG@10 (nexora vs popularity vs random) | | | E-PS4 |
| PS4 synthetic engagement lift vs popularity / random (95% CI) | | | E-PS4 |
| PS4 /recommend HTTP p95 | | | B-API |
| Recommend-only process peak RSS | | | B-MEM |
| Full server peak RSS (and GPU memory, separately) | | | B-MEM |
| Test suite: passed / failed / skipped | | | `python -m pytest -q` |
