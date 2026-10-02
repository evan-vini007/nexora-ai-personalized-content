# End-to-end evaluation: qwen2.5:3b

Run on 2026-10-02 16:42 with `tools/eval_end_to_end.py`. 4 of 4 questions passed every check. GPU at start: NVIDIA GeForce RTX 3050 A Laptop GPU, 3847 MiB, 4094 MiB (shared with any other running Nexora server).

| Question | Category | Checks | Time | Words | Claims (S/L/U/C/N) | Reliability | Confidence | Risk | Corrections |
|---|---|---|---|---|---|---|---|---|---|
| TCP is always faster than UDP. (beginner, simple) | misleading | pass | 26.9 s | 107 | 5 (3/0/2/0/0) | 78 | 69 | MEDIUM | - |
| Explain recursion with code. (beginner, simple) | coding | pass | 48.5 s | 276 | 16 (6/1/9/0/0) | 63 | 59 | MEDIUM | removed |
| Write a program to find the largest number in an array. (beginner, practical) | coding | pass | 48.2 s | 208 | 9 (2/0/7/0/0) | 59 | 45 | HIGH | removed, removed |
| Solve 2x + 3 = 11. (beginner, simple) | math | pass | 38.5 s | 194 | 5 (3/0/2/0/0) | 75 | 75 | MEDIUM | - |

| Category | Passed | Mean time | Mean reliability | Mean confidence |
|---|---|---|---|---|
| coding | 2/2 | 48 s | 61 | 52 |
| math | 1/1 | 38 s | 75 | 75 |
| misleading | 1/1 | 27 s | 78 | 69 |
