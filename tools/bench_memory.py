"""
Resident memory (RAM) of the PS4 recommendation stack and of a running
server, with GPU memory reported separately (it is not RAM).

    python tools/bench_memory.py --in-process                  # a recommend-only process (synthetic data)
    python tools/bench_memory.py --in-process --db data/learners.db --requests 500
    python tools/bench_memory.py --pid 12345 --duration 60     # sample a running server for 60 s
    python tools/bench_memory.py --pid 12345 --during "python tools/bench_api.py --skip-verify"

--in-process  starts a child Python process that imports the PS4 stack
              (learner store, mastery, recommender, ingestion and, when
              present, the content embedding) and serves --requests
              recommendations in-process; its RSS (with any children) is
              sampled every --interval seconds. Without --db the child
              uses a temporary database of --students synthetic learners
              (tools/make_demo_learners.py), built before the child starts
              so data generation is not counted.
--pid         samples the RSS of that process and all its children, for
              --duration seconds or while the --during command runs (e.g.
              a benchmark that loads the server), and reports the peak.

RSS is the resident set (the working set on Windows); on Windows the
private bytes are reported too. PS4 limit: <= 4 GB RAM. GPU memory comes
from nvidia-smi when available and is never added to the RAM figures.
Writes evaluation/bench_memory-<date>.json and .md (--out-dir to change).
"""

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MB = 2 ** 20
LIMIT_MB = 4096


def tree_memory(pid):
    """{"rss_mb", "private_mb" (Windows) , "processes"} of a process and its children; None if gone."""

    import psutil

    try:
        root = psutil.Process(pid)
        processes = [root] + root.children(recursive=True)
    except psutil.Error:
        return None
    rss = private = 0
    alive = 0
    for process in processes:
        try:
            info = process.memory_info()
        except psutil.Error:
            continue
        alive += 1
        rss += info.rss
        private += getattr(info, "private", 0)
    return {"rss_mb": round(rss / MB, 1), "private_mb": round(private / MB, 1) if private else None,
            "processes": alive}


class Sampler:
    """Samples tree_memory(pid) in a thread; keeps the peak and the mean."""

    def __init__(self, pid, interval=0.1):
        self.pid, self.interval = pid, interval
        self.samples = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        while not self._stop.is_set():
            sample = tree_memory(self.pid)
            if sample is None:
                break
            self.samples.append(sample)
            self._stop.wait(self.interval)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        self._thread.join(5)

    def result(self):
        if not self.samples:
            return {"samples": 0}
        rss = [s["rss_mb"] for s in self.samples]
        private = [s["private_mb"] for s in self.samples if s["private_mb"] is not None]
        return {"samples": len(rss), "interval_s": self.interval, "peak_rss_mb": max(rss),
                "mean_rss_mb": round(sum(rss) / len(rss), 1), "last_rss_mb": rss[-1],
                "peak_private_mb": max(private) if private else None,
                "max_processes": max(s["processes"] for s in self.samples)}


def parse_nvidia_smi(gpu_csv, apps_csv=""):
    """GPU memory from `nvidia-smi --query-gpu=name,memory.used,memory.total` and
    `--query-compute-apps=pid,used_memory` (csv, noheader, nounits)."""

    gpus = []
    for line in gpu_csv.strip().splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 3:
            gpus.append({"name": parts[0], "used_mb": _num(parts[1]), "total_mb": _num(parts[2])})
    processes = []
    for line in apps_csv.strip().splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 2 and parts[0].isdigit():
            processes.append({"pid": int(parts[0]), "used_mb": _num(parts[1])})
    return {"available": bool(gpus), "gpus": gpus, "processes": processes}


def _num(text):
    try:
        return float(text)
    except ValueError:
        return None     # "[N/A]" (per-process memory is often not reported under Windows WDDM)


def gpu_memory():
    exe = shutil.which("nvidia-smi")
    if not exe:
        return {"available": False, "reason": "nvidia-smi not found"}
    try:
        gpus = subprocess.run([exe, "--query-gpu=name,memory.used,memory.total", "--format=csv,noheader,nounits"],
                              capture_output=True, text=True, timeout=20).stdout
        apps = subprocess.run([exe, "--query-compute-apps=pid,used_memory", "--format=csv,noheader,nounits"],
                              capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.SubprocessError) as error:
        return {"available": False, "reason": str(error)}
    return parse_nvidia_smi(gpus, apps)


