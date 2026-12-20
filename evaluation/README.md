# Nexora evaluation

How well Nexora works is measured, not asserted. This folder holds the
measurements and how to reproduce them. Every number below comes from a
file in this folder.

## What is measured

### 1. Claim verification (`tools/eval_verification.py`)

Hand-labelled claims are checked by the real verifier (local NLI model,
curated notes + Simple English Wikipedia). For each claim the expected
verdict is:

* **supported** for true claims (likely supported is also accepted),
* **contradicted** for false claims,
* **not verified** for claims no source can settle (uncertain is also accepted).

Three sets, with different roles:

| Set | Role |
|---|---|
| `tests/data/verification_dev.json` | used while building the verifier; its scores are optimistic |
| `tests/data/verification_holdout.json` | written to be unseen, but it was later used to check fixes, so it is no longer independent |
| `tests/data/verification_holdout_v2.json` | written on 2026-10-02 after all tuning and before running it; the **first run is the independent result** |

The two errors that matter most are reported separately: false claims
marked supported (the dangerous one) and true claims marked contradicted.

### 2. End-to-end answers (`tools/eval_end_to_end.py`)

The question set from the project brief runs through the same pipeline as
the web app (in-process). Each answer is checked with rules that do not
depend on another model:

| Category | Checks |
|---|---|
| Factual, explanation, broad | the right intent was detected; evidence was found; a reliability score was produced |
| Misleading statements | detected as a statement; the statement itself verified as **contradicted**; the answer opens with a verdict |
| Coding | a code block in the requested language; **Python parses** and **Java compiles** (javac, compile only; the evaluation's own check, separate from the app's code checks) |
| Mathematics | the correct result appears in the answer (x = 4, 36, 1/6) |
| Comparison | a Markdown comparison table |
| Personalization | the advanced answer is longer than the beginner and intermediate ones; story style opens with a story |

For every question the report records time per pipeline stage, answer
length, claim verdicts, reliability, verification confidence, risk level
and self-corrections.

## Reproducing

```
python tools/eval_verification.py --set holdout_v2 --json evaluation/verification_holdout_v2.json
python tools/eval_end_to_end.py
python tools/eval_end_to_end.py --model llama3.2:3b
```

Timings depend on the machine and on anything else using the GPU (for
example another Nexora server holding its own copy of the NLI model).
The measurements here were made on a laptop with an RTX 3050 (4 GB),
an i5-13420H and 16 GB of RAM.

## Evaluation harness for the official data (2026-12-20)

The official datasets (PS2 benchmark, PS4 five-file export and its withheld
held-out log) are handed out at the event; none is on this machine. The
harness is ready for them and every report says whether its data is
**OFFICIAL**, **INTERNAL** or **SYNTHETIC** (OFFICIAL only with an explicit
`--official`, refused for our own files). Requirements and the evidence for
each: `COMPLIANCE_MATRIX_TEMPLATE.md`.

| Tool | What it does |
|---|---|
| `tools/official_data.py` | Reads JSON / JSONL / CSV / TSV; maps PS2 fields (`--map response=..,label=..,context=..,spans=..` or a mapping JSON; common names found automatically; a missing field is an error naming the fields present; unreadable labels are all listed, never guessed). Finds and ingests the PS4 files through `backend/ingest.py`; `topic_mastery.csv` is a reference only |
| `tools/eval_ps2.py` | Adds detection **accuracy**, the confusion matrix, a label x classification table, correct statements flagged false (claim level), span P/R where span labels exist, explainability coverage of flagged spans, and calibration (reliability bins, ECE, Brier: internal and descriptive, not proof of calibration). `--check-only` validates a dataset without loading the model |
| `tools/eval_recommender.py` | Loads the official export into a fresh database; splits `cutoff` (fixed or `auto`), `per-student` (last share of each student's completions) or `heldout` (a separate held-out log); P@5, R@5, NDCG@10, HitRate@5 with bootstrap 95% intervals over students; **simulated engagement lift** by offline replay (definition in the tool's docstring) for nexora vs popularity vs random |
| `tools/bench_api.py` | /recommend and /verify latency over real HTTP against a running server (p50/p95/p99/max, warm-up excluded, cold first /verify call apart, contract checks) |
| `tools/bench_memory.py` | RSS (with children) of a recommend-only process and of a server PID during a load; GPU memory from nvidia-smi, reported apart, never added to RAM |

Tests: `tests/test_phase52_eval_ps2.py`, `test_phase52_eval_recommender.py`
(metric formulas against hand counts), `test_phase52_eval_bench.py`.

