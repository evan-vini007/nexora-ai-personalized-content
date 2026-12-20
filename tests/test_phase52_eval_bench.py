"""Phase 52: the API latency and memory benchmarks.

bench_api is exercised over real HTTP against a tiny stand-in server on a
free local port (not NEXORA, no model); bench_memory measures this test
process and one small child process.
"""

import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import config
import learner_store as store

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import bench_api  # noqa: E402
import bench_memory  # noqa: E402


# ------------------------------------------------------------
# PERCENTILES AND REQUESTS
# ------------------------------------------------------------

def test_summary_nearest_rank_by_hand():
    s = bench_api.summary([float(v) for v in range(20, 0, -1)])
    assert s == {"n": 20, "p50": 10.0, "p95": 19.0, "p99": 20.0, "max": 20.0, "mean": 10.5}
    assert bench_api.summary([5.0])["p99"] == 5.0
    assert bench_api.summary([])["p95"] is None


def test_recommend_payloads_are_seeded_and_varied():
    a = bench_api.recommend_payloads(["s1", "s2", "s3"], ["Loops", "java-loops"], 300, seed=1)
    assert a == bench_api.recommend_payloads(["s1", "s2", "s3"], ["Loops", "java-loops"], 300, seed=1)
    assert {p["student_id"] for p in a} == {"s1", "s2", "s3"}
    with_topic = sum(1 for p in a if "context" in p)
    assert 150 < with_topic < 250 and all(p["top_k"] == 5 for p in a)


def test_contract_problems():
    good = {"student_id": "s", "generated_at": "t",
            "recommendations": [{"content_id": "c", "title": "T", "score": 0.5, "reason": "because"}]}
    assert bench_api.contract_problems(good) == []
    bad = {"student_id": "s", "recommendations": [{"content_id": "c", "score": 1, "reason": " "}]}
    assert bench_api.contract_problems(bad) == ["missing generated_at", "recommendation without ['title']",
                                                "recommendation without a reason"]


# ------------------------------------------------------------
# OVER REAL HTTP, AGAINST A STAND-IN SERVER
# ------------------------------------------------------------

class StandIn(BaseHTTPRequestHandler):
    counts = {}

    def log_message(self, *args):
        pass

    def _send(self, status, data):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        StandIn.counts[self.path] = StandIn.counts.get(self.path, 0) + 1
        if self.path == "/api/v1/health":
            self._send(200, {"status": "ok", "components": {"verifier": {"loaded": False, "model": "fake"}}})
        elif self.path == "/api/v1/students":
            self._send(200, {"students": [{"student_id": f"S{i}"} for i in range(8)]})
        else:
            self._send(404, {"error": "no"})

    def do_POST(self):
        StandIn.counts[self.path] = StandIn.counts.get(self.path, 0) + 1
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/api/v1/recommend":
            if payload["student_id"] == "S7":
                return self._send(403, {"error": "not yours"})
            self._send(200, {"student_id": payload["student_id"], "generated_at": "now", "recommendations": [
                {"content_id": "c1", "title": "C1", "score": 0.9, "reason": "weak topic"}]})
        elif self.path == "/api/v1/verify":
            self._send(200, {"verdict": "trustworthy", "reliability_score": 0.9})


@pytest.fixture
def server():
    StandIn.counts = {}
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), StandIn)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


def test_bench_api_end_to_end(server, tmp_path):
    report = bench_api.main(["--base-url", server, "-n", "40", "--warmup", "5", "--verify-limit", "6",
                             "--out-dir", str(tmp_path)])
    rec, ver = report["recommend"], report["verify"]
    # warm-up requests are sent but not measured
    assert StandIn.counts["/api/v1/recommend"] == 45 and rec["requests"] == 40 and rec["warmup_excluded"] == 5
    assert sum(rec["statuses"].values()) == 40 and rec["latency_ms"]["n"] == rec["statuses"]["200"]
    assert rec["statuses"].get("403", 0) > 0 and rec["errors"][0]["status"] == 403
    assert rec["contract_problems"] == {} and rec["p95_under_1s"] is True
    # the first verify call is reported apart, and called cold because the verifier was not loaded
    assert StandIn.counts["/api/v1/verify"] == 6 and ver["latency_ms"]["n"] == 5
    assert ver["first_call"]["cold"] is True and ver["first_call"]["status"] == 200
    written = [f for f in os.listdir(tmp_path) if f.startswith("bench_api-")]
    assert sorted(f.rsplit(".", 1)[1] for f in written) == ["json", "md"]
    md = open(tmp_path / [f for f in written if f.endswith(".md")][0], encoding="utf-8").read()
    assert "POST /api/v1/recommend" in md and "server already running" in md


