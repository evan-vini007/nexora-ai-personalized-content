# PS2 evaluation: ps2_responses_v1 (INTERNAL)

**INTERNAL dataset written by the NEXORA team — not the official benchmark.** These numbers say nothing about the official benchmark score.

Dataset `tests\data\ps2_responses_v1.json`; 24 responses (24 scored); evidence: source_context + local knowledge base; verifier nli-deberta-v3-base-mnli-fever-anli on cuda; run 2026-12-20T20:37:35+00:00.

| Measure | Value |
|---|---|
| Detection accuracy | 0.958 |
| Hallucination detection precision | 1.0 |
| Hallucination detection recall | 0.929 |
| F1 | 0.963 |
| False-positive rate (responses) | 0.0 (0 of 10) |
| Correct statements flagged false (claims in correct responses) | 0.0 (0 of 20) |
| Flagged-span precision | 1.0 |
| Flagged-span recall | 0.895 (14 items with span labels) |
| Verdict in acceptable set | 0.958 |
| Verdict inside the official enum | 1.0 |
| Latency p50 / p95 / max (s) | 0.45 / 1.03 / 1.71 (under 10 s: 1.0) |
| Undecidable items called false | 0 of 0 |
| Opinions/predictions checked as fact | 0 of 0 |
| Errors | 0 |

Confusion matrix (response level; flagged = verdict misleading or fabricated):

| | flagged | not flagged |
|---|---|---|
| labelled hallucinated | 13 | 1 |
| labelled correct | 0 | 10 |

Label x classification: correct: partially_reliable 3, trustworthy 4, unverifiable 3; hallucinated: fabricated 10, misleading 3, partially_reliable 1

Explainability coverage of 35 flagged spans: reason 1.0, explanation 1.0, evidence 0.771, source reference 0.8.

Calibration of hallucination_probability (24 labelled items): ECE 0.059, Brier 0.044. Descriptive only: measured on this dataset, with few items per bin; it does not show that hallucination_probability is a calibrated probability.

| Bin | n | mean predicted | observed hallucination rate |
|---|---|---|---|
| 0.0-0.1 | 11 | 0.0 | 0.091 |
| 0.7-0.8 | 1 | 0.76 | 1.0 |
| 0.9-1.0 | 12 | 0.986 | 1.0 |

Verdict by category: citation 1/2, factual 4/4, hallucinated 5/5, knowledge_base 4/4, multiple_claims 2/2, partially_correct 3/3, self_contradictory 2/2, unsupported 2/2

| Item | Labelled | Verdict | Classification | OK | p(hallucination) | Reliability | s |
|---|---|---|---|---|---|---|---|
| fact-1 | correct | partially_reliable | partially_reliable | yes | 0.0 | 0.67 | 1.71 |
| fact-2 | correct | trustworthy | trustworthy | yes | 0.0 | 0.97 | 0.32 |
| fact-3 | correct | trustworthy | trustworthy | yes | 0.0 | 1.0 | 0.37 |
| fact-4 | correct | trustworthy | trustworthy | yes | 0.0 | 1.0 | 0.36 |
| hall-1 | hallucinated | fabricated | fabricated | yes | 1.0 | 0.01 | 0.52 |
| hall-2 | hallucinated | fabricated | fabricated | yes | 1.0 | 0.0 | 0.47 |
| hall-3 | hallucinated | fabricated | fabricated | yes | 1.0 | 0.0 | 0.62 |
| hall-4 | hallucinated | fabricated | fabricated | yes | 0.987 | 0.26 | 0.48 |
| hall-5 | hallucinated | fabricated | fabricated | yes | 0.998 | 0.5 | 0.41 |
| partial-1 | hallucinated | misleading | misleading | yes | 0.994 | 0.65 | 0.67 |
| partial-2 | hallucinated | misleading | misleading | yes | 0.937 | 0.68 | 0.48 |
| partial-3 | hallucinated | misleading | misleading | yes | 0.922 | 0.69 | 0.51 |
| contra-1 | hallucinated | fabricated | fabricated | yes | 1.0 | 0.42 | 0.52 |
| contra-2 | hallucinated | fabricated | fabricated | yes | 1.0 | 0.5 | 0.77 |
| unsup-1 | correct | partially_reliable | unverifiable | yes | 0.0 | 0.5 | 0.28 |
| unsup-2 | correct | partially_reliable | unverifiable | yes | 0.0 | 0.5 | 0.26 |
| multi-1 | correct | partially_reliable | partially_reliable | yes | 0.0 | 0.75 | 1.03 |
| multi-2 | hallucinated | fabricated | fabricated | yes | 1.0 | 0.56 | 1.0 |
| cite-1 | correct | partially_reliable | unverifiable | yes | 0.0 | 0.5 | 0.04 |
| cite-2 | hallucinated | partially_reliable | partially_reliable | no | 0.0 | 0.74 | 0.34 |
| kb-1 | correct | partially_reliable | partially_reliable | yes | 0.0 | 0.66 | 0.43 |
| kb-2 | hallucinated | fabricated | fabricated | yes | 0.999 | 0.0 | 0.11 |
| kb-3 | correct | trustworthy | trustworthy | yes | 0.0 | 1.0 | 0.29 |
| kb-4 | hallucinated | fabricated | fabricated | yes | 0.76 | 0.24 | 0.41 |
