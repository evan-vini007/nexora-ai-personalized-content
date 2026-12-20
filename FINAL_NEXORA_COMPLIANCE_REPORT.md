# NEXORA — final PS2 + PS4 compliance report

Date: 2026-12-21. Branch `stabilization-audit` (not pushed). Phase start: `deb8f31` (audit:
`NEXORA_COMPLIANCE_AUDIT.md`). Machine: i5-13420H, 15.6 GB RAM, RTX 3050 4 GB, Windows 11.

**Read this first.** The official PS2 benchmark and the official PS4 data export are distributed by
AMYPO at the event and were not available. Every accuracy or ranking number below comes from **our
own test sets** (PS2: 54 and 24 labelled responses written by the team; PS4: 300 synthetic
learners). These are internal results, not official benchmark results. The rows that depend on the
official data are marked **BLOCKED**, not PASS. The tools that will produce the official numbers
are built and tested (`tools/eval_ps2.py --official`, `tools/eval_recommender.py --official-dir`).

Status values: **PASS** = implemented, with tests or measurements as evidence · **PARTIAL** =
implemented with a stated gap · **BLOCKED** = needs the official data · **FAIL** = not met.

## Compliance matrix

| Requirement | Status | Evidence | Remaining work |
|---|---|---|---|
| PS2 API: `POST /api/v1/verify`, official request and response | PASS | `tests/test_phase51_api_contract.py` (both FastAPI and Flask clients); `verdict` always one of the 4 official values (`tests/test_phase48_ps2_contract.py`; "verdict inside the official enum 1.0" in `evaluation/ps2_responses_v2-2026-12-21-integrated.md`); 300 HTTP calls in `evaluation/bench_api-2026-12-21-*.md` | — |
| PS2/PS4 `GET /api/v1/health` | PASS | contract tests; reports verifier `loaded` and `warm`, generator, knowledge base, learner store | — |
| PS2 AI Response Analyzer (claims) | PASS | `claims.py`; test suites phase 4, 23, 33 | — |
| PS2 reliability scoring | PASS | `reliability.py`, `trust.py`; formulas in `RELIABILITY.md`; every report says `methodology.calibrated: false`; internal calibration ECE 0.041 (descriptive) | The scores are heuristic, not calibrated probabilities (stated in every report) |
| PS2 contradiction detection | PASS | two-way NLI against evidence, conflicts between claims, deterministic name/year/count mismatch (`verification.mismatch`, `tests/test_phase48_ps2_mismatch.py`); internal sets: precision 1.00, recall 0.958 / 0.929 | Real-model recheck: "Python was created by James Gosling in 1975" is still *unverifiable*. Evidence selection drops the Wikipedia lead that names Guido van Rossum, so the mismatch check never sees it |
| PS2 source verification and citations | PARTIAL | `citations.py`: URL, DOI, (Author, Year), [n] with a reference list, attributions; checks format, the year and existence in the source context or knowledge base; source credibility tiers per evidence item; 37 tests; real check: a future-year citation is flagged malformed and an unknown DOI stays unverified | Offline, the existence of an outside paper cannot be proven or disproven: such a citation is "unverified", never "fabricated". One internal citation item (cite-2) is still missed. Credibility tiers are fixed, not measured |
| PS2 facts / assumptions / opinions / inferences | PARTIAL | `claim_kinds.py`; only facts and inferences are judged; 0 of 6 labelled opinions checked as fact (internal) | Wording rules only: a false fact phrased as "Assume that…" is not checked |
| PS2 explainability | PASS | every flagged span has reason, explanation, classification, verification verdict, evidence (source, type, credibility), source reference and confidence (coverage table in the integrated PS2 report); browser tests: verification 17/17, final round 25/25 | Evidence and source reference are present on about 80% of spans; spans for "no evidence found" have none by definition |
| PS2 analysis time < 10 s | PASS | over HTTP, after warm-up, p95 / max: GPU 0.74 / 0.76 s; CPU 3.10 / 3.59 s; Docker (CPU) 6.78 / 7.31 s | A request sent during the verifier's warm-up (30 s after start on the CPU, 217 s in Docker) waits for it; `/api/v1/health` reports `warm` |
| PS2 detection accuracy, precision, recall, FPR on the official benchmark | **BLOCKED** | Internal only: 54 responses accuracy 0.977, P 1.00, R 0.958, FPR 0.00; 24 responses 0.958 / 1.00 / 0.929 / 0.00 | Run `tools/eval_ps2.py --official` on the benchmark at the event |
| PS4 data ingestion and preprocessing | PASS | the five official files by name (`ingest.py`, `tools/ingest_learning_data.py --dir`), difficulty-scale detection, rejected rows reported, dry run; `tests/test_phase50_ingestion.py`; synthetic official-format end-to-end load: 0 dropped | Not yet run on the real export |
| PS4 student profile and mastery tracker | PASS | `mastery.py` (from scores only); profile with attempts, time spent, quizzes, assignments, progress, engagement per format; schema versioning with automatic backups (`migrations.py`); tests phase 50 | — |
| PS4 content representation / embedding layer | PASS | `content_embedding.py`: TF-IDF + truncated SVD + metadata (difficulty, format, duration), numpy only, no model download; 119 items, 75 dims, 134 ms; used as ranking signals (similarity, novelty) and for topic matching | Generic catalog titles: within a topic, resources differ mostly by metadata |
| PS4 recommendation ranking model | PASS | `recommender.py` (12 documented features, prior weights) + `ranking_model.py` (local logistic learning-to-rank with non-negative weights, blended with the prior, AUC on held-out learners); internal: NDCG@10 0.513 vs popularity 0.096 | No ablation run. Weights fitted on synthetic behaviour made the ranking worse (0.352 vs 0.516), so the prior is the default and fitting is a manual step |
| PS4 explainability (every recommendation has a reason) | PASS | the API refuses to send a recommendation without a reason (500 `contract_violation`, tested); 1000 HTTP recommendations passed the contract check | — |
| PS4 `POST /api/v1/recommend` and `GET /api/v1/students/{id}/mastery` | PASS | contract tests; HTTP benchmark | — |
| PS4 adaptive learning (diagnostic, gaps, prerequisites, reinforcement, acceleration, engagement) | PASS | `adaptive.py`, `GET /api/v1/students/{id}/adaptive-plan`; feedback-loop tests (`tests/test_phase49_ps4_adaptive.py`); a new topic is held back while a prerequisite was assessed weak (integration fix); re-reads and skips change ranking | — |
| PS4 latency < 1 s p95 | PASS | over HTTP: 70.9 ms (server with GPU verifier, 500 requests over 253 learners), 65.1 ms (CPU), 281.5 ms (Docker) | — |
| PS4 memory ≤ 4 GB RAM | PASS | recommend-only process 42.8 MB peak; whole NEXORA server with the verifier on the CPU 2.23 GB peak (it was 3.95 GB until this phase lowered the CPU batch to 8); Docker 2.56 GiB; GPU memory reported separately, never counted as RAM | The language model (Ollama) is a separate process and its CPU RAM was not measured; PS4 does not use it |
| PS4 IR metrics and engagement lift on the official held-out log | **BLOCKED** | Internal synthetic: P@5 0.369, R@5 0.414, NDCG@10 0.513; replay captured completion 0.450 vs popularity 0.126 (lift 3.56, 95% CI 3.02–4.27) | Run `tools/eval_recommender.py --official-dir … --heldout-engagement …` at the event |
| No paid / third-party APIs | PASS | `docs/security.md` S1–S2: the only outbound calls go to the local Ollama | — |
| Data privacy (no PII leaves the machine; delete after use) | PARTIAL | CORS limited to the app's own origins (fixed, tested); port bound to 127.0.0.1 in Docker; `--purge SOURCE` deletes an imported dataset (fixed, tested) | Open (`docs/security.md`): imported learners readable by any local caller (S5), admin CSRF via loopback (S7), no account deletion (S9), CSP/Host allow-list (S13–S14) |
| Containerization (single command) | PARTIAL | `docker compose build nexora` + `up -d --no-deps nexora` verified 2026-12-21: healthy, both official endpoints answered, memory cap respected (`docs/deployment.md`, Status) | The compose `ollama` service was not run (it would download the 1.9 GB model again); the full `docker compose up --build` on a clean machine is unverified |
| OpenAPI documenting every endpoint | PASS | `docs/openapi.yaml`, also served at `/docs`; a test checks every `/api/v1` route is documented and every `$ref` resolves | — |
| Architecture diagram, model card, README, one-page summary | PASS | `docs/architecture.png`, `docs/model_card.md`, `README.md`, `docs/summary.md` | Demo video not made |
| Existing NEXORA features preserved | PASS | full suite and browser suites below | — |

