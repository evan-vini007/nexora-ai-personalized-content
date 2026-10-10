from llm.base import LLMBackend, LLMResult, LLMUnavailable
from llm.ollama_backend import OllamaBackend

import config


_backend = None


def get_backend():
    """
    Returns the configured language-model backend, or None when the
    rule-based generator is forced with NEXORA_LLM_BACKEND=rules.
    """

    global _backend

    if config.LLM_BACKEND != "ollama":
        return None

    if _backend is None:
        _backend = OllamaBackend(
            host=config.OLLAMA_HOST,
            model=config.LLM_MODEL,
            timeout=config.LLM_TIMEOUT,
            keep_alive=config.LLM_KEEP_ALIVE,
            num_ctx=config.LLM_NUM_CTX,
            stall_timeout=config.LLM_STALL_TIMEOUT,
            queue_timeout=config.LLM_QUEUE_TIMEOUT
        )

    return _backend


def new_request():
    """
    Starts a request with a clean slate: a timeout remembered for this
    thread (from an earlier request that ran on it) is forgotten.
    """

    backend = get_backend()
    if backend is not None and hasattr(backend, "forget_thread_failures"):
        backend.forget_thread_failures()


__all__ = [
    "LLMBackend",
    "LLMResult",
    "LLMUnavailable",
    "OllamaBackend",
    "get_backend",
    "new_request"
]
