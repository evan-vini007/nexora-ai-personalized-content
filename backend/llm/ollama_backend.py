# ============================================================
# OLLAMA BACKEND (LOCAL MODEL SERVER)
# ============================================================

import json
import time

import requests

import cancellation
from llm.base import LLMBackend, LLMResult, LLMUnavailable


# A failed availability check is remembered briefly, so a stopped
# model server does not add a connection timeout to every request.
AVAILABILITY_TTL_SECONDS = 15

# After a call times out or stalls, further calls fail at once for this
# long. One question makes up to five model calls; under memory
# pressure each one waited out its own deadline (about 850 s in total
# in the end-to-end evaluation) instead of falling back after the first.
FAILURE_COOLDOWN_SECONDS = 60


class OllamaBackend(LLMBackend):

    name = "ollama"

    def __init__(
        self,
        host,
        model,
        timeout=180,
        keep_alive="30m",
        num_ctx=4096,
        stall_timeout=60
    ):
        self.host = host.rstrip("/")

        # Ollama reports untagged models as "<name>:latest".
        self.model = model if ":" in model else f"{model}:latest"
        self.timeout = timeout
        self.stall_timeout = stall_timeout
        self.keep_alive = keep_alive
        self.num_ctx = num_ctx

        self._available = None
        self._checked_at = 0.0
        self._failed_at = None

    # --------------------------------------------------------
    # AVAILABILITY
    # --------------------------------------------------------

    def is_available(self):

        now = time.monotonic()

        if self._failed_at is not None and now - self._failed_at < FAILURE_COOLDOWN_SECONDS:
            return False

        if (
            self._available is not None
            and now - self._checked_at < AVAILABILITY_TTL_SECONDS
        ):
            return self._available

        try:
            response = requests.get(
                f"{self.host}/api/tags",
                timeout=2
            )
            response.raise_for_status()

            installed = {
                model.get("name")
                for model in response.json().get("models", [])
            }

            self._available = self.model in installed

        except (requests.RequestException, ValueError):
            self._available = False

        self._checked_at = now

        return self._available

    # --------------------------------------------------------
    # CHAT
    # --------------------------------------------------------

    def chat(
        self,
        messages,
        temperature=0.3,
        max_tokens=800,
        json_schema=None,
        on_token=None
    ):

        payload = {
            "model": self.model,
            "messages": messages,
            # Streamed so the request has a real deadline. With a single
            # blocking response, requests' timeout only limits each read:
            # one generation stalled for 32 minutes under GPU memory
            # pressure without ever timing out.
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

        if (
            self._failed_at is not None
            and time.monotonic() - self._failed_at < FAILURE_COOLDOWN_SECONDS
        ):
            raise LLMUnavailable(
                "The local model failed moments ago; not retrying yet."
            )

        started = time.perf_counter()
        deadline = started + self.timeout
        parts = []
        data = {}

        try:
            # connect timeout, then the longest wait for the next token
            with requests.post(
                f"{self.host}/api/chat",
                json=payload,
                stream=True,
                timeout=(5, self.stall_timeout)
            ) as response:

                response.raise_for_status()

                for line in response.iter_lines():

                    # Stopped by the reader: raising here leaves the
                    # block, which closes the connection and so stops
                    # the generation inside Ollama as well.
                    cancellation.check()

                    if time.perf_counter() > deadline:
                        # Leaving the block closes the connection, which
                        # also cancels the generation inside Ollama.
                        self._failed_at = time.monotonic()
                        raise LLMUnavailable(
                            f"Ollama did not finish within {self.timeout:.0f} s."
                        )

                    if not line:
                        continue

                    chunk = json.loads(line)

                    if chunk.get("error"):
                        raise LLMUnavailable(f"Ollama error: {chunk['error']}")

                    piece = chunk.get("message", {}).get("content", "")
                    parts.append(piece)

                    if on_token is not None and piece:
                        on_token(piece)

                    if chunk.get("done"):
                        data = chunk
                        break

        except (requests.RequestException, ValueError) as error:

            # Closing the connection of a stopped generation can itself
            # fail mid-chunk: that is the stop, not a model failure.
            cancellation.check()

            # Force a fresh availability check next time, and stop
            # further calls for a while.
            self._available = None
            self._failed_at = time.monotonic()

            raise LLMUnavailable(
                f"Ollama request failed: {error}"
            ) from error

        if not data:
            cancellation.check()
            self._available = None
            self._failed_at = time.monotonic()
            raise LLMUnavailable("Ollama closed the stream before finishing.")

        self._failed_at = None

        text = "".join(parts).strip()

        if not text:
            raise LLMUnavailable("Ollama returned an empty response.")

        return LLMResult(
            text=text,
            model=self.model,
            latency_ms=round((time.perf_counter() - started) * 1000),
            prompt_tokens=data.get("prompt_eval_count", 0),
            output_tokens=data.get("eval_count", 0),
            metadata={
                "done_reason": data.get("done_reason"),
                "eval_duration_ns": data.get("eval_duration", 0)
            }
        )
