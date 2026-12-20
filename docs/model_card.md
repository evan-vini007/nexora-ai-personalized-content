# NEXORA model and technique card

All models run locally. No paid or third-party AI API is called at any point
(`docs/security.md`, S1-S2). Every number below names the file it comes from;
Numbers marked "after this phase" were measured on 2026-12-21 on the
integrated build. Results on our own test sets are **internal
results**: the official PS2 benchmark and PS4 dataset were not available
(`NEXORA_COMPLIANCE_AUDIT.md`, "Environment").

## 1. Models

| Component | Model / technique | Configuration | Runs on | Licence |
|---|---|---|---|---|
| Content generation, question classification, claim splitting (app), quiz and lesson writing | **qwen2.5:3b**, 4-bit (Q4) via Ollama | `NEXORA_LLM_MODEL=qwen2.5:3b`; temperature 0.3 by default; context 4096 tokens (`NEXORA_LLM_NUM_CTX`); keep-alive 30 min; timeouts in `backend/config.py` | GPU (4 GB) or CPU, in the Ollama process | Qwen Research License (research / non-commercial) |
| Alternative answer model (evaluated, not default) | llama3.2:3b (Q4) | `NEXORA_LLM_MODEL=llama3.2:3b` | as above | Llama 3.2 Community License |
| Claim verification, contradiction detection, quiz key check | **MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli** (folder `models/nli-deberta-v3-base-mnli-fever-anli/`) | cross-encoder, labels read from its `config.json`; max 384 tokens per pair, batches of 32 (`backend/nli.py`); fp16 on GPU, fp32 on CPU; `NEXORA_NLI_DEVICE=auto/cpu/cuda` | in the NEXORA process | MIT |
| Evidence retrieval | BM25 over SQLite FTS5 (Porter stemming) | curated notes (`knowledge/curated/`), uploads (`knowledge/user/`), optional Simple English Wikipedia (`tools/build_index.py`) | CPU | Wikipedia text: CC BY-SA |
| Topic mapping (PS4) | TF-IDF over topic names, aliases, outcomes and resource titles (`content_index.py`) | deterministic | CPU | — |
| Content embedding (PS4, added in this phase) | TF-IDF over each resource's text and metadata, reduced with truncated SVD (`content_embedding.py`, numpy only) | real catalog: 119 items, 75 dimensions (64 from text), built in 134 ms, about 0.3 MB (Agent 3 measurement, `content_embedding.info()`) | CPU | — |
| Mastery (PS4) | recency-weighted mean of scores shrunk to a level prior (`mastery.py`) | `DECAY=0.7`, `PRIOR_WEIGHT=0.5`, priors 0.3 / 0.5 / 0.7 | CPU | — |
| Recommendation ranking (PS4) | candidate filtering + weighted linear scoring; weights fitted from interactions with the hand-set weights as the prior (`ranking_model.py`, added in this phase) | see section 3 | CPU | — |

Model files: `models/README.md` (where to download, which files). The
language model is pulled with `ollama pull qwen2.5:3b` (or by the compose
`ollama` service on its first start).

## 2. PS2: hallucination detection and reliability

Approach (details and thresholds: `RELIABILITY.md`):

1. **Claim extraction** (`claims.py`): sentences, list items and table rows
   become atomic factual claims by rules; headings, code, questions,
   opinions, predictions and instructions are set aside with a reason.
   `/api/v1/verify` uses rules only; the app may refine claims with the
   language model. **Claim kind** (`claim_kinds.py`, added in this phase):
   fact / assumption / opinion / inference / citation / unverifiable; only
   facts are judged true or false.
2. **Citation check** (`citations.py`, added in this phase): URL, DOI,
   author-year, numeric and attribution citations; format validated and
   existence checked against the source context and the local knowledge base.
   Offline, "not found" is *unverified*, never *fabricated* on its own.
3. **Evidence**: passages from `source_context` and the knowledge base,
   narrowed to sentence windows about the claim's subject.
4. **NLI verdict** per claim: supported (entailment ≥ 0.80), likely
   supported (≥ 0.50), contradicted (contradiction ≥ 0.70 in **both**
   directions and above entailment), uncertain, not verified
   (`verification.py`: `SUPPORTED_MIN`, `LIKELY_MIN`, `CONTRADICTED_MIN`).
   Exposed as `verification_verdict` SUPPORTED / CONTRADICTED / UNCERTAIN.
   A conflict never resolves towards "supported".
5. **Self-consistency** (`check_consistency`): claims about the same subject
   checked against each other with the same two-way rule.
