# API latency benchmark (2026-12-20T20:39:09+00:00)

Server http://127.0.0.1:8010; requests one at a time over HTTP from the same machine; server already running.

## POST /api/v1/recommend

500 requests (10 warm-up requests excluded) over 253 students, 338 with a current_topic.

| p50 | p95 | p99 | max | mean | p95 < 1 s |
|---|---|---|---|---|---|
| 48.1 ms | 70.9 ms | 137.3 ms | 1151.6 ms | 51.5 ms | yes |

Statuses: {'200': 500}. Contract problems: none.

## POST /api/v1/verify

53 responses from `tests\data\ps2_responses_v2.json`. First call: 608.3 ms (status 200; warm: the verifier was already loaded: this was a warm call). Verifier: {'device': 'cuda', 'loaded': True, 'model': 'nli-deberta-v3-base-mnli-fever-anli', 'status': 'ok'}.

The remaining calls:

| p50 | p95 | p99 | max | mean | max < 10 s |
|---|---|---|---|---|---|
| 290.5 ms | 742.7 ms | 758.8 ms | 758.8 ms | 325.4 ms | yes |

Statuses: {'200': 52}.