Synthetic baseline with the new harness, before the PS4 workstream changes
(recommender at commit `deb8f31`; `ps4_recommender_synthetic-2026-12-20-baseline-deb8f31.*`):
the ranking metrics reproduce the 2026-10-07 table exactly (nexora P@5 0.338,
R@5 0.380, NDCG@10 0.493, HitRate@5 0.853). Replay over 1353 held-out
opportunities, top 5: captured completion rate nexora 0.398 [0.370, 0.427],
popularity 0.126 [0.107, 0.146], random 0.041 [0.031, 0.053]; lift 3.15
[2.66, 3.82] over popularity and 9.61 [7.52, 12.93] over random. Synthetic
logs hold completions only, so the replay completion rate is 1 by
construction. SYNTHETIC, not an official result.

## Stabilisation audit (2026-10-20): hallucination detection

Data: `tests/data/ps2_responses_v2.json` (`tools/make_ps2_v2.py`), 54
responses in nine groups: supported paraphrases, single contradictions
(numbers, negation, swapped person, antonym, date), mixed true/false,
claims nothing available can decide, knowledge-base only, opinions /
predictions / hedges / reported beliefs, self-contradictions, and malformed
input. Written before the verifier was run on it. Items labelled
`hallucinated: null` can be decided by nothing available: they must not be
called trustworthy and must never be called false; they are left out of
precision and recall. Command:

```
python tools/eval_ps2.py --data tests/data/ps2_responses_v2.json --json evaluation/ps2_responses_v2.json --markdown evaluation/ps2_responses_v2.md
```

| Measure | First run (independent) | After the fixes (tuned on this set) |
|---|---|---|
| Precision / recall / F1 | 1.00 / 0.875 / 0.93 | 1.00 / 0.958 / 0.98 |
| False-positive rate | 0.00 | 0.00 |
| Flagged-span precision / recall | 0.96 / 0.875 | 1.00 / 0.958 |
| Verdict in the acceptable set | 51 / 54 | 53 / 54 |
| Undecidable items called false | 0 of 10 | 0 of 10 |
| Opinions/hedges checked as facts | 2 of 6 | 0 of 6 |
| Latency p50 / p95 (NLI on GPU) | 0.74 / 2.1 s | 0.63 / 1.0 s |

`ps2_responses_v2_baseline.*` is the first run, `ps2_responses_v2.*` the
latest. Faults found and fixed (`backend/verification.py`, `backend/claims.py`,
tests in `tests/test_phase33_verification_audit.py`):

- The swapped-subject rule let a sentence that only shares a claim's other
  words outweigh a sentence naming the subject: Troyes "is the capital
  city of the Aube department in France" made "Paris is the capital city of
  France" uncertain; a sentence about a film director's "first
  opportunity" did the same to "Python was first released in 1991".
- "At sea level, water freezes at 50 °C": the subject was read as "sea",
  so the self-consistency check never compared it with "Water freezes at
  0 °C".
- "Historians may never agree ..." and "Some people believe ..." were
  checked as facts.
- "IPv6 addresses are 64 bits long" stayed a conflict: contradicted (1.00
  both ways) by two sources, "supported" (0.74) by a sentence about the
  first 64 bits of an address. Two different sources contradicting at
  ≥ 0.95 both ways now beat support below 0.80.
- Uncertain claims showed whichever premise had the highest entailment
  as evidence, often an off-topic one; now the most relevant one.
- The Reliability page's overview card ignored self-contradictions and
  could say "Every claim is supported" next to a "Misleading" report.

Still missed: "A deadlock can occur even when there is no circular wait"
against "the four necessary conditions are ... circular wait" (NLI
contradiction 0.19). The model does not draw the inference from
"necessary"; the claim stays uncertain, not supported.

Regression check on the older sets after the fixes: `ps2_responses_v1`
recall 0.86 → 0.93, verdicts 22 → 23 of 24, false-positive rate 0, span
precision 1.00 (two true halves of self-contradictions are now labelled
`conflicting_sentences`); verification dev 36/38 (unchanged); holdout v2
30 → 31 of 40; no false claim marked supported and no true claim marked
contradicted on any set.

## Stabilisation audit (2026-12-16): performance

**Pages without the model** (`tools/bench_platform.py`, a learner enrolled
in all 9 courses with all 200 lessons studied, every module assessment
passed and 300 quizzes; answers ~120 KB each like real ones; 5 calls per
endpoint): every endpoint answers in a median of 2-61 ms; the profile is
the slowest at 159 ms median (520 ms on the first call).

