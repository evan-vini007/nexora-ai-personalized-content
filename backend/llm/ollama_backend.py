# ============================================================
# OLLAMA BACKEND (LOCAL MODEL SERVER)
# ============================================================
#
# Talks to a local Ollama server (config.OLLAMA_HOST, config.LLM_MODEL).
#
# Health (health(), is_available()) separates the reasons a model cannot
# answer, so a busy model is never reported as missing:
#
#   ready                the server answers and the configured model is installed
#   busy                 the server is reachable but slow to list its models
#                        (still usable: requests queue)
#   service_unreachable  nothing answers at the configured address
#   model_missing        the server runs, the model is not installed
#   error                the server answered with an error
#
# Requests (chat()):
#   - wait up to queue_timeout for the FIRST token: Ollama answers one
#     request at a time, and a request queued behind another one (or
#     behind a cold model load, 100 s measured) receives nothing until
#     its turn. (A 60 s wait here, followed by a 60 s global cooldown,
#     made every later question fall back to the rules while the model
#     was simply busy.)
#   - once tokens flow: stall_timeout between tokens, timeout in total
#     (a watchdog closes the connection, which also stops the
#     generation inside Ollama)
#   - a timeout makes further calls of the SAME request (thread) fail
#     at once for a while, so one slow question does not wait out five
#     deadlines; other requests are not affected
#   - every failure carries its kind (llm.base.LLMUnavailable)

import json
import threading
import time

import requests

import cancellation
import priority
from llm.base import LLMBackend, LLMResult, LLMUnavailable

READY_TTL_SECONDS = 30          # a healthy result is re-checked after this
FAILED_TTL_SECONDS = 5          # an unhealthy one sooner: recover quickly
PROBE_TTL_SECONDS = 120         # a successful generation probe is trusted this long
THREAD_FAIL_FAST_SECONDS = 120  # after a timeout, the same request stops calling


