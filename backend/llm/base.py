# ============================================================
# LANGUAGE-MODEL BACKEND INTERFACE
# ============================================================
#
# The rest of Nexora talks to a model only through this interface,
# so the local model (or the runtime serving it) can be replaced
# without touching the answer pipeline.

from dataclasses import dataclass, field


class LLMUnavailable(RuntimeError):
    """The model could not be reached or failed to answer."""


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
        on_token=None
    ):
        """
        Runs one chat completion.

        messages: [{"role": "system"|"user"|"assistant", "content": str}]
        json_schema: when given, the output is constrained to JSON
                     matching this schema.
        on_token: optional callable receiving each piece of text as it
                  is generated (for showing the answer while it is
                  being written).

        Returns an LLMResult. Raises LLMUnavailable on failure.
        """

        raise NotImplementedError
