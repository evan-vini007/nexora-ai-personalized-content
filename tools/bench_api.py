"""
Latency benchmark of the official endpoints over real HTTP, against a
server that is ALREADY running (this tool starts one only with --start).

    python tools/bench_api.py --base-url http://127.0.0.1:8000
    python tools/bench_api.py --base-url http://127.0.0.1:8000 --skip-verify -n 500
    python tools/bench_api.py --start            # starts backend/fastapi_app.py itself, then stops it

POST /api/v1/recommend
    N requests (default 300) over many student ids (GET /api/v1/students,
    or --students) and current_topic values (catalog topic names and ids,
    and no topic), in a seeded order. Warm-up requests (default 10) are
    sent first and excluded. Reports p50 / p95 / p99 / max / mean of the
    successful requests, every non-2xx status, and contract checks (every
    recommendation has content_id, title, score and a non-empty reason).
    Target (PS4): p95 < 1 s.

POST /api/v1/verify
    the response texts of tests/data/ps2_responses_v2.json (with their
    source_context) by default. The first call is reported separately: it
    is a cold call when /api/v1/health said the verifier was not loaded yet
    (recorded with the result). Target (PS2): < 10 s per response.

Writes evaluation/bench_api-<date>.json and .md (--out-dir to change).
Requests go one at a time (latency per call, not throughput). Note that
the server logs each /recommend call in its recommendation log.
"""

import argparse
import json
import math
import os
import random
import statistics
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CATALOG = os.path.join(ROOT, "data", "catalog", "catalog.json")
VERIFY_DATA = os.path.join(ROOT, "tests", "data", "ps2_responses_v2.json")


def summary(values_ms):
    """p50 / p95 / p99 (nearest rank) / max / mean, in milliseconds."""

    if not values_ms:
        return {"n": 0, "p50": None, "p95": None, "p99": None, "max": None, "mean": None}
    values = sorted(values_ms)

    def rank(share):
        # nearest rank: the smallest value with at least share of the values at or below it
        return round(values[max(0, math.ceil(round(share * len(values), 9)) - 1)], 1)

    return {"n": len(values), "p50": rank(0.50), "p95": rank(0.95), "p99": rank(0.99),
            "max": round(values[-1], 1), "mean": round(statistics.mean(values), 1)}


def call(base, method, path, payload=None, headers=None, timeout=60):
    """(status, milliseconds, parsed JSON or None). Network errors give status 0."""

    data = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(base.rstrip("/") + path, data=data, method=method,
                                     headers={"Content-Type": "application/json", **(headers or {})})
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read()
            status = response.status
    except urllib.error.HTTPError as error:
        body, status = error.read(), error.code
    except (urllib.error.URLError, OSError) as error:
        return 0, (time.perf_counter() - started) * 1000, {"error": str(error)}
    ms = (time.perf_counter() - started) * 1000
    try:
        return status, ms, json.loads(body or b"null")
    except ValueError:
        return status, ms, None


def shown_path(path):
    full = os.path.abspath(path)
    try:
        inside = os.path.commonpath([full, ROOT]) == ROOT
    except ValueError:
        inside = False
    return os.path.relpath(full, ROOT) if inside else full


def catalog_topics():
    try:
        topics = json.load(open(CATALOG, encoding="utf-8"))["topics"]
    except (OSError, ValueError, KeyError):
        return []
    return [t["name"] for t in topics if t.get("name")] + [t["topic_id"] for t in topics]


def discover_students(base, headers):
    status, _, data = call(base, "GET", "/api/v1/students", headers=headers)
    if status == 200 and isinstance(data, dict):
        return [s["student_id"] for s in data.get("students", []) if s.get("student_id")]
    return []


def recommend_payloads(students, topics, n, seed=42, top_k=5):
    """n realistic requests: many learners, a current topic about two times in three."""

    rng = random.Random(seed)
    payloads = []
    for _ in range(n):
        payload = {"student_id": rng.choice(students), "top_k": top_k}
        if topics and rng.random() < 0.67:
            payload["context"] = {"current_topic": rng.choice(topics)}
        payloads.append(payload)
    return payloads


def contract_problems(data):
    if not isinstance(data, dict):
        return ["body is not an object"]
    problems = [f"missing {k}" for k in ("student_id", "generated_at", "recommendations") if k not in data]
    for item in data.get("recommendations") or []:
        missing = [k for k in ("content_id", "title", "score") if k not in item]
        if missing:
            problems.append(f"recommendation without {missing}")
        if not str(item.get("reason") or "").strip():
            problems.append("recommendation without a reason")
    return problems