class OllamaBackend(LLMBackend):

    name = "ollama"

    def __init__(
        self,
        host,
        model,
        timeout=180,
        keep_alive="30m",
        num_ctx=4096,
        stall_timeout=60,
        queue_timeout=300
    ):
        self.host = host.rstrip("/")

        # Ollama reports untagged models as "<name>:latest".
        self.model = model if ":" in model else f"{model}:latest"
        self.timeout = timeout
        self.stall_timeout = stall_timeout
        self.queue_timeout = max(queue_timeout, stall_timeout)
        self.keep_alive = keep_alive
        self.num_ctx = num_ctx

        self._health = None
        self._health_at = 0.0
        self._probe_at = None
        self._thread_timeouts = {}
        self._lock = threading.Lock()

    # --------------------------------------------------------
    # HEALTH
    # --------------------------------------------------------

    def _set_health(self, state, detail, installed=None):
        with self._lock:
            self._health = {"state": state, "detail": detail, "host": self.host, "model": self.model,
                            "installed": installed if installed is not None else
                            (self._health or {}).get("installed")}
            self._health_at = time.monotonic()
        return self._health

    def _check_tags(self):
        try:
            response = requests.get(f"{self.host}/api/tags", timeout=(3, 10))
            response.raise_for_status()
            installed = sorted(m.get("name") for m in response.json().get("models", []))
        except requests.ConnectionError:     # refused, or no connection in time
            return self._set_health("service_unreachable", f"No model server answers at {self.host}.")
        except requests.Timeout:
            return self._set_health("busy", "The model server is slow to respond (busy).")
        except (requests.RequestException, ValueError) as error:
            return self._set_health("error", f"The model server answered with an error: {error}")
        if self.model not in installed:
            return self._set_health(
                "model_missing", f"The model '{self.model}' is not installed in Ollama.", installed)
        return self._set_health("ready", "Ready.", installed)

    def health(self, deep=False):
        """
        {"state", "detail", "host", "model", "installed", "generation"}.
        deep: also make sure the model can generate (one token; cached,
        so it does not load the model again for every check).
        """

        now = time.monotonic()
        with self._lock:
            cached = self._health
            ttl = READY_TTL_SECONDS if cached and cached["state"] in ("ready", "busy") else FAILED_TTL_SECONDS
            fresh = cached is not None and now - self._health_at < ttl
        result = dict(cached) if fresh else dict(self._check_tags())

        result["generation"] = "not_checked"
        if result["state"] in ("ready", "busy"):
            if self._probe_at is not None and now - self._probe_at < PROBE_TTL_SECONDS:
                result["generation"] = "ok"
            elif deep:
                try:
                    self.chat([{"role": "user", "content": "Reply with OK."}], max_tokens=1)
                    result["generation"] = "ok"
                except LLMUnavailable as error:
                    result["generation"] = error.kind
                    result["detail"] = str(error)
                    if error.kind in ("service_unreachable", "model_missing"):
                        result["state"] = error.kind
        return result

    def is_available(self):
        """The server is reachable and the model installed (it may be busy)."""

        if self._thread_failed():
            return False
        return self.health()["state"] in ("ready", "busy")

    def _thread_failed(self):
        failed = self._thread_timeouts.get(threading.get_ident())
        return failed is not None and time.monotonic() - failed < THREAD_FAIL_FAST_SECONDS

    def forget_thread_failures(self):
        self._thread_timeouts.pop(threading.get_ident(), None)

    # --------------------------------------------------------
    # CHAT
    # --------------------------------------------------------

    def chat(self, messages, temperature=0.3, max_tokens=800, json_schema=None, on_token=None, deadline_s=None):
        """_chat, its duration (without the wait for its turn) recorded by priority (metrics)."""
        started = time.perf_counter()
        outcome = {"ok": False, "cancelled": False}
        try:
            result = self._chat(messages, temperature, max_tokens, json_schema, on_token, deadline_s)
            outcome["ok"] = True
            return result
        except cancellation.GenerationCancelled:
            outcome["cancelled"] = True
            raise
        finally:
            priority.record_call(max(0.0, time.perf_counter() - started - priority.last_wait()),
                                 ok=outcome["ok"], cancelled=outcome["cancelled"])

    def _chat(
        self,
        messages,
        temperature=0.3,
        max_tokens=800,
        json_schema=None,
        on_token=None,
        deadline_s=None
    ):
        """
        deadline_s: a limit for this call alone (queue wait included), for
        optional work such as a visual. Reaching it raises kind "deadline",
        which - unlike a timeout - does not make later calls of the same
        request fail fast.
        """

        if self._thread_failed():
            raise LLMUnavailable(
                "The local model timed out earlier in this request; not waiting again.", "timeout")

        payload = {
            "model": self.model,
            "messages": messages,
            # Streamed so the request has a real deadline: one blocking
            # generation stalled for 32 minutes under GPU memory pressure.
            "stream": True,
            "keep_alive": self.keep_alive,
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens,
                "num_ctx": self.num_ctx
            }
        }

        if json_schema is not None:
            payload["format"] = json_schema

        # background work (an answer's later levels) lets a waiting learner's
        # work (a quiz) go first, between calls (priority.py)
        priority.wait_turn()

        started = time.perf_counter()
        parts = []
        data = {}
        watch = {"first": None, "last": None, "why": None, "done": False}
        token = cancellation.current()
        limit_at = started + deadline_s if deadline_s else None
        queue_wait = min(self.queue_timeout, deadline_s) if deadline_s else self.queue_timeout

        def watchdog(response):
            # closes the connection when the answer stalls, runs over
            # time or the reader stops; that also ends it inside Ollama
            while not watch["done"]:
                time.sleep(0.25)
                now = time.perf_counter()
                if token is not None and token.cancelled:
                    watch["why"] = "stopped"
                elif limit_at is not None and now > limit_at:
                    watch["why"] = "call_deadline"
                elif watch["first"] is not None and now - watch["last"] > self.stall_timeout:
                    watch["why"] = "stalled"
                elif watch["first"] is not None and now - watch["first"] > self.timeout:
                    watch["why"] = "deadline"
                if watch["why"]:
                    try:
                        response.close()
                    except Exception:  # noqa: BLE001
                        pass
                    return

        try:
            with requests.post(
                f"{self.host}/api/chat",
                json=payload,
                stream=True,
                # connect, then the longest wait for the first token (queue)
                timeout=(5, queue_wait)
            ) as response:

                if getattr(response, "status_code", 200) == 404:
                    self._set_health("model_missing", f"The model '{self.model}' is not installed in Ollama.")
                    raise LLMUnavailable(
                        f"The model '{self.model}' is not installed in Ollama "
                        f"(run: ollama pull {self.model}).", "model_missing")
                response.raise_for_status()

                guard = threading.Thread(target=watchdog, args=(response,), daemon=True)
                guard.start()

                for line in response.iter_lines():

                    # Stopped by the reader: leaving the block closes the
                    # connection and stops the generation inside Ollama.
                    cancellation.check()

                    if watch["why"] == "call_deadline":
                        raise LLMUnavailable(f"The time limit of {deadline_s:.0f} s for this step was reached.",
                                             "deadline")

                    if watch["why"] == "deadline" or (
                            watch["first"] is not None
                            and time.perf_counter() - watch["first"] > self.timeout):
                        raise LLMUnavailable(f"Ollama did not finish within {self.timeout:.0f} s.", "timeout")

                    if not line:
                        continue

                    chunk = json.loads(line)

                    if chunk.get("error"):
                        kind = "model_missing" if "not found" in str(chunk["error"]).lower() else "generation_failed"
                        raise LLMUnavailable(f"Ollama error: {chunk['error']}", kind)

                    now = time.perf_counter()
                    if watch["first"] is None:
                        watch["first"] = now
                    watch["last"] = now

                    piece = chunk.get("message", {}).get("content", "")
                    parts.append(piece)

                    if on_token is not None and piece:
                        on_token(piece)

                    if chunk.get("done"):
                        data = chunk
                        break

        except LLMUnavailable as error:
            watch["done"] = True
            self._remember(error)
            raise

        except requests.HTTPError as error:
            watch["done"] = True
            cancellation.check()
            raise LLMUnavailable(f"Ollama answered with an error: {error}", "generation_failed") from error

        except (requests.RequestException, ValueError, AttributeError, OSError) as error:
            watch["done"] = True

            # Closing the connection of a stopped generation can itself
            # fail mid-chunk: that is the stop, not a model failure.
            cancellation.check()

            if watch["why"] == "call_deadline" or (
                    deadline_s and isinstance(error, requests.ReadTimeout) and watch["first"] is None
                    and queue_wait < self.queue_timeout):
                failure = LLMUnavailable(f"The time limit of {deadline_s:.0f} s for this step was reached.",
                                         "deadline")
            elif watch["why"] == "stalled":
                failure = LLMUnavailable(
                    f"The local model stopped producing text for {self.stall_timeout:.0f} s.", "timeout")
            elif watch["why"] == "deadline":
                failure = LLMUnavailable(f"Ollama did not finish within {self.timeout:.0f} s.", "timeout")
            elif isinstance(error, requests.ReadTimeout) and watch["first"] is None:
                failure = LLMUnavailable(
                    f"The local model did not start answering within {self.queue_timeout:.0f} s "
                    "(it may be busy with another request or still loading).", "busy")
            elif isinstance(error, requests.ReadTimeout):
                failure = LLMUnavailable(
                    f"The local model stopped producing text for {self.stall_timeout:.0f} s.", "timeout")
            elif isinstance(error, requests.ConnectionError) and watch["first"] is None:
                self._set_health("service_unreachable", f"No model server answers at {self.host}.")
                failure = LLMUnavailable(
                    f"No local model server answers at {self.host} (is Ollama running?).",
                    "service_unreachable")
            else:
                failure = LLMUnavailable(f"Ollama request failed: {error}", "generation_failed")
            self._remember(failure)
            raise failure from error

        finally:
            watch["done"] = True

        if not data:
            cancellation.check()
            raise LLMUnavailable("Ollama closed the stream before finishing.", "generation_failed")

        text = "".join(parts).strip()

        if not text:
            raise LLMUnavailable("Ollama returned an empty response.", "generation_failed")

        # it answered: the server and the model are fine
        self._probe_at = time.monotonic()
        if not self._health or self._health["state"] != "ready":
            self._set_health("ready", "Ready.")

        # model loading time (Ollama reports it; large when the model was not in memory)
        priority.record_load(data.get("load_duration", 0) / 1e9)
        return LLMResult(
            text=text,
            model=self.model,
            latency_ms=round((time.perf_counter() - started) * 1000),
            prompt_tokens=data.get("prompt_eval_count", 0),
            output_tokens=data.get("eval_count", 0),
            metadata={
                "done_reason": data.get("done_reason"),
                "eval_duration_ns": data.get("eval_duration", 0),
                "load_duration_ns": data.get("load_duration", 0)
            }
        )

    def _remember(self, error):
        if error.kind in ("busy", "timeout"):
            self._thread_timeouts[threading.get_ident()] = time.monotonic()