## Tests (run on the finished code)

| Suite | Result |
|---|---|
| pytest, all 65 test files (run in 4 batches because of memory) | **1545 passed, 0 failed** at `8f09fde`; the purge test added after it also passes (1546 tests now). 1116 at phase start |
| New tests this phase | PS2 phase 48 (117), PS4 phase 49 (28), data and embedding phase 50 (28), API phase 51 (201), evaluation phase 52 (51), integration phase 53 (4) |
| Browser (Chrome via CDP, FastAPI server) | PS4 14/14, prepared courses + content verification 32/32, verification 17/17, final round 25/25, learning 39/39, XSS 16/16 |
| Real-model PS2 evaluation (GPU) | internal sets above (`evaluation/ps2_responses_v{1,2}-2026-12-21-integrated.md`) |
| HTTP and memory benchmarks | `evaluation/bench_api-2026-12-21-{gpu,cpu,docker}.md`, `evaluation/bench_memory-2026-12-21-{server-gpu,cpu,recommend-only}.md` |
| Docker | image built and started, healthy (above) |

## What was done, by workstream (six agents in separate worktrees, merged after review)

1. **PS2 verification:** official verdict enum plus a five-way `classification`; citation verification; statement kinds; deterministic mismatch check; source credibility; every span carries the explanation fields; RELIABILITY.md documents the formulas. A bug was fixed: evidence titles in reports were always null.
2. **PS4 recommendation:** kind and per-factor contributions for each recommendation, ranking info, content-similarity and behaviour signals, a local learning-to-rank tool with the prior as default, and the adaptive plan.
3. **Data and embedding:** official five-file ingestion, a reference mastery table kept apart from computed mastery, the mastery profile, migrations with backups, and the content embedding layer.
4. **API:** the official contracts are enforced where responses leave the server, the adaptive-plan route was added, input validation tightened, OpenAPI is complete and merged into `/docs`, and 201 contract tests were added.
5. **Evaluation:** official-data adapters, accuracy, calibration, confidence intervals, the replay engagement lift, and the HTTP and memory benchmarks.
6. **Deployment, security and docs:** Docker fixes (FastAPI on 8000, localhost binding, model-aware healthcheck, memory caps), the security review, the architecture diagram, model card, README, summary and judge guide.

