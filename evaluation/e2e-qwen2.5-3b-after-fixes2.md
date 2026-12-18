# End-to-end evaluation: qwen2.5:3b

Run on 2026-10-02 17:00 with `tools/eval_end_to_end.py`. 3 of 3 questions passed every check. GPU at start: NVIDIA GeForce RTX 3050 A Laptop GPU, 3855 MiB, 4094 MiB (shared with any other running Nexora server).

| Question | Category | Checks | Time | Words | Claims (S/L/U/C/N) | Reliability | Confidence | Risk | Corrections |
|---|---|---|---|---|---|---|---|---|---|
| Write binary search in Java. (intermediate, practical) | coding | pass | 51.4 s | 334 | 7 (1/1/5/0/0) | 60 | 48 | HIGH | - |
| Explain recursion with code. (beginner, simple) | coding | pass | 42.5 s | 330 | 7 (2/2/2/0/1) | 69 | 53 | MEDIUM | - |
| Write a program to find the largest number in an array. (beginner, practical) | coding | pass | 42.5 s | 271 | 4 (2/0/2/0/0) | 74 | 64 | MEDIUM | - |

| Category | Passed | Mean time | Mean reliability | Mean confidence |
|---|---|---|---|---|
| coding | 3/3 | 45 s | 68 | 55 |
