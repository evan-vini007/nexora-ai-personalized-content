# PS4 recommender evaluation: integrated f488006 (SYNTHETIC)

**Synthetic data.** The simulated learners' useful next resources depend on the same kinds of signals the ranker uses (mastery gap, prerequisites, difficulty, format); the result shows how well the ranker recovers them from noisy observed scores compared with the baselines. It is not evidence of real learning gains, and not an official benchmark result.

300 students with held-out completions; split: cutoff at 2026-09-01T00:00:00+00:00. Rankings use only the data before each student's cutoff; relevant = resources completed in the held-out window and not before. Catalog: 119 resources. 95% intervals: bootstrap over students (1000 rounds, seed 42). Run 2026-12-20T16:15:28+00:00.

| Method | Precision@5 | Recall@5 | NDCG@10 | HitRate@5 |
|---|---|---|---|---|
| nexora | 0.3687 [0.3427, 0.3967] | 0.4142 [0.3847, 0.445] | 0.5128 [0.4837, 0.5421] | 0.87 [0.8333, 0.9067] |
| random | 0.0453 [0.0347, 0.0573] | 0.0522 [0.0398, 0.0658] | 0.0725 [0.059, 0.0879] | 0.2067 [0.1633, 0.2567] |
| popularity | 0.062 [0.0487, 0.0753] | 0.0684 [0.0541, 0.084] | 0.0957 [0.0798, 0.112] | 0.2533 [0.2033, 0.3033] |
| mastery_gap | 0.1587 [0.136, 0.182] | 0.1787 [0.1511, 0.2054] | 0.2247 [0.1917, 0.256] | 0.4533 [0.3933, 0.51] |

## Simulated engagement lift (offline replay, top-5)

Opportunities: the first logged interaction of a student with an item in the held-out window; matched when the item is in the policy's top 5 ranked from the state before it; reward 1 when the student logged a completion of it. Captured completion rate = matched rewards / opportunities. Biased offline proxy (the logs were not collected under a random policy).

| Method | Opportunities | Matched | Rewards | Captured completion rate [95% CI] | Replay completion rate |
|---|---|---|---|---|---|
| nexora | 1353 | 609 | 609 | 0.4501 [0.4191, 0.4779] | 1.0 |
| random | 1353 | 56 | 56 | 0.0414 [0.0307, 0.0528] | 1.0 |
| popularity | 1353 | 171 | 171 | 0.1264 [0.1067, 0.1457] | 1.0 |
| mastery_gap | 1353 | 246 | 246 | 0.1818 [0.1554, 0.2087] | 1.0 |

Lift of nexora over random: 10.875 (95% CI [8.5362, 14.7073]; difference 0.4087).
Lift of nexora over popularity: 3.561 (95% CI [3.0192, 4.2703]; difference 0.3237).

Latency per recommendation (in-process, no HTTP): live p50 14.5 ms, p95 22.7 ms (target < 1000 ms at the API); evaluation calls p95 17.3 ms. Process memory (RSS) after the run: 44.3 MB.