def bench_recommend(base, payloads, warmup, headers, timeout):
    for payload in payloads[:warmup]:
        call(base, "POST", "/api/v1/recommend", payload, headers, timeout)
    latencies, statuses, problems, errors = [], {}, {}, []
    for payload in payloads[warmup:]:
        status, ms, data = call(base, "POST", "/api/v1/recommend", payload, headers, timeout)
        statuses[status] = statuses.get(status, 0) + 1
        if 200 <= status < 300:
            latencies.append(ms)
            for problem in contract_problems(data):
                problems[problem] = problems.get(problem, 0) + 1
        elif len(errors) < 10:
            errors.append({"status": status, "request": payload, "body": data})
    stats = summary(latencies)
    return {"requests": len(payloads) - warmup, "warmup_excluded": warmup,
            "students": len({p["student_id"] for p in payloads}),
            "with_current_topic": sum(1 for p in payloads[warmup:] if "context" in p),
            "statuses": {str(k): v for k, v in sorted(statuses.items())}, "latency_ms": stats,
            "p95_under_1s": stats["p95"] is not None and stats["p95"] < 1000,
            "contract_problems": problems, "errors": errors}


def verify_payloads(path, limit=None):
    items = json.load(open(path, encoding="utf-8"))["items"]
    payloads = []
    for item in items:
        text = item.get("response_text")
        if isinstance(text, str) and text.strip():
            context = [c for c in item.get("source_context") or [] if isinstance(c, str)]
            payloads.append({"response_text": text, "source_context": context})
    return payloads[:limit] if limit else payloads


def bench_verify(base, payloads, headers, timeout):
    status, _, health = call(base, "GET", "/api/v1/health", headers=headers)
    verifier = ((health or {}).get("components") or {}).get("verifier") if status == 200 else None
    # warm = loaded AND warmed up (every input length run once); a call
    # before that waits behind the warm-up and is reported as cold
    loaded_before = bool(verifier and verifier.get("loaded") and verifier.get("warm", True))

    first_status, first_ms, _ = call(base, "POST", "/api/v1/verify", payloads[0], headers, timeout)
    latencies, statuses, errors = [], {}, []
    for payload in payloads[1:]:
        status, ms, data = call(base, "POST", "/api/v1/verify", payload, headers, timeout)
        statuses[status] = statuses.get(status, 0) + 1
        if 200 <= status < 300:
            latencies.append(ms)
        elif len(errors) < 10:
            errors.append({"status": status, "body": data})
    stats = summary(latencies)
    return {"responses": len(payloads),
            "first_call": {"status": first_status, "ms": round(first_ms, 1),
                           "cold": not loaded_before,
                           "note": "the verifier was not loaded and warmed up before this call" if not loaded_before
                           else "the verifier was already loaded: this was a warm call"},
            "verifier": verifier, "statuses": {str(k): v for k, v in sorted(statuses.items())},
            "latency_ms": stats, "max_under_10s": stats["max"] is not None and stats["max"] < 10000,
            "errors": errors}


def start_server(base, timeout=180):
    port = base.rstrip("/").rsplit(":", 1)[-1]
    process = subprocess.Popen([sys.executable, os.path.join(ROOT, "backend", "fastapi_app.py")],
                               env={**os.environ, "NEXORA_FASTAPI_PORT": port}, cwd=ROOT)
    deadline = time.time() + timeout
    while time.time() < deadline:
        if call(base, "GET", "/api/v1/health", timeout=5)[0] == 200:
            return process
        if process.poll() is not None:
            raise SystemExit("The server exited while starting.")
        time.sleep(1)
    process.terminate()
    raise SystemExit("The server did not answer /api/v1/health in time.")


