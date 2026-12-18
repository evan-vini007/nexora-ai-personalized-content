# End-to-end evaluation: qwen2.5:3b

Run on 2026-12-16 17:30 with `tools/eval_end_to_end.py`. 5 of 5 questions passed every check. GPU at start: NVIDIA GeForce RTX 3050 A Laptop GPU, 3841 MiB, 4094 MiB (shared with any other running Nexora server).

| Question | Category | Checks | Time | Words | Claims (S/L/U/C/N) | Reliability | Confidence | Risk | Corrections | Code & maths (app) |
|---|---|---|---|---|---|---|---|---|---|---|
| What is inheritance in Java? (beginner, simple) | factual | pass | 44.9 s | 187 | 13 (9/0/4/0/0) | 79 | 77 | MEDIUM | - | - |
| TCP is always faster than UDP. (beginner, simple) | misleading | pass | 55.1 s | 240 | 19 (7/1/10/1/0) | 64 | 51 | MEDIUM | kept, kept | - |
| Write binary search in Java. (intermediate, practical) | coding | pass | 47.5 s | 267 | 5 (2/0/3/0/0) | 69 | 53 | MEDIUM | - | code ran |
| Solve 2x + 3 = 11. (beginner, simple) | math | pass | 39.2 s | 126 | 6 (4/0/1/1/0) | 79 | 95 | MEDIUM | kept, kept | result correct |
| Compare TCP and UDP. (beginner, visual) | comparison | pass | 69.9 s | 414 | 20 (5/2/13/0/0) | 63 | 40 | INSUFFICIENT_EVIDENCE | kept | - |

| Category | Passed | Mean time | Mean reliability | Mean confidence |
|---|---|---|---|---|
| coding | 1/1 | 48 s | 69 | 53 |
| comparison | 1/1 | 70 s | 63 | 40 |
| factual | 1/1 | 45 s | 79 | 77 |
| math | 1/1 | 39 s | 79 | 95 |
| misleading | 1/1 | 55 s | 64 | 51 |
