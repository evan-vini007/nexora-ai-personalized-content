# NEXORA model and technique card

All models run locally. No paid or third-party AI API is called at any point.

## Models

| Component | Model / technique | Size | Runs on | Licence |
|---|---|---|---|---|
| Content generation, question classification, claim splitting, quiz writing | **qwen2.5:3b** (Q4, via Ollama); llama3.2:3b supported | 1.9 GB on disk; ~2.2 GB GPU memory with a 4096-token context | GPU (4 GB) or CPU | Qwen Research License (non-commercial) |
| Claim verification, contradiction detection, quiz key check | **DeBERTa-v3-base NLI** (`nli-deberta-v3-base-mnli-fever-anli`) | 363 MB on disk | GPU or CPU (automatic fallback) | MIT |
| Evidence retrieval | BM25 over SQLite FTS5 | index 513 MB (curated notes + 157k Simple English Wikipedia articles) | CPU | Wikipedia: CC BY-SA |
| Content representation (PS4) | TF-IDF over topic names, aliases, outcomes, resource titles | < 1 MB in memory | CPU | — |
| Mastery (PS4) | recency-weighted mean of scores with a level prior | — | CPU | — |
| Recommendation ranking (PS4) | candidate filtering + weighted linear scoring of 9 features | — | CPU | — |

## PS2: hallucination detection and reliability

1. **Claim extraction** (`claims.py`): sentences of the response are split into
   atomic factual claims by rules (headings, code, questions, opinions and
   instructions are set aside). `/api/v1/verify` uses rules only (fast); the
   app may refine claims with the language model.
2. **Source verification** (`verification.py`): for each claim, evidence
   passages from the request's `source_context` and the local knowledge base are
   narrowed to the sentences about the claim's subject, and the NLI model scores
   entailment / contradiction. A contradiction must hold in **both directions**
   (claim vs passage and passage vs claim): one-way "contradictions" between
   related but different concepts were measured as the main false-positive
   source.
3. **Verdicts per claim**: supported, likely supported, uncertain, contradicted,
   or not verified (no evidence). Conflicting evidence is never resolved towards
   "supported".
4. **Self-consistency** (`check_consistency`): claims about the same subject are
   checked against each other with the same two-way rule.
5. **Reliability** (`reliability.py`): expected share of correct claims;
   supported claims count with their entailment probability, contradicted ones
   with 1 - contradiction probability, unknown ones 0.5; contradicting pairs are
   capped to sum to at most 1. **Confidence** is the share of the response the
   evidence decided.
6. **Validation report** (`trust.py`): hallucination probability
   = 1 - prod(1 - p) over contradicted claims and self-contradictions (unverified
   claims add nothing: unverified is not false); verdict trustworthy /
   partially_reliable / misleading / fabricated / unverifiable; decision accept /
   review / reject; flagged spans with character offsets, reason and evidence.
7. **Self-correction** (app only): contradicted, self-contradictory and
   unsupported absolute sentences are rewritten by the language model and
   re-verified; a rewrite is kept only if it verifies better.

Thresholds and the reasoning behind each are in `RELIABILITY.md`.

## PS4: recommendation

* **Mastery** per topic (0-1): `(0.5 * prior + sum(w_i * s_i)) / (0.5 + sum(w_i))`,
  `w_i = 0.7^(later attempts)`, prior from the declared level (0.3 / 0.5 / 0.7).
  States: gap < 0.6 <= developing < 0.8 <= mastered (assessed topics only).
* **Candidates**: catalog resources not completed; removed when a prerequisite
  topic is clearly not ready (readiness < 0.35) or when they are easy material
  on a mastered topic.
* **Features** (each 0-1) and weights: mastery gap 0.28, relevance to the current
  topic on the prerequisite graph 0.22, difficulty fit (mastery + 0.1) 0.14,
  prerequisite readiness 0.12, reinforcement after a failed assessment 0.08,
  preferred format 0.06, fits available time 0.04, learning goal 0.03,
  popularity 0.03. Prerequisites of a goal that are not ready rank first;
  resources unrelated to a named goal only fill remaining places; at most 2
  resources per topic.
* **Explanation**: the strongest factors, stated with the learner's numbers.
* Weights are set by hand (documented above), not learned: with no real
  interaction data available they could only be fitted to synthetic data, which
  would just reproduce the simulator. `tools/eval_recommender.py` is the harness
  for re-tuning them on the official dataset.

## Quiz

5-8 multiple-choice questions on distinct facts of the answer (analogies last);
local normalization and validation; duplicate detection on content words,
options and answers; keys checked by the NLI model and a blind re-answer;
invalid questions replaced once. See `backend/quiz.py`.

## Resource footprint (measured on the development laptop: i5-13420H, 16 GB RAM, RTX 3050 4 GB)

| What | Measured |
|---|---|
| Recommender process memory (store + catalog + ranking, no models) | 23 MB RSS |
| Recommendation latency, 100 learners, live path | p50 9-11 ms, p95 15-52 ms (target < 1 s) |
| `/api/v1/verify` latency, 24 benchmark responses, NLI on GPU | p50 1.9 s, p95 3.4 s, max 4.2 s (target < 10 s) |
| `/api/v1/verify` on generated answers, NLI on CPU | 5.8 s (259 words), **11.6 s** (157 words, 7 claims, more evidence passages): over the 10 s target on CPU; run the verifier on the GPU for the target |
| Language model | ~2.2 GB GPU memory (Ollama), 1.9 GB on disk |
| NLI model | 363 MB on disk |
| Full answer, all three levels, with verification (qwen2.5:3b, NLI on CPU while another NEXORA server shared the GPU) | 210-278 s (the chosen level appears first, after a few seconds of streaming) |
| MCQ quiz (5 questions written and checked) | 42-84 s typical; 73 s in the end-to-end run |

The PS4 limit (model footprint <= 4 GB RAM, CPU only) applies to the
recommender, which uses no neural model. The generator and verifier are the
PS2/content side and are listed separately.

## Known limitations

* Verification is only as broad as the local knowledge base; unknown claims stay
  unverified (by design, not counted as hallucinations).
* The NLI model judges sentences; subtle numerical or multi-hop errors can pass.
* Recommender weights are hand-set; evaluation so far is on synthetic learners.
* The quiz needs an answer with at least 5 distinct facts; short, analogy-heavy
  answers may not support a 5-question quiz.
