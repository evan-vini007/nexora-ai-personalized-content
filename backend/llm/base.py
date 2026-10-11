# ============================================================
# LANGUAGE-MODEL BACKEND INTERFACE
# ============================================================
#
# The rest of Nexora talks to a model only through this interface,
# so the local model (or the runtime serving it) can be replaced
# without touching the answer pipeline.

from dataclasses import dataclass, field


class LLMUnavailable(RuntimeError):
    """
    The model could not be reached or failed to answer. `kind` says why,
    so a busy model is not mistaken for a missing one:

      service_unreachable  the model server is not running / not reachable
      model_missing        the server runs, the configured model is not installed
      busy                 the server is reachable but did not start answering in time
                           (another request, or the model still loading)
      timeout              the answer started but stalled or ran over its time limit
      generation_failed    the server answered with an error or unreadable output
    """

    def __init__(self, message, kind="generation_failed"):
        super().__init__(message)
        self.kind = kind


@dataclass
class LLMResult:
    text: str
    model: str
    latency_ms: int
    prompt_tokens: int = 0
    output_tokens: int = 0
    metadata: dict = field(default_factory=dict)


class LLMBackend:

    name = "base"
    model = ""

    def is_available(self):
        raise NotImplementedError

    def chat(
        self,
        messages,
        temperature=0.3,
        max_tokens=800,
        json_schema=None,
        on_token=None,
        deadline_s=None
    ):
        """
        Runs one chat completion.

        messages: [{"role": "system"|"user"|"assistant", "content": str}]
        json_schema: when given, the output is constrained to JSON
                     matching this schema.
        on_token: optional callable receiving each piece of text as it
                  is generated (for showing the answer while it is
                  being written).
        deadline_s: optional limit for this call alone; reaching it
                    raises LLMUnavailable of kind "deadline".

        Returns an LLMResult. Raises LLMUnavailable on failure.
        """

        raise NotImplementedError