6. **Reliability** (`reliability.py`): expected share of correct claims;
   **confidence**: the share of the response the evidence decided.
7. **Report** (`trust.py`): hallucination probability = 1 − Π(1 − p) over
   contradicted claims and self-contradictions (unverified claims add
   nothing); `verdict` in the official enum (trustworthy / partially_reliable /
   misleading / fabricated) and `classification` adding `unverifiable`;
   decision accept / review / reject; flagged spans with offsets, reason,
   evidence, source reference, explanation and confidence.
8. **Self-correction** (app only): contradicted or unsupported absolute
   sentences are rewritten from the evidence and re-verified.

The scores are **heuristic and not calibrated** (`methodology.calibrated:
false` in every report). Calibration on the internal 54-response set: ECE 0.041, Brier 0.029
(`evaluation/ps2_responses_v2-2026-12-21-integrated.md`); descriptive only, few
items per bin, not proof of calibration.

Internal results (our own labelled sets, not the official benchmark):

| Set | Result | Source |
|---|---|---|
| 54 responses (`ps2_responses_v2`), first independent run | precision 1.00, recall 0.875, FPR 0.00 | `evaluation/README.md` (2026-10-20 table), `evaluation/ps2_responses_v2_baseline.md` |
| same set after fixes tuned on it | precision 1.00, recall 0.958, F1 0.979, FPR 0.00; latency p50 0.47 s, p95 0.98 s, max 1.34 s (NLI on GPU) | `evaluation/ps2_responses_v2.md` |
| 24 responses (`ps2_responses_v1`), first run, not used for tuning | precision 1.00, recall 0.86, FPR 0.00; span P/R 0.95 / 0.84; latency p95 3.4 s | `evaluation/ps2_responses_v1.md`, `evaluation/README.md` |
| 40 held-out claims (`verification_holdout_v2`), first run | supported precision 94 % (17/18), contradicted precision 100 % (11/11), contradicted recall 65 % | `evaluation/README.md` |
| After the compliance phase (citations, claim kinds), 54 responses | accuracy 0.977, precision 1.00, recall 0.958, FPR 0.00, span precision 1.00; 24 responses: 0.958 / 1.00 / 0.929 / 0.00 | `evaluation/ps2_responses_v{2,1}-2026-12-21-integrated.md` |

## 3. PS4: recommendation

* **Mastery** per topic (0-1): `(0.5 · prior + Σ w_i · s_i) / (0.5 + Σ w_i)`,
  `w_i = 0.7^(number of later attempts)`, prior from the declared level
  (beginner 0.3, intermediate 0.5, advanced 0.7; none 0.3). States: gap
  < 0.6 ≤ developing < 0.8 ≤ mastered (assessed topics only).
* **Candidates**: catalog resources not completed; removed when a
  prerequisite topic is clearly not ready (readiness < 0.35) or when they are
  easy material on a mastered topic.
* **Features** (each 0-1) and the hand-set weights (`recommender.WEIGHTS`):
  mastery gap 0.28, relevance to the current topic on the prerequisite graph
  0.22, difficulty fit (mastery + 0.1) 0.14, prerequisite readiness 0.12,
  reinforcement after a failed assessment 0.08, preferred format 0.06, fits
  available time 0.04, learning goal 0.03, popularity 0.03. Added in this
  phase: content-embedding similarity and engagement per format (prior
  weights, `recommender.WEIGHTS`: gap 0.252, relevance 0.198, difficulty_fit
  0.126, readiness 0.108, reinforcement 0.072, format_fit 0.054, similarity
  0.05, time_fit 0.036, engagement_fit 0.03, goal 0.027, popularity 0.027,
  novelty 0.02).
* **How the weights are justified** (`ranking_model.py`, added in this
  phase): the hand-set weights are the documented **prior**. When enough
  logged interactions exist (completions after a recommendation versus
  items shown and not taken), weights are fitted by a regularised
  learning-to-rank model that is pulled towards the prior; with little or
  no data the prior is used unchanged. The response says which in
  `ranking: {model, version}`. Fitting on synthetic learners only reproduces
  the simulator, so the synthetic results are a harness check, not proof of
  learning gains. Ablation (one feature removed at a time): **not done**. Fitting the weights
  on pre-cutoff synthetic behaviour lowered NDCG@10 from 0.516 to 0.352, so the
  prior stays the default and fitting is a manual operator step.
* **Explanation**: every recommendation has a non-empty reason naming its
  strongest factors with the learner's own numbers, plus `factors`
  (contribution per feature).
