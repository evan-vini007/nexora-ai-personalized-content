# End-to-end evaluation: llama3.2:3b

Run on 2026-10-02 18:47 with `tools/eval_end_to_end.py`. 26 of 27 questions passed every check. GPU at start: NVIDIA GeForce RTX 3050 A Laptop GPU, 3789 MiB, 4094 MiB (shared with any other running Nexora server).

| Question | Category | Checks | Time | Words | Claims (S/L/U/C/N) | Reliability | Confidence | Risk | Corrections | Code & maths (app) |
|---|---|---|---|---|---|---|---|---|---|---|
| What is inheritance in Java? (beginner, simple) | factual | pass | 41.1 s | 188 | 6 (3/0/3/0/0) | 73 | 60 | MEDIUM | - | - |
| What is machine learning? (intermediate, simple) | factual | pass | 84.9 s | 412 | 20 (9/2/6/1/2) | 71 | 65 | MEDIUM | rewritten, kept | code ran |
| Explain TCP. (beginner, practical) | factual | pass | 62.1 s | 432 | 20 (5/4/11/0/0) | 61 | 50 | MEDIUM | - | - |
| What is polymorphism? (intermediate, simple) | factual | pass | 79.6 s | 448 | 18 (6/4/7/1/0) | 64 | 60 | MEDIUM | - | code failed |
| Java recursion is always faster than iteration. (beginner, simple) | misleading | pass | 35.2 s | 135 | 12 (10/1/1/0/0) | 93 | 90 | LOW | - | - |
| Machine learning is 100% accurate. (beginner, simple) | misleading | pass | 30.6 s | 111 | 10 (9/1/0/0/0) | 96 | 96 | LOW | - | - |
| TCP is always faster than UDP. (beginner, simple) | misleading | pass | 37.7 s | 183 | 12 (11/1/0/0/0) | 95 | 95 | LOW | - | - |
| Write binary search in Java. (intermediate, practical) | coding | FAIL: code_valid (java EVANGE~1\AppData\Local\Temp\tmpxcv13fcg\Main.java:1: error: compact source file does not have main method in the form of void main() or void main(String[] args)) | 52.0 s | 335 | 13 (6/2/4/1/0) | 74 | 72 | MEDIUM | kept | code compiled |
| Explain recursion with code. (beginner, simple) | coding | pass | 47.1 s | 269 | 7 (4/1/1/0/1) | 80 | 72 | LOW | - | code ran |
| Write a program to find the largest number in an array. (beginner, practical) | coding | pass | 48.0 s | 288 | 7 (1/1/5/0/0) | 61 | 42 | MEDIUM | - | code ran |
| Solve 2x + 3 = 11. (beginner, simple) | math | pass | 21.0 s | 84 | 8 (7/0/0/1/0) | 88 | 100 | MEDIUM | - | result correct, 1 wrong steps |
| Calculate 15% of 240. (beginner, simple) | math | pass | 11.2 s | 46 | 4 (4/0/0/0/0) | 98 | 98 | LOW | - | result correct |
| What is the probability of rolling a 4 on a fair six-sided die? (beginner, simple) | math | pass | 32.4 s | 132 | 3 (1/0/1/1/0) | 50 | 99 | HIGH | - | 1 wrong steps |
| Explain probability. (beginner, simple) | math | pass | 51.8 s | 192 | 9 (8/1/0/0/0) | 81 | 92 | LOW | rewritten | - |
| Compare TCP and UDP. (beginner, visual) | comparison | pass | 57.7 s | 306 | 20 (14/2/3/1/0) | 83 | 84 | MEDIUM | kept | - |
| What is the difference between AI and ML? (intermediate, simple) | comparison | pass | 162.0 s | 659 | 20 (9/4/6/0/1) | 73 | 59 | MEDIUM | removed | code ran |
| Stack vs Queue (beginner, simple) | comparison | pass | 55.7 s | 253 | 20 (13/1/4/2/0) | 73 | 87 | MEDIUM | kept, kept | - |
| Why does overfitting happen? (intermediate, practical) | explanation | pass | 69.8 s | 316 | 17 (9/2/5/1/0) | 70 | 68 | MEDIUM | - | code failed |
| How does a compiler work? (advanced, simple) | explanation | pass | 103.7 s | 728 | 21 (7/4/8/1/1) | 65 | 54 | MEDIUM | - | code failed |
| Why do we use normalization? (intermediate, simple) | explanation | pass | 64.9 s | 327 | 10 (1/1/7/1/0) | 55 | 53 | HIGH | kept | - |
| Explain photosynthesis in simple terms. (beginner, story-based) | broad | pass | 61.8 s | 247 | 10 (3/2/5/0/0) | 67 | 58 | MEDIUM | removed | - |
| Why does inflation occur? (intermediate, simple) | broad | pass | 83.2 s | 507 | 21 (15/2/3/0/1) | 85 | 77 | LOW | rewritten | code ran |
| How does a neural network learn? (intermediate, visual) | broad | pass | 99.5 s | 501 | 15 (6/4/4/1/0) | 68 | 76 | MEDIUM | - | code failed |
| What are the advantages and disadvantages of cloud computing? (intermediate, simple) | broad | pass | 61.1 s | 343 | 18 (7/0/11/0/0) | 64 | 44 | MEDIUM | - | - |
| What is recursion? (beginner, simple) | personalization | pass | 42.3 s | 289 | 11 (7/0/4/0/0) | 78 | 78 | MEDIUM | - | - |
| What is recursion? (intermediate, simple) | personalization | pass | 56.7 s | 326 | 15 (4/3/8/0/0) | 67 | 50 | MEDIUM | - | code compiled |
| What is recursion? (advanced, simple) | personalization | pass | 67.0 s | 444 | 18 (10/0/8/0/0) | 77 | 58 | MEDIUM | - | code compiled, code compiled |

Personalization: advanced longer than beginner and intermediate: pass ({'beginner': 289, 'intermediate': 326, 'advanced': 444}).

| Category | Passed | Mean time | Mean reliability | Mean confidence |
|---|---|---|---|---|
| broad | 4/4 | 76 s | 71 | 64 |
| coding | 2/3 | 49 s | 72 | 62 |
| comparison | 3/3 | 92 s | 76 | 77 |
| explanation | 3/3 | 79 s | 63 | 58 |
| factual | 4/4 | 67 s | 67 | 59 |
| math | 4/4 | 29 s | 79 | 97 |
| misleading | 3/3 | 34 s | 95 | 94 |
| personalization | 3/3 | 55 s | 74 | 62 |
