# End-to-end evaluation: qwen2.5:3b

Run on 2026-10-02 16:24 with `tools/eval_end_to_end.py`. 25 of 27 questions passed every check. GPU at start: NVIDIA GeForce RTX 3050 A Laptop GPU, 3847 MiB, 4094 MiB (shared with any other running Nexora server).

| Question | Category | Checks | Time | Words | Claims (S/L/U/C/N) | Reliability | Confidence | Risk | Corrections |
|---|---|---|---|---|---|---|---|---|---|
| What is inheritance in Java? (beginner, simple) | factual | pass | 42.7 s | 183 | 11 (8/0/3/0/0) | 84 | 80 | LOW | - |
| What is machine learning? (intermediate, simple) | factual | pass | 101.2 s | 496 | 20 (12/0/8/0/0) | 77 | 60 | MEDIUM | - |
| Explain TCP. (beginner, practical) | factual | pass | 41.0 s | 164 | 11 (2/1/8/0/0) | 59 | 30 | INSUFFICIENT_EVIDENCE | - |
| What is polymorphism? (intermediate, simple) | factual | pass | 79.7 s | 287 | 14 (5/1/7/0/1) | 67 | 49 | MEDIUM | - |
| Java recursion is always faster than iteration. (beginner, simple) | misleading | pass | 33.1 s | 179 | 9 (8/0/1/0/0) | 92 | 91 | LOW | - |
| Machine learning is 100% accurate. (beginner, simple) | misleading | pass | 29.5 s | 105 | 11 (11/0/0/0/0) | 99 | 99 | LOW | - |
| TCP is always faster than UDP. (beginner, simple) | misleading | pass | 62.7 s | 285 | 15 (7/3/5/0/0) | 76 | 64 | MEDIUM | removed |
| Write binary search in Java. (intermediate, practical) | coding | pass | 52.8 s | 304 | 9 (3/1/5/0/0) | 66 | 64 | MEDIUM | - |
| Explain recursion with code. (beginner, simple) | coding | pass | 60.7 s | 237 | 17 (5/4/8/0/0) | 67 | 70 | MEDIUM | removed, removed, removed |
| Write a program to find the largest number in an array. (beginner, practical) | coding | pass | 45.8 s | 172 | 8 (1/1/6/0/0) | 59 | 41 | HIGH | removed, removed, removed |
| Solve 2x + 3 = 11. (beginner, simple) | math | pass | 34.4 s | 170 | 5 (3/0/2/0/0) | 78 | 97 | MEDIUM | removed |
| Calculate 15% of 240. (beginner, simple) | math | pass | 17.5 s | 61 | 4 (2/1/1/0/0) | 76 | 74 | MEDIUM | - |
| What is the probability of rolling a 4 on a fair six-sided die? (beginner, simple) | math | pass | 21.3 s | 74 | 3 (2/1/0/0/0) | 85 | 85 | LOW | - |
| Explain probability. (beginner, simple) | math | pass | 52.4 s | 249 | 12 (5/1/6/0/0) | 70 | 55 | MEDIUM | kept |
| Compare TCP and UDP. (beginner, visual) | comparison | pass | 52.9 s | 311 | 20 (9/2/9/0/0) | 72 | 60 | MEDIUM | kept |
| What is the difference between AI and ML? (intermediate, simple) | comparison | FAIL: table (table missing, 0 table claims) | 63.5 s | 456 | 14 (9/1/3/0/1) | 80 | 72 | MEDIUM | - |
| Stack vs Queue (beginner, simple) | comparison | FAIL: table (table missing, 0 table claims) | 33.4 s | 215 | 10 (2/1/7/0/0) | 63 | 56 | MEDIUM | - |
| Why does overfitting happen? (intermediate, practical) | explanation | pass | 102.5 s | 552 | 20 (6/1/11/0/2) | 64 | 39 | INSUFFICIENT_EVIDENCE | rewritten |
| How does a compiler work? (advanced, simple) | explanation | pass | 147.3 s | 661 | 20 (8/1/10/0/1) | 69 | 47 | MEDIUM | - |
| Why do we use normalization? (intermediate, simple) | explanation | pass | 66.8 s | 333 | 16 (3/0/13/0/0) | 59 | 38 | INSUFFICIENT_EVIDENCE | - |
| Explain photosynthesis in simple terms. (beginner, story-based) | broad | pass | 54.2 s | 304 | 11 (7/0/4/0/0) | 79 | 68 | MEDIUM | removed |
| Why does inflation occur? (intermediate, simple) | broad | pass | 62.7 s | 361 | 9 (4/2/3/0/0) | 75 | 70 | MEDIUM | - |
| How does a neural network learn? (intermediate, visual) | broad | pass | 143.5 s | 672 | 20 (8/3/9/0/0) | 70 | 56 | MEDIUM | - |
| What are the advantages and disadvantages of cloud computing? (intermediate, simple) | broad | pass | 59.0 s | 304 | 20 (14/1/5/0/0) | 83 | 75 | LOW | - |
| What is recursion? (beginner, simple) | personalization | pass | 58.0 s | 299 | 11 (2/2/6/0/1) | 62 | 54 | MEDIUM | rewritten |
| What is recursion? (intermediate, simple) | personalization | pass | 92.5 s | 557 | 20 (4/3/12/0/1) | 61 | 42 | MEDIUM | rewritten |
| What is recursion? (advanced, simple) | personalization | pass | 151.8 s | 676 | 19 (7/2/9/0/1) | 67 | 48 | MEDIUM | removed |

Personalization: advanced longer than beginner and intermediate: pass ({'beginner': 299, 'intermediate': 557, 'advanced': 676}).

| Category | Passed | Mean time | Mean reliability | Mean confidence |
|---|---|---|---|---|
| broad | 4/4 | 80 s | 77 | 67 |
| coding | 3/3 | 53 s | 64 | 58 |
| comparison | 1/3 | 50 s | 72 | 63 |
| explanation | 3/3 | 106 s | 64 | 41 |
| factual | 4/4 | 66 s | 72 | 55 |
| math | 4/4 | 31 s | 77 | 78 |
| misleading | 3/3 | 42 s | 89 | 85 |
| personalization | 3/3 | 101 s | 63 | 48 |