def gpu_for(gpu, pids):
    """GPU memory of the given processes (None when the driver does not say)."""

    if not gpu.get("available"):
        return None
    used = [p["used_mb"] for p in gpu.get("processes", []) if p["pid"] in pids and p["used_mb"] is not None]
    return round(sum(used), 1) if used else None


def system_memory():
    import psutil

    vm = psutil.virtual_memory()
    return {"total_mb": round(vm.total / MB), "available_mb": round(vm.available / MB), "percent_used": vm.percent}


# ------------------------------------------------------------
# THE CHILD: IMPORT THE PS4 STACK AND SERVE RECOMMENDATIONS
# ------------------------------------------------------------

def child(db, requests):
    import psutil

    process = psutil.Process()
    before_import = process.memory_info().rss
    os.environ["NEXORA_LEARNERS_PATH"] = db
    sys.path.insert(0, os.path.join(ROOT, "backend"))
    import ingest  # noqa: F401 - part of the stack being measured
    import learner_store as store
    import mastery  # noqa: F401
    import recommender

    embedding = None
    try:
        import content_embedding
        content_embedding.ensure()
        embedding = content_embedding.info()
    except ImportError:
        pass
    store.ensure_catalog()
    after_import = process.memory_info().rss
    students = store.student_ids() or ["nobody"]
    topics = list(store.topics())
    latencies = []
    for i in range(requests):
        context = {"current_topic": topics[i % len(topics)]} if topics and i % 3 else {}
        started = time.perf_counter()
        recommender.recommend(students[i % len(students)], 5, context, log=False)
        latencies.append((time.perf_counter() - started) * 1000)
    latencies.sort()
    print(json.dumps({
        "rss_before_import_mb": round(before_import / MB, 1), "rss_after_import_mb": round(after_import / MB, 1),
        "rss_after_serving_mb": round(process.memory_info().rss / MB, 1), "requests": requests,
        "students": len(students), "catalog_items": len(store.content()), "content_embedding": embedding,
        "latency_ms": {"p50": round(latencies[len(latencies) // 2], 1),
                       "p95": round(latencies[max(0, -(-95 * len(latencies) // 100) - 1)], 1),
                       "max": round(latencies[-1], 1)} if latencies else None,
    }), flush=True)


def synthetic_db(folder, students):
    db = os.path.join(folder, "learners.db")
    subprocess.run([sys.executable, os.path.join(ROOT, "tools", "make_demo_learners.py"), "--students",
                    str(students), "--out", os.path.join(folder, "csv"), "--load"], check=True,
                   env={**os.environ, "NEXORA_LEARNERS_PATH": db}, stdout=subprocess.DEVNULL)
    return db


def measure_in_process(db, requests, interval):
    command = [sys.executable, os.path.abspath(__file__), "--child", "--db", db, "--requests", str(requests)]
    process = subprocess.Popen(command, stdout=subprocess.PIPE, text=True, cwd=ROOT)
    with Sampler(process.pid, interval) as sampler:
        out, _ = process.communicate()
    if process.returncode:
        raise SystemExit(f"The measured process failed (exit {process.returncode}).")
    reported = json.loads(out.strip().splitlines()[-1])
    return {"sampled": sampler.result(), "child_report": reported}


def measure_pid(pid, duration, during, interval):
    import psutil

    try:
        name = psutil.Process(pid).name()
    except psutil.Error:
        raise SystemExit(f"No process {pid}.") from None
    command_result = None
    with Sampler(pid, interval) as sampler:
        if during:
            started = time.perf_counter()
            completed = subprocess.run(shlex.split(during, posix=os.name != "nt"), cwd=ROOT)
            command_result = {"command": during, "exit_code": completed.returncode,
                              "seconds": round(time.perf_counter() - started, 1)}
        else:
            time.sleep(duration)
    try:
        pids = {pid} | {c.pid for c in psutil.Process(pid).children(recursive=True)}
    except psutil.Error:
        pids = {pid}
    return {"pid": pid, "name": name, "sampled": sampler.result(), "during": command_result, "pids": sorted(pids)}


def markdown(report):
    lines = [f"# Memory benchmark ({report['date']})", "",
             f"System RAM: {report['system']['total_mb']} MB total, {report['system']['available_mb']} MB "
             f"available at the start. PS4 limit: {LIMIT_MB} MB RAM. RSS = resident set (working set on "
             f"Windows), the process and all its children. GPU memory is reported separately and is not RAM.", ""]
    for key, title in (("in_process", "Recommend-only process (PS4 stack in-process)"),
                       ("server", "Running server")):
        part = report.get(key)
        if not part:
            continue
        s = part["sampled"]
        lines += [f"## {title}", "",
                  "| Peak RSS | Mean RSS | Peak private bytes | Samples | Within 4 GB |", "|---|---|---|---|---|",
                  f"| {s.get('peak_rss_mb')} MB | {s.get('mean_rss_mb')} MB | {s.get('peak_private_mb')} MB | "
                  f"{s.get('samples')} | {'yes' if (s.get('peak_rss_mb') or 0) <= LIMIT_MB else 'NO'} |", ""]
        if key == "in_process":
            c = part["child_report"]
            lines += [f"Data: {part['data']}. The child reported RSS {c['rss_before_import_mb']} MB before the "
                      f"imports, {c['rss_after_import_mb']} MB after, {c['rss_after_serving_mb']} MB after "
                      f"{c['requests']} recommendations over {c['students']} students "
                      f"(latency {c['latency_ms']}). Content embedding: {c['content_embedding']}.", ""]
        else:
            lines += [f"Process {part['pid']} ({part['name']}); "
                      + (f"while running `{part['during']['command']}`" if part["during"] else
                         f"for {report['duration_s']} s") + ".", ""]
        lines += [f"GPU memory of these processes: {part.get('gpu_mb')} MB (None = not reported by the driver).", ""]
    gpu = report["gpu"]
    if gpu.get("available"):
        lines += ["GPU (whole device, nvidia-smi): " + "; ".join(
            f"{g['name']} {g['used_mb']} of {g['total_mb']} MB used" for g in gpu["gpus"]) + "."]
    else:
        lines += [f"GPU: not measured ({gpu.get('reason')})."]
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--in-process", action="store_true")
    parser.add_argument("--db", help="learner database for --in-process (default: temporary synthetic data)")
    parser.add_argument("--students", type=int, default=300)
    parser.add_argument("--requests", type=int, default=300)
    parser.add_argument("--pid", type=int)
    parser.add_argument("--duration", type=float, default=30)
    parser.add_argument("--during", help="command to run while sampling --pid")
    parser.add_argument("--interval", type=float, default=0.1)
    parser.add_argument("--out-dir", default=os.path.join(ROOT, "evaluation"))
    parser.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    if args.child:
        return child(args.db, args.requests)
    if not args.in_process and not args.pid:
        parser.error("pass --in-process and/or --pid")

    report = {"date": datetime.now(timezone.utc).isoformat(timespec="seconds"), "system": system_memory(),
              "duration_s": args.duration}
    if args.in_process:
        temp = None
        db = args.db
        if not db:
            temp = tempfile.mkdtemp(prefix="nexora-bench-memory-")
            db = synthetic_db(temp, args.students)
        try:
            report["in_process"] = {"data": args.db or f"SYNTHETIC ({args.students} learners, temporary)",
                                    **measure_in_process(db, args.requests, args.interval)}
        finally:
            if temp:
                shutil.rmtree(temp, ignore_errors=True)
        print(json.dumps(report["in_process"], indent=1), flush=True)
    if args.pid:
        report["server"] = measure_pid(args.pid, args.duration, args.during, args.interval)
        print(json.dumps(report["server"], indent=1), flush=True)

    report["gpu"] = gpu_memory()
    for key in ("in_process", "server"):
        if key in report:
            pids = set(report[key].get("pids") or [])
            report[key]["gpu_mb"] = gpu_for(report["gpu"], pids) if pids else None

    os.makedirs(args.out_dir, exist_ok=True)
    stem = os.path.join(args.out_dir, f"bench_memory-{datetime.now().strftime('%Y-%m-%d')}")
    json.dump(report, open(stem + ".json", "w", encoding="utf-8"), indent=1)
    open(stem + ".md", "w", encoding="utf-8").write(markdown(report))
    print(f"Wrote {stem}.json and .md")
    return report


if __name__ == "__main__":
    main()
