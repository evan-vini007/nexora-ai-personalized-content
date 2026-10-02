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

## Results (2026-10-02)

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

### End-to-end, qwen2.5:3b: complete run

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
still to be done.

Still open: a comparison-table cell, "Stack's usage is undo operations in
text editors", was marked contradicted by a sentence that actually
supports it ("stacks are used for ... undo features"). Table cells are
flagged, never edited, so it lowers the score but does not change the
answer.

### llama3.2:3b comparison: incomplete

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