**Found and fixed during integration and measurement:**
- **Recommendation exclusion.** With the real embedding, the recommender offered Recursion to a learner whose Loops score was 30%.
- **Open CORS.** Any origin was allowed (S4).
- **Deleted database.** A learner database deleted at runtime lost its tables.
- **Dataset loader.** The PS2 loader dropped labelled opinions and contradiction pairs, so two checks read "0 of 0".
- **CPU verifier memory and warm-up.** On the CPU the verifier kept the server at 3.9 GB, and the first request waited about 50 s behind a warm-up that health did not report.
- **Surname matches.** Cited people were matched to encyclopedia articles by surname ("Smith (metalwork)").
- **Dataset deletion.** There was no way to delete an imported dataset (S8).
- **Course preparation in Docker.** It ran by default in the container.

## Not done or not verified

- Official PS2 and PS4 evaluations: BLOCKED until the data is available.
- PS2: name/date swaps whose correcting passage is not selected as evidence (the Gosling example); the existence of outside citations cannot be checked offline.
- PS4: no one-feature-at-a-time ablation; ranking weights are not fitted on real data.
- Docker: the `ollama` service and a clean-machine `docker compose up --build` are not verified; `pids_limit` was not tested with Java code checks.
- Security items S5, S7, S9, S12–S14 remain open (`docs/security.md`).
- Demo video: not made.

**Not production-ready.** Important acceptance criteria are still unverified (the official benchmarks and the full compose start), and some security items are open.
