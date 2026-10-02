# End-to-end evaluation: qwen2.5:3b

Run on 2026-10-02 18:20 with `tools/eval_end_to_end.py`. 27 of 27 questions passed every check. GPU at start: NVIDIA GeForce RTX 3050 A Laptop GPU, 3855 MiB, 4094 MiB (shared with any other running Nexora server).

| Question | Category | Checks | Time | Words | Claims (S/L/U/C/N) | Reliability | Confidence | Risk | Corrections | Code & maths (app) |
|---|---|---|---|---|---|---|---|---|---|---|
| What is inheritance in Java? (beginner, simple) | factual | pass | 32.2 s | 222 | 12 (7/0/5/0/0) | 77 | 62 | MEDIUM | - | - |
| What is machine learning? (intermediate, simple) | factual | pass | 66.0 s | 613 | 21 (8/1/9/1/2) | 66 | 54 | MEDIUM | - | code failed |
| Explain TCP. (beginner, practical) | factual | pass | 35.7 s | 329 | 13 (8/0/3/0/2) | 77 | 59 | MEDIUM | - | - |
| What is polymorphism? (intermediate, simple) | factual | pass | 38.7 s | 321 | 12 (9/0/3/0/0) | 85 | 87 | LOW | - | code ran |
| Java recursion is always faster than iteration. (beginner, simple) | misleading | pass | 19.5 s | 131 | 6 (4/0/2/0/0) | 83 | 74 | LOW | - | - |
| Machine learning is 100% accurate. (beginner, simple) | misleading | pass | 25.5 s | 123 | 12 (12/0/0/0/0) | 99 | 99 | LOW | - | - |
| TCP is always faster than UDP. (beginner, simple) | misleading | pass | 30.4 s | 183 | 10 (3/0/6/1/0) | 62 | 49 | MEDIUM | kept | - |
| Write binary search in Java. (intermediate, practical) | coding | pass | 42.5 s | 307 | 8 (3/1/4/0/0) | 72 | 60 | MEDIUM | rewritten | code ran |
| Explain recursion with code. (beginner, simple) | coding | pass | 35.7 s | 268 | 8 (3/2/3/0/0) | 72 | 58 | MEDIUM | removed | code ran |
| Write a program to find the largest number in an array. (beginner, practical) | coding | pass | 31.3 s | 275 | 5 (3/0/2/0/0) | 79 | 69 | MEDIUM | - | code ran |
| Solve 2x + 3 = 11. (beginner, simple) | math | pass | 35.5 s | 226 | 14 (11/2/1/0/0) | 89 | 92 | LOW | - | result correct |
| Calculate 15% of 240. (beginner, simple) | math | pass | 14.3 s | 83 | 5 (3/0/2/0/0) | 79 | 66 | MEDIUM | - | result correct |
| What is the probability of rolling a 4 on a fair six-sided die? (beginner, simple) | math | pass | 30.0 s | 178 | 10 (6/3/1/0/0) | 80 | 85 | LOW | - | - |
| Explain probability. (beginner, simple) | math | pass | 39.2 s | 194 | 11 (7/3/1/0/0) | 76 | 82 | MEDIUM | - | - |
| Compare TCP and UDP. (beginner, visual) | comparison | pass | 35.1 s | 282 | 20 (14/3/3/0/0) | 86 | 81 | LOW | - | - |
| What is the difference between AI and ML? (intermediate, simple) | comparison | pass | 75.1 s | 513 | 20 (5/0/13/0/2) | 61 | 33 | INSUFFICIENT_EVIDENCE | - | - |
| Stack vs Queue (beginner, simple) | comparison | pass | 34.0 s | 144 | 10 (6/0/4/0/0) | 78 | 76 | MEDIUM | - | - |
| Why does overfitting happen? (intermediate, practical) | explanation | pass | 58.3 s | 512 | 20 (4/2/12/1/1) | 60 | 35 | HIGH | kept, rewritten | - |
| How does a compiler work? (advanced, simple) | explanation | pass | 52.0 s | 452 | 14 (5/0/7/0/2) | 67 | 37 | INSUFFICIENT_EVIDENCE | - | code ran |
| Why do we use normalization? (intermediate, simple) | explanation | pass | 53.6 s | 469 | 13 (3/1/8/0/1) | 60 | 40 | INSUFFICIENT_EVIDENCE | - | - |
| Explain photosynthesis in simple terms. (beginner, story-based) | broad | pass | 41.1 s | 355 | 13 (4/2/6/0/1) | 68 | 54 | MEDIUM | - | - |
| Why does inflation occur? (intermediate, simple) | broad | pass | 39.9 s | 410 | 20 (14/2/4/0/0) | 83 | 73 | LOW | - | - |
| How does a neural network learn? (intermediate, visual) | broad | pass | 53.4 s | 487 | 21 (5/4/12/0/0) | 65 | 46 | MEDIUM | - | code not_run |
| What are the advantages and disadvantages of cloud computing? (intermediate, simple) | broad | pass | 69.5 s | 635 | 20 (3/4/12/0/1) | 58 | 34 | INSUFFICIENT_EVIDENCE | - | - |
| What is recursion? (beginner, simple) | personalization | pass | 33.1 s | 258 | 9 (3/1/5/0/0) | 64 | 47 | MEDIUM | - | - |
| What is recursion? (intermediate, simple) | personalization | pass | 64.3 s | 527 | 19 (5/2/10/0/2) | 64 | 41 | MEDIUM | - | code ran, code ran |
| What is recursion? (advanced, simple) | personalization | pass | 33.0 s | 236 | 12 (4/0/6/0/2) | 65 | 39 | INSUFFICIENT_EVIDENCE | - | - |

Personalization: advanced longer than beginner and intermediate: FAIL ({'beginner': 258, 'intermediate': 527, 'advanced': 236}).

| Category | Passed | Mean time | Mean reliability | Mean confidence |
|---|---|---|---|---|
| broad | 4/4 | 51 s | 68 | 52 |
| coding | 3/3 | 36 s | 74 | 62 |
| comparison | 3/3 | 48 s | 75 | 63 |
| explanation | 3/3 | 55 s | 62 | 37 |
| factual | 4/4 | 43 s | 76 | 66 |
| math | 4/4 | 30 s | 81 | 81 |
| misleading | 3/3 | 25 s | 81 | 74 |
| personalization | 3/3 | 43 s | 64 | 42 |
