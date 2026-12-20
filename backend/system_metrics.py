# ============================================================
# NEXORA - OPERATIONAL METRICS
# ============================================================
#
# One snapshot for administrators (GET /api/v1/admin/metrics): the
# scheduler (priority.py: calls, waits and durations per priority, model
# loading time), the background queues (quiz and course preparation), the
# generation jobs learners are running, and the machine (CPU, RAM, GPU).
# Every number is measured in this process; nothing is estimated. GPU
# figures come from nvidia-smi when it is installed, else they are null.

import shutil
import subprocess
import threading
import time

import cancellation
import course_prep
import priority
import quiz_prep

try:
    import psutil
except ImportError:  # pragma: no cover - psutil is in requirements
    psutil = None

GPU_CACHE_S = 10
_gpu = {"at": 0.0, "value": None}
_gpu_lock = threading.Lock()


def gpu():
    """{name, memory_total_mb, memory_used_mb, utilization_percent} from nvidia-smi, cached; None without it."""
    with _gpu_lock:
        if time.monotonic() - _gpu["at"] < GPU_CACHE_S:
            return _gpu["value"]
        value = None
        exe = shutil.which("nvidia-smi")
        if exe:
            try:
                out = subprocess.run([exe, "--query-gpu=name,memory.total,memory.used,utilization.gpu",
                                      "--format=csv,noheader,nounits"], capture_output=True, text=True,
                                     timeout=5).stdout.strip().splitlines()
                if out:
                    name, total, used, util = [part.strip() for part in out[0].split(",")]
                    value = {"name": name, "memory_total_mb": int(total), "memory_used_mb": int(used),
                             "utilization_percent": int(util)}
            except (OSError, ValueError, subprocess.SubprocessError):
                value = None
        _gpu.update(at=time.monotonic(), value=value)
        return value


def machine():
    if psutil is None:
        return {"cpu_percent": None, "ram": None, "gpu": gpu()}
    memory = psutil.virtual_memory()
    return {"cpu_percent": psutil.cpu_percent(interval=0.2), "cpu_threads": psutil.cpu_count(),
            "ram": {"total_gb": round(memory.total / 2 ** 30, 1), "used_gb": round(memory.used / 2 ** 30, 1),
                    "available_gb": round(memory.available / 2 ** 30, 1), "percent": memory.percent},
            "gpu": gpu()}


def queues():
    with quiz_prep._lock:
        quiz_pending = len(quiz_prep._pending)
    with cancellation._jobs_lock:
        jobs = len(cancellation._jobs)
    prep = course_prep.overview()
    return {"quiz_preparation": {"pending_jobs": quiz_pending, "queued": quiz_prep._queue.qsize()},
            "course_preparation": {**prep["queue"], "stats": prep["stats"], "lesson_seconds": prep["lesson_seconds"]},
            "learner_generations_running": jobs}


def snapshot():
    return {"scheduler": priority.metrics(), "queues": queues(), "machine": machine(),
            "at": time.strftime("%Y-%m-%dT%H:%M:%S")}
