# PS4 recommender evaluation (synthetic data)

300 students with completions after 2026-09-01T00:00:00+00:00; rankings use only the data before it; relevant = resources completed after it. Catalog: 119 resources.

**Synthetic data.** The simulated learners' useful next resources depend on the same kinds of signals the ranker uses (mastery gap, prerequisites, difficulty, format); the result shows how well the ranker recovers them from noisy observed scores compared with the baselines. It is not evidence of real learning gains, and not an official benchmark result.

| Method | Precision@5 | Recall@5 | NDCG@10 | HitRate@5 |
|---|---|---|---|---|
| nexora | 0.338 | 0.38 | 0.493 | 0.853 |
| random | 0.045 | 0.052 | 0.073 | 0.207 |
| popularity | 0.062 | 0.068 | 0.096 | 0.253 |
| mastery_gap | 0.159 | 0.179 | 0.225 | 0.453 |

Latency per recommendation request: p50 11.0 ms, p95 52.2 ms (target < 1000 ms). Process memory after the run: 23.1 MB.
