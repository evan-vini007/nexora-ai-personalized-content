# API latency benchmark (2026-12-20T20:52:24+00:00)

Server http://127.0.0.1:8010; requests one at a time over HTTP from the same machine; server already running.

## POST /api/v1/recommend

300 requests (10 warm-up requests excluded) over 191 students, 203 with a current_topic.

| p50 | p95 | p99 | max | mean | p95 < 1 s |
|---|---|---|---|---|---|
| 40.8 ms | 65.1 ms | 73.9 ms | 160.8 ms | 44.7 ms | yes |

Statuses: {'200': 300}. Contract problems: none.

## POST /api/v1/verify

53 responses from `tests\data\ps2_responses_v2.json`. First call: 1956.7 ms (status 200; warm: the verifier was already loaded: this was a warm call). Verifier: {'device': 'cpu', 'loaded': True, 'model': 'nli-deberta-v3-base-mnli-fever-anli', 'status': 'ok', 'warm': True}.

The remaining calls:

| p50 | p95 | p99 | max | mean | max < 10 s |
|---|---|---|---|---|---|
| 1282.1 ms | 3097.8 ms | 3586.8 ms | 3586.8 ms | 1452.6 ms | yes |

Statuses: {'200': 52}.
