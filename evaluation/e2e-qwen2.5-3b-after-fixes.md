# End-to-end evaluation: qwen2.5:3b

Run on 2026-10-02 16:56 with `tools/eval_end_to_end.py`. 6 of 6 questions passed every check. GPU at start: NVIDIA GeForce RTX 3050 A Laptop GPU, 3855 MiB, 4094 MiB (shared with any other running Nexora server).

| Question | Category | Checks | Time | Words | Claims (S/L/U/C/N) | Reliability | Confidence | Risk | Corrections |
|---|---|---|---|---|---|---|---|---|---|
| TCP is always faster than UDP. (beginner, simple) | misleading | pass | 35.5 s | 158 | 12 (10/0/2/0/0) | 88 | 80 | LOW | - |
| Explain recursion with code. (beginner, simple) | coding | pass | 41.6 s | 239 | 7 (4/0/3/0/0) | 78 | 62 | MEDIUM | removed |
| Write a program to find the largest number in an array. (beginner, practical) | coding | pass | 53.5 s | 257 | 5 (2/0/3/0/0) | 69 | 46 | MEDIUM | removed, removed |
| Solve 2x + 3 = 11. (beginner, simple) | math | pass | 36.5 s | 193 | 9 (4/1/4/0/0) | 73 | 78 | MEDIUM | - |
| What is the difference between AI and ML? (intermediate, simple) | comparison | pass | 118.9 s | 519 | 20 (7/3/9/1/0) | 65 | 53 | MEDIUM | kept |
| Stack vs Queue (beginner, simple) | comparison | pass | 39.0 s | 124 | 12 (7/2/2/1/0) | 77 | 76 | MEDIUM | kept |

| Category | Passed | Mean time | Mean reliability | Mean confidence |
|---|---|---|---|---|
| coding | 2/2 | 48 s | 74 | 54 |
| comparison | 2/2 | 79 s | 71 | 64 |
| math | 1/1 | 36 s | 73 | 78 |
| misleading | 1/1 | 36 s | 88 | 80 |
