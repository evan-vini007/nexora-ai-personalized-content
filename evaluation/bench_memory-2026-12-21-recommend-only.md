# Memory benchmark (2026-12-20T20:40:09+00:00)

System RAM: 16013 MB total, 5397 MB available at the start. PS4 limit: 4096 MB RAM. RSS = resident set (working set on Windows), the process and all its children. GPU memory is reported separately and is not RAM.

## Recommend-only process (PS4 stack in-process)

| Peak RSS | Mean RSS | Peak private bytes | Samples | Within 4 GB |
|---|---|---|---|---|
| 42.8 MB | 40.6 MB | 409.1 MB | 38 | yes |

Data: SYNTHETIC (300 learners, temporary). The child reported RSS 20.4 MB before the imports, 37.1 MB after, 37.7 MB after 300 recommendations over 304 students (latency {'p50': 11.8, 'p95': 19.2, 'max': 23.6}). Content embedding: {'method': 'tfidf-lsa+metadata', 'dims': 75, 'text_dims': 64, 'items': 119, 'vocabulary': 812, 'explained_variance': 0.9389, 'built_in_ms': 35.6, 'bytes': 319648, 'array_bytes': 250068, 'vocabulary_bytes': 69580, 'weights': {'text': 1.0, 'difficulty': 0.35, 'format': 0.3, 'duration': 0.15}, 'catalog_key': 'ff38735b0541'}.

GPU memory of these processes: None MB (None = not reported by the driver).

GPU (whole device, nvidia-smi): NVIDIA GeForce RTX 3050 A Laptop GPU 1949.0 of 4094.0 MB used.
