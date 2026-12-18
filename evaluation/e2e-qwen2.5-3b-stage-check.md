# End-to-end evaluation: qwen2.5:3b

Run on 2026-12-18 21:50 with `tools/eval_end_to_end.py`. 3 of 3 questions passed every check. GPU at start: NVIDIA GeForce RTX 3050 A Laptop GPU, 3855 MiB, 4094 MiB (shared with any other running Nexora server).

| Question | Category | Checks | Time | Words | Claims (S/L/U/C/N) | Reliability | Confidence | Risk | Corrections | Code & maths (app) |
|---|---|---|---|---|---|---|---|---|---|---|
| What is inheritance in Java? (beginner, simple) | factual | pass | 38.6 s | 215 | 13 (9/1/3/0/0) | 80 | 69 | MEDIUM | - | - |
| TCP is always faster than UDP. (beginner, simple) | misleading | pass | 48.3 s | 203 | 12 (7/0/4/0/1) | 76 | 61 | MEDIUM | rewritten | - |
| Solve 2x + 3 = 11. (beginner, simple) | math | pass | 34.0 s | 120 | 7 (5/0/1/1/0) | 81 | 98 | MEDIUM | kept | result correct |

| Category | Passed | Mean time | Mean reliability | Mean confidence |
|---|---|---|---|---|
| factual | 1/1 | 39 s | 80 | 69 |
| math | 1/1 | 34 s | 81 | 98 |
| misleading | 1/1 | 48 s | 76 | 61 |