def test_bench_api_never_starts_a_server_by_itself(tmp_path):
    with pytest.raises(SystemExit, match="No NEXORA server answers"):
        bench_api.main(["--base-url", "http://127.0.0.1:9", "--out-dir", str(tmp_path), "--timeout", "2"])
    assert not os.listdir(tmp_path)


# ------------------------------------------------------------
# MEMORY
# ------------------------------------------------------------

def test_parse_nvidia_smi_keeps_gpu_apart_and_handles_na():
    gpu = bench_memory.parse_nvidia_smi("NVIDIA GeForce RTX 3050 Laptop GPU, 1234, 4096\n",
                                        "4321, 900\n5555, [N/A]\n")
    assert gpu["available"] and gpu["gpus"][0] == {"name": "NVIDIA GeForce RTX 3050 Laptop GPU",
                                                   "used_mb": 1234.0, "total_mb": 4096.0}
    assert bench_memory.gpu_for(gpu, {4321, 5555}) == 900.0
    assert bench_memory.gpu_for(gpu, {1}) is None
    assert bench_memory.parse_nvidia_smi("")["available"] is False


def test_tree_memory_and_sampler_on_this_process():
    own = bench_memory.tree_memory(os.getpid())
    assert own["rss_mb"] > 10 and own["processes"] >= 1
    with bench_memory.Sampler(os.getpid(), interval=0.02) as sampler:
        data = [bytearray(1024) for _ in range(20000)]
        threading.Event().wait(0.2)
    result = sampler.result()
    assert result["samples"] >= 2 and result["peak_rss_mb"] >= result["mean_rss_mb"] > 0
    assert data and bench_memory.tree_memory(2 ** 30) is None


def test_measure_in_process_child_on_a_tiny_store(tmp_path, monkeypatch):
    db = str(tmp_path / "learners.db")
    monkeypatch.setattr(config, "LEARNERS_PATH", db)
    store._catalog_cache.update(topics=None, content=None)
    store.load_catalog({"topics": [{"topic_id": "t1", "name": "T1"}],
                        "content": [{"content_id": "c1", "title": "C1", "topic_id": "t1", "difficulty": 0.3}]})
    store.upsert_student("s1")
    store._catalog_cache.update(topics=None, content=None)
    result = bench_memory.measure_in_process(db, requests=20, interval=0.05)
    child = result["child_report"]
    assert child["requests"] == 20 and child["students"] == 1 and child["catalog_items"] == 1
    assert child["rss_after_import_mb"] >= child["rss_before_import_mb"] > 0
    assert result["sampled"]["peak_rss_mb"] > 0


def test_memory_markdown_never_adds_gpu_to_ram():
    report = {"date": "d", "duration_s": 1, "system": {"total_mb": 16000, "available_mb": 2000},
              "server": {"pid": 1, "name": "python", "during": None, "gpu_mb": 1500.0,
                         "sampled": {"peak_rss_mb": 900.0, "mean_rss_mb": 800.0, "peak_private_mb": 950.0,
                                     "samples": 10}},
              "gpu": {"available": True, "gpus": [{"name": "GPU", "used_mb": 2000.0, "total_mb": 4096.0}]}}
    md = bench_memory.markdown(report)
    assert "| 900.0 MB | 800.0 MB | 950.0 MB | 10 | yes |" in md
    assert "GPU memory of these processes: 1500.0 MB" in md and "not RAM" in md