* **Adaptive plan** (`adaptive.py`, added in this phase): diagnostic topics
  when there is no evidence, gaps, and a prerequisite-ordered sequence with
  learn / reinforce / skip / advance.

Internal results (synthetic learners, not the official dataset):

| Set | Result | Source |
|---|---|---|
| 300 synthetic learners, temporal split, before this phase | NDCG@10 0.493 vs mastery-gap 0.225, popularity 0.096, random 0.073; P@5 0.338 vs 0.159 | `evaluation/ps4_recommender_synthetic.md` |
| latency, in process, 100 learners | p50 11 ms, p95 52 ms | `evaluation/ps4_recommender_synthetic.md` |
| After this phase (embedding, prior weights), 300 synthetic learners | NDCG@10 0.513, P@5 0.369 (popularity 0.096 / 0.062); replay captured completion 0.450 vs popularity 0.126; HTTP p95 70.9 ms | `evaluation/ps4_recommender_synthetic-2026-12-20-integrated.md`, `evaluation/bench_api-2026-12-21-gpu.md` |

## 4. Resource footprint

The PS4 requirement (model footprint ≤ 4 GB RAM, CPU-only acceptable) concerns
the recommender: it uses **no neural model** (TF-IDF, SVD, a linear ranker).
The generator and the NLI verifier serve PS2 and the content side and are
listed separately. **GPU memory (VRAM) is not RAM**: figures measured with
the models on the GPU say nothing about RAM.

| What | Value | Source |
|---|---|---|
| Recommender process memory (store + catalog + ranking, no models), before this phase | 23.1 MB | `evaluation/ps4_recommender_synthetic.md` |
| Recommend-only process RSS after this phase (with embeddings) | 42.8 MB peak | `evaluation/bench_memory-2026-12-21-recommend-only.md` |
| Full NEXORA server RSS, NLI on CPU, during 300 recommend + 53 verify calls | 2.23 GB peak (3.95 GB before the CPU batch was lowered to 8); GPU server 1.69 GB | `evaluation/bench_memory-2026-12-21-{cpu,server-gpu}.md` |
| Ollama with qwen2.5:3b, RAM when run on CPU | not measured | — |
| qwen2.5:3b on disk | 1.9 GB | `models/README.md` |
| NLI model on disk | 369 MB | `models/README.md` |
| `/api/v1/verify` latency, NLI on GPU, 54 responses | p50 0.47 s, p95 0.98 s, max 1.34 s | `evaluation/ps2_responses_v2.md` |
| `/api/v1/verify` latency over HTTP after warm-up, p95 / max | GPU 0.74 / 0.76 s; CPU 3.10 / 3.59 s; Docker (CPU) 6.78 / 7.31 s. Warm-up: 30 s after start (CPU), 217 s (Docker) | `evaluation/bench_api-2026-12-21-*.md` |
| `/api/v1/recommend` latency over HTTP, p95 | 70.9 ms (GPU server), 65.1 ms (CPU), 281.5 ms (Docker) | `evaluation/bench_api-2026-12-21-*.md` |
| One answer level with qwen2.5:3b (5 questions) | median 47.5 s (39-70 s) | `evaluation/README.md` (2026-12-16 performance audit) |
| Container caps (Docker) | nexora 4 GB, ollama 4 GB (`docker-compose.yml`, not yet verified by a run) | `docker-compose.yml` |

Measured on the development laptop (i5-13420H, 16 GB RAM, RTX 3050 4 GB)
unless stated otherwise.

## 5. Known limitations

* Verification is only as broad as the local knowledge base; claims it does
  not cover stay uncertain / not verified (by design, never counted as
  hallucinations). Retrieval is lexical (BM25): paraphrases with no shared
  words are missed.
* The NLI model judges sentences: some name and date swaps are missed
  ("Python was created by James Gosling ..." stayed unverifiable:
  `evaluation/fastapi_checks.md`, Test 7), and multi-hop inferences are
  not drawn.
* Reliability and hallucination probability are heuristic, not calibrated
  probabilities.
* Offline, a citation can be shown to be malformed or contradicted, but its
  existence on the web cannot be confirmed: "not found locally" is
  unverified.
* The official PS2 benchmark and PS4 dataset were not available; all
  results are on our own sets (PS4: synthetic learners).
* Ranking weights fitted from few interactions stay close to the hand-set
  prior; real learning gains are not demonstrated.
* qwen2.5:3b is slow on a 4 GB GPU and does not always follow length or
  style instructions (`evaluation/README.md`, 2026-10-02 runs). The CPU-only
  path (Docker) is much slower.
* The quiz needs an answer with at least 5 distinct facts.