**Verification** (`ps2_responses_v2`, NLI on the GPU): p50 0.19 s, p95
0.63 s, max 1.4 s.

**Answers with qwen2.5:3b** (`e2e-qwen2.5-3b-audit-perf.*`, 5 questions,
one level each): 5/5 passed, median 47.5 s (39-70 s). The same five
questions took a median of 35 s in the 2026-10-02 checks run and 53 s in
the first full run; the time goes to the model (answer 21-49 s, claim
extraction 1-17 s), with verification under 3.5 s and the rest under 1 s.

Answers are written one at a time (one GPU). Since this audit one
learner may have at most 2 waiting or running and one network address
at most 4 (`NEXORA_MAX_JOBS_PER_LEARNER` / `_PER_ADDRESS`); beyond that the
request is answered 429 "wait", so one browser cannot queue unlimited work
in front of everyone else (`tests/test_phase38_performance_audit.py`).

## PS2 and PS4 results (2026-10-07)

### PS2: hallucination detection on whole responses (`tools/eval_ps2.py`)

Data: `tests/data/ps2_responses_v1.json`, 24 responses with source context
(factual, hallucinated, partially correct, self-contradictory, unsupported,
multi-claim, citation, knowledge-base only). **Written by us before the first
run and not used for tuning; not the official benchmark.** First complete run
(an earlier attempt crashed on a console-encoding error after one item):
`ps2_responses_v1.json` / `.md`.

| Measure | Value |
|---|---|
| Hallucination detection precision | 1.00 (12 of 12 flagged responses contained a false statement) |
| Recall | 0.86 (12 of 14) |
| F1 | 0.92 |
| False-positive rate | 0.00 (0 of 10 correct responses rejected) |
| Flagged-span precision / recall | 0.95 / 0.84 |
| Verdict in the acceptable set | 22 / 24 |
| Latency p50 / p95 / max | 1.9 / 3.4 / 4.2 s (NLI on the GPU; target < 10 s) |

Misses: "The Sun orbits the Earth" found no evidence in the knowledge base
(unverifiable, not detected); a response claiming its source said plants
absorb oxygen to make glucose was not contradicted strongly enough
(partially reliable). Small set: one item moves recall by 0.07.

### PS4: recommendation ranking (`tools/eval_recommender.py --generate`)

Data: 300 **synthetic** learners from `tools/make_demo_learners.py` (seed 7),
loaded through the ingestion pipeline; rankings use only data before
2026-09-01; relevant = resources each learner completed after it.
`ps4_recommender_synthetic.json` / `.md`.

| Method | Precision@5 | Recall@5 | NDCG@10 | HitRate@5 |
|---|---|---|---|---|
| **NEXORA** | **0.338** | **0.380** | **0.493** | **0.853** |
| mastery-gap baseline | 0.159 | 0.179 | 0.225 | 0.453 |
| popularity | 0.062 | 0.068 | 0.096 | 0.253 |
| random | 0.045 | 0.052 | 0.073 | 0.207 |

Recommendation latency (live path, 100 learners): p50 11 ms, p95 52 ms;
recommender process memory 23 MB.

**Caveat.** The simulated learners' useful next resources depend on the same
kinds of signals the ranker uses (gap, prerequisites, difficulty, format). The
result shows how well the ranker recovers them from noisy observed scores
compared with baselines; it is not evidence of real learning gains. The same
harness runs on real data: load it with `tools/ingest_learning_data.py` and
pass `--db` and `--cutoff`.

### The complete loop with the real models (`tools/e2e_loop.py`)

See the latest run in `e2e_loop.log`.

## Results (2026-10-02)

### Complete runs with code execution and maths checks: qwen2.5:3b vs llama3.2:3b

`e2e-qwen2.5-3b-checks.json` / `.md` and `e2e-llama3.2-3b-checks.json` /
`.md`: all 27 questions with each model, run one after the other with
nothing else using the GPU, after every fix described further down.
These supersede the earlier partial runs.

| | qwen2.5:3b | llama3.2:3b |
|---|---|---|
| Questions passing every check | **27/27** | 26/27 |
| Personalization (advanced longer than beginner and intermediate) | **fail** (258 / 527 / 236 words) | pass (289 / 326 / 444 words) |
| Median time per question | **36 s** (max 75 s) | 57 s (max 162 s) |
| Mean reliability / verification confidence | 73% / 60% | 74% / 72% |
| Claims contradicted by evidence or exact checks | 3 | 12 |
| Self-contradictions found | 1 | 8 |

