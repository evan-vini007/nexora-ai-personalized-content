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
| Coding | a code block in the requested language; **Python parses** and **Java compiles** (javac, compile only, never executed) |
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

### End-to-end, qwen2.5:3b: interrupted run

`e2e-qwen2.5-3b-interrupted.log`: the run was stopped by the development
environment after 22 of 27 questions because the computer ran critically
low on memory (3 GB of 15.6 GB free; another Nexora server was holding
its own copy of the models at the same time).

| Category | Passed |
|---|---|
| Factual | 4/4 |
| Misleading statements | 3/3 (each statement verified as contradicted; each answer opened with a verdict; reliability 89-96%) |
| Coding | 3/3 (Java compiles, Python parses) |
| Mathematics | 4/4 (x = 4, 36, 1/6) |
| Comparison | 2/3 ("Stack vs Queue" was treated as a statement to fact-check) |
| Explanation | 2/3 (one fell back to the rule-based generator, see below) |
| Broad | 1/2 run (one fell back) |
| Personalization | not reached |

Three questions took about 850 s and two of them ended in the rule-based
fallback: each model call waited out its full deadline while the system
was short of memory. Fixed after this run: "Stack vs Queue" is a topic,
not a statement (a statement needs a verb), and after one model call
times out the following calls of the same question fail at once instead
of each waiting 180 s. A complete run is still to be done.
