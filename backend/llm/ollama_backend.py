# ============================================================
# OLLAMA BACKEND (LOCAL MODEL SERVER)
# ============================================================

import time

import requests

from llm.base import LLMBackend, LLMResult, LLMUnavailable


# A failed availability check is remembered briefly, so a stopped
# model server does not add a connection timeout to every request.
AVAILABILITY_TTL_SECONDS = 15


class OllamaBackend(LLMBackend):

    name = "ollama"

    def __init__(
        self,
        host,
        model,
        timeout=180,
        keep_alive="30m",
        num_ctx=4096
    ):
        self.host = host.rstrip("/")

        # Ollama reports untagged models as "<name>:latest".
        self.model = model if ":" in model else f"{model}:latest"
        self.timeout = timeout
        self.keep_alive = keep_alive
        self.num_ctx = num_ctx

        self._available = None
        self._checked_at = 0.0

    # --------------------------------------------------------
    # AVAILABILITY
    # --------------------------------------------------------

    def is_available(self):

        now = time.monotonic()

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
        json_schema=None
    ):

        payload = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "keep_alive": self.keep_alive,
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens,
                "num_ctx": self.num_ctx
            }
        }

        if json_schema is not None:
            payload["format"] = json_schema

        started = time.perf_counter()

        try:
            response = requests.post(
                f"{self.host}/api/chat",
                json=payload,
                timeout=self.timeout
            )
            response.raise_for_status()
            data = response.json()

        except (requests.RequestException, ValueError) as error:

            # Force a fresh availability check next time.
            self._available = None

            raise LLMUnavailable(
                f"Ollama request failed: {error}"
            ) from error

        text = (
            data.get("message", {}).get("content") or ""
        ).strip()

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
