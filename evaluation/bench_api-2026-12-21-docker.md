# API latency benchmark (2026-12-20T21:01:49+00:00)

Server http://127.0.0.1:8000; requests one at a time over HTTP from the same machine; server already running.

## POST /api/v1/recommend

200 requests (10 warm-up requests excluded) over 5 students, 133 with a current_topic.

| p50 | p95 | p99 | max | mean | p95 < 1 s |
|---|---|---|---|---|---|
| 185.1 ms | 281.5 ms | 374.9 ms | 448.4 ms | 194.2 ms | yes |

Statuses: {'200': 200}. Contract problems: none.

## POST /api/v1/verify

53 responses from `tests\data\ps2_responses_v2.json`. First call: 4861.1 ms (status 200; warm: the verifier was already loaded: this was a warm call). Verifier: {'device': 'cpu', 'loaded': True, 'model': 'nli-deberta-v3-base-mnli-fever-anli', 'status': 'ok', 'warm': True}.

The remaining calls:

| p50 | p95 | p99 | max | mean | max < 10 s |
|---|---|---|---|---|---|
| 2611.3 ms | 6779.7 ms | 7307.7 ms | 7307.7 ms | 2942.2 ms | yes |

Statuses: {'200': 52}.