Per category (passed, mean time, mean reliability / confidence):

| Category | qwen2.5:3b | llama3.2:3b |
|---|---|---|
| Factual | 4/4, 43 s, 76% / 66% | 4/4, 67 s, 67% / 59% |
| Misleading statements | 3/3, 25 s, 81% / 74% | 3/3, 34 s, 95% / 94% |
| Coding | 3/3, 36 s, 74% / 62% | 2/3, 49 s, 72% / 62% |
| Mathematics | 4/4, 30 s, 81% / 81% | 4/4, 29 s, 79% / 97% |
| Comparison | 3/3, 48 s, 75% / 63% | 3/3, 92 s, 76% / 77% |
| Explanation | 3/3, 55 s, 62% / 37% | 3/3, 79 s, 63% / 58% |
| Broad | 4/4, 51 s, 68% / 52% | 4/4, 76 s, 71% / 64% |
| Personalization | 3/3, 43 s, 64% / 42% | 3/3, 55 s, 74% / 62% |

llama's one failure: for *binary search in Java* it wrote a method
without a class. The evaluation compiles code exactly as written, so it
fails; the app compiles such snippets inside a wrapper class and reports
"compiles (as a method inside a wrapper class); no main method to run".

**What the exact checks found in real answers** (re-checked with the
final checkers on the same answers; no model involved):

| Answer | Finding |
|---|---|
| qwen, *What is machine learning?* | Python imports `load_spam` from `sklearn.datasets`, which does not exist: **ImportError when run** |
| llama, *Explain neural networks* | numpy code fails: **operands could not be broadcast together** |
| llama, *How does a compiler work?* | Java sketch uses undefined types (`ParseTree`, ...) and empty methods: **does not compile** |
| llama, *Probability of rolling a 4* | "6/6 × 5/5 × ... × 1/1 = 1/6 × 5!/4! = 5/6": the product is 1, **recomputed wrong** |
| both, *Solve 2x + 3 = 11*, *15% of 240* | final result and every written step **correct** (SymPy) |
| 13 other code blocks | compiled and ran (Java and Python), or compiled (methods without `main`) |

Three findings of the first llama run were the checkers' fault and were
fixed before the re-check: several `public` classes in one Java snippet
(now compiled with only the `main` class public), `plt.show()` waiting on
a plot window until the time limit (plots are now drawn off-screen, and a
time-out is "not judged" instead of "failed"), and a list number read as
part of an equation ("1. 2x + 3 = 11"). In the qwen run, Keras's
`model.compile(...)` was mistaken for Python's `compile()` and not run;
it would now be reported as needing `keras`, which is not installed. A
missing library is "not run", not "failed".

Remaining false contradictions from text evidence (not exact checks):
qwen "UDP is not suitable for applications that require reliability"
and "the model memorizes the training data" (overfitting); llama
"feeding the preprocessed data to the model" (vs. *Optical mark
recognition*), two stack sentences about plates (vs. a card game and a
chapel), and "Find the middle index of the array" (vs. a readability
formula). These are the known weakness of keyword retrieval plus NLI:
evidence about a different thing that shares words.

**Choice:** qwen2.5:3b stays the default. It passed everything, is about
1.6× faster, and its answers contained far fewer contradicted claims and
self-contradictions. llama3.2:3b followed the length instruction for the
advanced level better and its evidence decided more of its claims
(higher confidence). qwen's advanced answer being shorter than its
intermediate one is a real personalization weakness in this run.


### Claim verification on the second held-out set (40 claims)

First and only independent run (`verification_holdout_v2.json`):

| Verdict | Precision | Recall |
|---|---|---|
| Supported | 94% (17/18) | 85% (17/20) |
| Contradicted | 100% (11/11) | 65% (11/17) |
| Not verified | n/a | 0% (all 3 became "uncertain", which is accepted) |

