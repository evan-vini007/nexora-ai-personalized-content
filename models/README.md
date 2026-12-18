# Local models

Nexora runs entirely on local models. Nothing is sent to a hosted AI service.
Model weights are not committed to the repository; this file lists what to
download and where it goes.

| Role | Model | Size | Runs in | License |
|---|---|---|---|---|
| Answer generation, question classification, claim splitting | `qwen2.5:3b` (Q4) | 1.9 GB | Ollama, GPU | Qwen Research License: research and non-commercial use only |
| Claim verification (NLI) | `MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli` | 369 MB | PyTorch, GPU (fp16) or CPU | MIT |
| Alternative answer model (evaluated, not default) | `llama3.2:3b` (Q4) | 2.0 GB | Ollama, GPU | Llama 3.2 Community License |

## Answer model (Ollama)

```
ollama pull qwen2.5:3b
```

Another Ollama model can be used without code changes:

```
set NEXORA_LLM_MODEL=llama3.2:3b
```

On a 4 GB GPU, keep to models of about 3-4B parameters at 4-bit
quantization so the model, its context and the NLI model fit in VRAM
together.

## Verification model (NLI)

Download these files from
https://huggingface.co/MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli
into `models/nli-deberta-v3-base-mnli-fever-anli/`:

```
config.json  model.safetensors  tokenizer.json  tokenizer_config.json
special_tokens_map.json  added_tokens.json  spm.model
```

It is a DeBERTa-v3-base cross-encoder trained on MultiNLI, FEVER (fact
verification) and ANLI (adversarial NLI). Given an evidence sentence and a
claim, it returns probabilities for entailment, neutral and contradiction.
Labels are read from its `config.json`.

A different NLI model with the same three labels can be used by pointing
`NEXORA_NLI_MODEL_DIR` at its folder. Verification is turned off with
`NEXORA_NLI_ENABLED=0`; claims are then reported as not verified, never as
supported.

Accuracy on Nexora's labelled claims is measured with:

```
python tools/eval_verification.py
```
