# End-to-end evaluation: llama3.2:3b

Run on 2026-10-02 16:34 with `tools/eval_end_to_end.py`. PARTIAL RUN: 6 of 6 questions passed every check. GPU at start: NVIDIA GeForce RTX 3050 A Laptop GPU, 3819 MiB, 4094 MiB (shared with any other running Nexora server).

| Question | Category | Checks | Time | Words | Claims (S/L/U/C/N) | Reliability | Confidence | Risk | Corrections |
|---|---|---|---|---|---|---|---|---|---|
| What is inheritance in Java? (beginner, simple) | factual | pass | 54.9 s | 271 | 9 (3/0/6/0/0) | 66 | 50 | MEDIUM | - |
| What is machine learning? (intermediate, simple) | factual | pass | 89.7 s | 343 | 20 (14/1/5/0/0) | 83 | 79 | LOW | rewritten |
| Explain TCP. (beginner, practical) | factual | pass | 125.7 s | 503 | 20 (8/3/8/0/1) | 70 | 59 | MEDIUM | rewritten |
| What is polymorphism? (intermediate, simple) | factual | pass | 121.3 s | 615 | 20 (11/3/5/0/1) | 77 | 67 | MEDIUM | - |
| Java recursion is always faster than iteration. (beginner, simple) | misleading | pass | 39.1 s | 129 | 15 (10/1/4/0/0) | 83 | 77 | LOW | - |
| Machine learning is 100% accurate. (beginner, simple) | misleading | pass | 33.2 s | 112 | 11 (10/1/0/0/0) | 95 | 95 | LOW | - |

| Category | Passed | Mean time | Mean reliability | Mean confidence |
|---|---|---|---|---|
| factual | 4/4 | 98 s | 74 | 64 |
| misleading | 2/2 | 36 s | 89 | 86 |
