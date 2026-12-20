# Memory benchmark (2026-12-20T20:52:24+00:00)

System RAM: 16013 MB total, 3242 MB available at the start. PS4 limit: 4096 MB RAM. RSS = resident set (working set on Windows), the process and all its children. GPU memory is reported separately and is not RAM.

## Running server

| Peak RSS | Mean RSS | Peak private bytes | Samples | Within 4 GB |
|---|---|---|---|---|
| 2232.0 MB | 2210.0 MB | 3624.1 MB | 177 | yes |

Process 33488 (python.exe); while running `D:\AI-Personalized-Content\.venv\Scripts\python.exe tools\bench_api.py --base-url http://127.0.0.1:8010 -n 300`.

GPU memory of these processes: None MB (None = not reported by the driver).

GPU (whole device, nvidia-smi): NVIDIA GeForce RTX 3050 A Laptop GPU 1949.0 of 4094.0 MB used.
