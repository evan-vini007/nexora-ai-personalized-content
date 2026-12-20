# ============================================================
# NEXORA - NATURAL LANGUAGE INFERENCE MODEL
# ============================================================
#
# Scores whether a premise (an evidence sentence) entails, contradicts
# or is neutral towards a hypothesis (a claim).
#
# Default model: MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli, a
# DeBERTa-v3-base cross-encoder trained on MNLI, FEVER (fact
# verification) and ANLI (adversarial NLI). It runs locally from
# models/; nothing is sent to an external service.

import os
import threading
import time

import cancellation
import config

# Batch size on a CPU. The CPU allocator keeps the peak activation memory
# of the largest batch it has run (warm_up runs batch_size pairs at 384
# tokens): batch 32 kept a CPU server at 3.9 GB RAM, batch 8 at 2.1 GB,
# with warm-up 14 s instead of 50 s (measured 2026-12-21, i5-13420H).
CPU_BATCH = int(os.environ.get("NEXORA_NLI_CPU_BATCH", "8"))


PAD_MULTIPLE = 64


class NLIUnavailable(RuntimeError):
    """The NLI model is not installed or failed to load."""


class NLIModel:

    name = "nli"

    def __init__(self, model_dir, device="auto", batch_size=32, max_length=384):
        self.model_dir = model_dir
        self.requested_device = device
        self.batch_size = batch_size
        self.max_length = max_length

        self.model = None
        self.tokenizer = None
        self.device = None
        # True once warm_up() has run every padded length: until then a
        # request may wait behind it (about 50 s on a CPU, 1-2 s on a GPU)
        self.warm = False
        self.labels = None
        self.load_ms = 0
        self._lock = threading.Lock()
        # The tokenizer and model are used by one thread at a time: the
        # start-up warm-up and the first request can overlap, and the
        # fast tokenizer fails ("Already borrowed") when shared.
        self._use_lock = threading.Lock()

    @property
    def model_name(self):
        return os.path.basename(os.path.normpath(self.model_dir))

    def is_installed(self):
        return all(
            os.path.isfile(os.path.join(self.model_dir, name))
            for name in ("config.json", "model.safetensors", "tokenizer.json")
        )

    def load(self):

        with self._lock:

            if self.model is not None:
                return

            if not self.is_installed():
                raise NLIUnavailable(
                    f"NLI model not found in {self.model_dir}."
                )

            started = time.perf_counter()

            try:
                # Imported here so the app starts (and the rule-based
                # path works) even where torch is not installed.
                import torch
                from transformers import (
                    AutoModelForSequenceClassification,
                    AutoTokenizer,
                )
            except ImportError as error:
                raise NLIUnavailable(
                    "torch and transformers are required for verification."
                ) from error

            if self.requested_device == "auto":
                device = "cuda" if torch.cuda.is_available() else "cpu"
            else:
                device = self.requested_device

            tokenizer = AutoTokenizer.from_pretrained(self.model_dir)
            model = AutoModelForSequenceClassification.from_pretrained(
                self.model_dir,
                # Half precision halves VRAM use next to the language model.
                dtype=torch.float16 if device == "cuda" else torch.float32
            )
            model.to(device)
            model.eval()

            # Read the label order from the model's own config rather
            # than assuming it.
            id2label = {
                int(k): v.lower() for k, v in model.config.id2label.items()
            }
            needed = {"entailment", "neutral", "contradiction"}

            if set(id2label.values()) != needed:
                raise NLIUnavailable(
                    f"Unexpected NLI labels: {sorted(id2label.values())}"
                )

            self.tokenizer = tokenizer
            self.model = model
            self.device = device
            if device == "cpu":
                self.batch_size = min(self.batch_size, CPU_BATCH)
            self.labels = id2label
            self._torch = torch
            self.load_ms = round((time.perf_counter() - started) * 1000)

    @property
    def loaded(self):
        return self.model is not None

    def move_to_cpu(self):
        """Fallback when the GPU runs out of memory."""

        torch = self._torch
        self.model = self.model.to("cpu").float()
        self.device = "cpu"
        self.batch_size = min(self.batch_size, CPU_BATCH)
        if torch.cuda.is_available():
            torch.cuda.empty_cache()

    def predict(self, pairs):
        """
        pairs: [(premise, hypothesis), ...]
        Returns [{"entailment": p, "neutral": p, "contradiction": p}, ...]

        If the GPU runs out of memory (it is shared with the language
        model), the model moves to the CPU and the batch is retried:
        slower, but the claims are still checked.
        """

        if not pairs:
            return []

        self.load()

        with self._use_lock:
            try:
                return self._predict(pairs)
            except RuntimeError as error:
                if "out of memory" not in str(error).lower() or self.device == "cpu":
                    raise
                print("NLI: GPU out of memory, continuing on the CPU.")
                self.move_to_cpu()
                return self._predict(pairs)

    def _predict(self, pairs):

        torch = self._torch
        results = []

        for start in range(0, len(pairs), self.batch_size):
            cancellation.check()
            batch = pairs[start:start + self.batch_size]

            def encode(truncation):
                return self.tokenizer(
                    [p for p, _ in batch],
                    [h for _, h in batch],
                    padding=True,
                    # Lengths rounded up to a multiple of 64 leave only a few
                    # input shapes. The GPU prepares kernels for each new
                    # shape on first use, which made the first verification
                    # 4x slower than later ones (5.8 s vs 1.5 s for 70 pairs).
                    pad_to_multiple_of=PAD_MULTIPLE,
                    truncation=truncation,
                    max_length=self.max_length,
                    return_tensors="pt"
                ).to(self.device)

            try:
                # Only the premise is shortened; the claim stays whole.
                encoded = encode("only_first")
            except Exception as error:  # noqa: BLE001 - the tokenizer raises a plain Exception
                if "too short to respect the provided max_length" not in str(error):
                    raise
                # A claim too long to fit beside any premise (found preparing a
                # course: a lesson level failed on it): both sides are shortened.
                encoded = encode("longest_first")

            with torch.inference_mode():
                logits = self.model(**encoded).logits.float()

            probabilities = torch.softmax(logits, dim=-1).cpu().tolist()

            for row in probabilities:
                results.append({
                    self.labels[i]: round(p, 4) for i, p in enumerate(row)
                })

        return results

    def warm_up(self):
        """Runs every padded input length once, so no request pays for it."""

        self.load()
        torch = self._torch

        for length in range(PAD_MULTIPLE, self.max_length + 1, PAD_MULTIPLE):
            # Locked per length, so a request waits for one step at most.
            with self._use_lock:
                encoded = self.tokenizer(
                    ["warm up"] * self.batch_size,
                    ["warm up"] * self.batch_size,
                    padding="max_length",
                    max_length=length,
                    return_tensors="pt"
                ).to(self.device)

                with torch.inference_mode():
                    self.model(**encoded)
        self.warm = True


_nli = None


def get_nli():
    """The configured NLI model, or None when verification is disabled."""

    global _nli

    if not config.NLI_ENABLED:
        return None

    if _nli is None:
        _nli = NLIModel(config.NLI_MODEL_DIR, device=config.NLI_DEVICE)

    return _nli