def markdown(report):
    lines = [f"# API latency benchmark ({report['date']})", "",
             f"Server {report['base_url']}; requests one at a time over HTTP from the same machine; "
             f"{'server started by this tool' if report['started_here'] else 'server already running'}.", ""]
    rec = report.get("recommend")
    if rec:
        lat = rec["latency_ms"]
        lines += ["## POST /api/v1/recommend", "",
                  f"{rec['requests']} requests ({rec['warmup_excluded']} warm-up requests excluded) over "
                  f"{rec['students']} students, {rec['with_current_topic']} with a current_topic.", "",
                  "| p50 | p95 | p99 | max | mean | p95 < 1 s |", "|---|---|---|---|---|---|",
                  f"| {lat['p50']} ms | {lat['p95']} ms | {lat['p99']} ms | {lat['max']} ms | {lat['mean']} ms | "
                  f"{'yes' if rec['p95_under_1s'] else 'NO'} |", "",
                  f"Statuses: {rec['statuses']}. Contract problems: {rec['contract_problems'] or 'none'}.", ""]
    ver = report.get("verify")
    if ver:
        lat, first = ver["latency_ms"], ver["first_call"]
        lines += ["## POST /api/v1/verify", "",
                  f"{ver['responses']} responses from `{report['verify_data']}`. First call: {first['ms']} ms "
                  f"(status {first['status']}; {'cold' if first['cold'] else 'warm'}: {first['note']}). "
                  f"Verifier: {ver['verifier']}.", "",
                  "The remaining calls:", "",
                  "| p50 | p95 | p99 | max | mean | max < 10 s |", "|---|---|---|---|---|---|",
                  f"| {lat['p50']} ms | {lat['p95']} ms | {lat['p99']} ms | {lat['max']} ms | {lat['mean']} ms | "
                  f"{'yes' if ver['max_under_10s'] else 'NO'} |", "", f"Statuses: {ver['statuses']}.", ""]
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("-n", "--requests", type=int, default=300, help="measured /recommend requests")
    parser.add_argument("--warmup", type=int, default=10)
    parser.add_argument("--students", help="comma-separated student ids (default: GET /api/v1/students)")
    parser.add_argument("--topics", help="comma-separated current_topic values (default: the catalog)")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--verify-data", default=VERIFY_DATA)
    parser.add_argument("--verify-limit", type=int, help="first N responses only")
    parser.add_argument("--skip-recommend", action="store_true")
    parser.add_argument("--skip-verify", action="store_true")
    parser.add_argument("--header", action="append", default=[], metavar="NAME:VALUE")
    parser.add_argument("--timeout", type=float, default=120)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--start", action="store_true", help="start backend/fastapi_app.py first (and stop it)")
    parser.add_argument("--out-dir", default=os.path.join(ROOT, "evaluation"))
    args = parser.parse_args(argv)

    headers = dict(h.split(":", 1) for h in args.header)
    headers = {k.strip(): v.strip() for k, v in headers.items()}
    server = start_server(args.base_url) if args.start else None
    try:
        if call(args.base_url, "GET", "/api/v1/health", headers=headers, timeout=10)[0] != 200:
            raise SystemExit(f"No NEXORA server answers at {args.base_url} (start it, or pass --start).")
        report = {"date": datetime.now(timezone.utc).isoformat(timespec="seconds"), "base_url": args.base_url,
                  "started_here": bool(server), "verify_data": shown_path(args.verify_data)}
        if not args.skip_recommend:
            students = args.students.split(",") if args.students else discover_students(args.base_url, headers)
            if not students:
                raise SystemExit("No student ids: pass --students (GET /api/v1/students returned none).")
            topics = args.topics.split(",") if args.topics else catalog_topics()
            payloads = recommend_payloads(students, topics, args.requests + args.warmup, args.seed, args.top_k)
            report["recommend"] = bench_recommend(args.base_url, payloads, args.warmup, headers, args.timeout)
            print(json.dumps(report["recommend"]["latency_ms"]), flush=True)
        if not args.skip_verify:
            payloads = verify_payloads(args.verify_data, args.verify_limit)
            report["verify"] = bench_verify(args.base_url, payloads, headers, args.timeout)
            print(json.dumps({"first_call": report["verify"]["first_call"],
                              "latency_ms": report["verify"]["latency_ms"]}), flush=True)
    finally:
        if server:
            server.terminate()
            server.wait(30)

    os.makedirs(args.out_dir, exist_ok=True)
    stem = os.path.join(args.out_dir, f"bench_api-{datetime.now().strftime('%Y-%m-%d')}")
    json.dump(report, open(stem + ".json", "w", encoding="utf-8"), indent=1)
    open(stem + ".md", "w", encoding="utf-8").write(markdown(report))
    print(f"Wrote {stem}.json and .md")
    return report


if __name__ == "__main__":
    main()
