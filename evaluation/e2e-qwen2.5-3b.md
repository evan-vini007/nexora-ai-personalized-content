# End-to-end evaluation: qwen2.5:3b

Run on 2026-10-02 14:10 with `tools/eval_end_to_end.py`. 2 of 4 questions passed every check.

| Question | Category | Checks | Time | Words | Claims (S/L/U/C/N) | Reliability | Confidence | Risk | Corrections |
|---|---|---|---|---|---|---|---|---|---|
| Solve 2x + 3 = 11. (beginner, simple) | math | FAIL: number:4 (looked for 4) | 102.1 s | 254 | 12 (6/0/6/0/0) | 73 | 81 | MEDIUM | rewritten |
| Calculate 15% of 240. (beginner, simple) | math | pass | 12.6 s | 55 | 3 (2/0/1/0/0) | 81 | 75 | LOW | - |
| What is the probability of rolling a 4 on a fair six-sided die? (beginner, simple) | math | pass | 20.8 s | 106 | 6 (4/0/2/0/0) | 79 | 80 | MEDIUM | - |
| Explain probability. (beginner, simple) | math | FAIL: scored (reliability None) | 1917.0 s | 50 | 0 (0/0/0/0/0) | None | None | UNVERIFIED | - |

| Category | Passed | Mean time | Mean reliability | Mean confidence |
|---|---|---|---|---|
| math | 2/4 | 513 s | 78 | 79 |