Exact match 28/40 (70%), accepted 31/40 (78%). **One false claim was
marked likely supported** ("javac turns Java directly into native
machine code", contradiction 0.97): a conflict between a supporting and a
contradicting sentence was resolved towards the better-matching
supporting one. The rule was changed so a conflict can never resolve
towards "supported". After that change (not independent any more,
since the set had been seen):

| Set | Accepted | Supported precision / recall | Contradicted precision / recall | False claims marked supported |
|---|---|---|---|---|
| dev (tuned on) | 36/38 | 100% / 91% | 100% / 92% | 0 |
| holdout v1 (seen) | 22/23 | 100% / 92% | 100% / 89% | 0 |
| holdout v2 (seen after first run) | 30/40 | 100% / 80% | 100% / 65% | 0 |

Reading: when Nexora says a claim is supported or contradicted it has been
right on every labelled claim since the change, but it leaves about a
fifth of true claims and a third of false claims "uncertain". The scores
on the tuned sets are optimistic; the first v2 run is the honest figure.

### End-to-end, qwen2.5:3b: first complete run (before the fixes)

`e2e-qwen2.5-3b.json` / `.md` (all 27 questions, nothing else using the
GPU). **25 of 27 passed every check.**

| Category | Passed | Mean time | Mean reliability | Mean verification confidence |
|---|---|---|---|---|
| Misleading statements | 3/3 | 42 s | 89% | 85% |
| Mathematics | 4/4 | 31 s | 77% | 78% |
| Broad (photosynthesis, inflation, neural networks, cloud) | 4/4 | 80 s | 77% | 67% |
| Factual | 4/4 | 66 s | 72% | 55% |
| Coding (Java compiles, Python parses) | 3/3 | 53 s | 64% | 58% |
| Explanation | 3/3 | 106 s | 64% | 41% |
| Personalization (beginner 299 < intermediate 557 < advanced 676 words) | 3/3 | 101 s | 63% | 48% |
| Comparison | 1/3 | 50 s | 72% | 63% |

Median time per question 58 s (max 152 s). Median time per stage:
understanding 2.5 s, evidence retrieval 0.1 s, answer generation 33 s,
claim extraction 18 s, verification 3.5 s, self-correction 0 s.

**Failures and what was changed because of them** (the full run above
was made before these changes):

1. *Comparison table missing (2 of 3 comparisons).* qwen2.5:3b ignored
   the instruction to add a table. Answers are now checked after
   generation, and one that misses a required table, code block or
   length is revised once with the missing items named.
2. *True sentences removed by self-correction.* Inspecting every edit
   (`e2e-qwen2.5-3b-corrections.json`) showed that sentences describing
   the answer's own code ("factorial(3) returns 6", "The function
   find_largest_number takes an array") were "contradicted" by Wikipedia
   sentences about other functions (contradiction 0.83 and 0.99).
   Sentences about the answer's code are now set aside as needing
   execution to check, a sentence is only removed at contradiction
   >= 0.90, and curated notes rank above encyclopedia passages on an
   equal keyword match.

After the changes, the affected questions were run again
(`e2e-qwen2.5-3b-after-fixes.json`, `e2e-qwen2.5-3b-after-fixes2.json`):
all 6, and then all 3 coding questions, pass, both comparisons now have a
table, and no sentence was removed from the coding answers. These re-runs
cover only the affected questions; a complete run after the changes is
done afterwards (see the top of this section).

Still open: a comparison-table cell, "Stack's usage is undo operations in
text editors", was marked contradicted by a sentence that actually
supports it ("stacks are used for ... undo features"). Table cells are
flagged, never edited, so it lowers the score but does not change the
answer.

### llama3.2:3b comparison: first, incomplete attempt (superseded)

`e2e-llama3.2-3b.json`: stopped by the development environment after 6
of 27 questions (system low on memory). All 6 passed. On those 6:

| Question | qwen2.5:3b time / reliability | llama3.2:3b time / reliability |
|---|---|---|
| What is inheritance in Java? | 43 s / 84% | 55 s / 66% |
| What is machine learning? | 101 s / 77% | 90 s / 83% |
| Explain TCP. | 41 s / 59% | 126 s / 70% |
| What is polymorphism? | 80 s / 67% | 121 s / 77% |
| Java recursion is always faster than iteration. | 33 s / 92% | 39 s / 83% |
| Machine learning is 100% accurate. | 30 s / 99% | 33 s / 95% |

Six questions are too few to choose a model. llama3.2:3b wrote longer
answers and was slower on most of them; reliability is mixed. qwen2.5:3b
stays the default. Note the licences: qwen2.5:3b is under the Qwen
Research License (non-commercial), llama3.2:3b under the Llama 3.2
Community License.

### Interrupted first attempt

`e2e-qwen2.5-3b-interrupted.log`: an earlier qwen run stopped after 22
questions while another Nexora server held its own copy of the models.
Three questions took about 850 s and two fell back to the rule-based
generator because each model call waited out its deadline. This led to
the streamed Ollama client with a total deadline and the circuit breaker
that makes later calls fail fast after one failure.
