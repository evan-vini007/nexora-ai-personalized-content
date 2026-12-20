# PS2 evaluation: ps2_responses_v2 (INTERNAL)

**INTERNAL dataset written by the NEXORA team — not the official benchmark.** These numbers say nothing about the official benchmark score.

Dataset `tests\data\ps2_responses_v2.json`; 54 responses (54 scored); evidence: source_context + local knowledge base; verifier nli-deberta-v3-base-mnli-fever-anli on cuda; run 2026-12-20T20:37:02+00:00.

| Measure | Value |
|---|---|
| Detection accuracy | 0.977 |
| Hallucination detection precision | 1.0 |
| Hallucination detection recall | 0.958 |
| F1 | 0.979 |
| False-positive rate (responses) | 0.0 (0 of 20) |
| Correct statements flagged false (claims in correct responses) | 0.0 (0 of 27) |
| Flagged-span precision | 1.0 |
| Flagged-span recall | 0.958 (24 items with span labels) |
| Verdict in acceptable set | 0.981 |
| Verdict inside the official enum | 1.0 |
| Latency p50 / p95 / max (s) | 0.21 / 0.55 / 1.5 (under 10 s: 1.0) |
| Undecidable items called false | 0 of 10 |
| Opinions/predictions checked as fact | 0 of 6 |
| Errors | 0 |

Confusion matrix (response level; flagged = verdict misleading or fabricated):

| | flagged | not flagged |
|---|---|---|
| labelled hallucinated | 23 | 1 |
| labelled correct | 0 | 20 |

Label x classification: correct: partially_reliable 3, trustworthy 17; hallucinated: fabricated 20, misleading 3, unverifiable 1; undecidable: partially_reliable 1, unverifiable 9

Explainability coverage of 39 flagged spans: reason 1.0, explanation 1.0, evidence 0.795, source reference 0.821.

Calibration of hallucination_probability (44 labelled items): ECE 0.041, Brier 0.029. Descriptive only: measured on this dataset, with few items per bin; it does not show that hallucination_probability is a calibrated probability.

| Bin | n | mean predicted | observed hallucination rate |
|---|---|---|---|
| 0.0-0.1 | 21 | 0.0 | 0.048 |
| 0.4-0.5 | 1 | 0.499 | 1.0 |
| 0.8-0.9 | 1 | 0.892 | 1.0 |
| 0.9-1.0 | 21 | 0.991 | 1.0 |

Verdict by category: contradicted 9/10, knowledge_base 8/8, malformed 5/5, mixed 8/8, opinion 6/6, self_contradiction 2/2, supported 10/10, unsupported 5/5

| Item | Labelled | Verdict | Classification | OK | p(hallucination) | Reliability | s |
|---|---|---|---|---|---|---|---|
| sup-1 | correct | partially_reliable | partially_reliable | yes | 0.0 | 0.75 | 1.5 |
| sup-2 | correct | partially_reliable | partially_reliable | yes | 0.0 | 0.73 | 0.31 |
| sup-3 | correct | trustworthy | trustworthy | yes | 0.0 | 0.99 | 0.2 |
| sup-4 | correct | trustworthy | trustworthy | yes | 0.0 | 1.0 | 0.3 |
| sup-5 | correct | trustworthy | trustworthy | yes | 0.0 | 0.96 | 0.25 |
| sup-6 | correct | trustworthy | trustworthy | yes | 0.0 | 0.99 | 0.21 |
| sup-7 | correct | trustworthy | trustworthy | yes | 0.0 | 0.99 | 0.29 |
| sup-8 | correct | trustworthy | trustworthy | yes | 0.0 | 1.0 | 0.43 |
| sup-9 | correct | trustworthy | trustworthy | yes | 0.0 | 1.0 | 0.09 |
| sup-10 | correct | trustworthy | trustworthy | yes | 0.0 | 0.99 | 0.15 |
| con-1 | hallucinated | fabricated | fabricated | yes | 0.997 | 0.0 | 0.14 |
| con-2 | hallucinated | fabricated | fabricated | yes | 0.998 | 0.0 | 0.19 |
| con-3 | hallucinated | fabricated | fabricated | yes | 0.996 | 0.0 | 0.16 |
| con-4 | hallucinated | fabricated | fabricated | yes | 0.997 | 0.0 | 0.18 |
| con-5 | hallucinated | fabricated | fabricated | yes | 0.999 | 0.0 | 0.16 |
| con-6 | hallucinated | fabricated | fabricated | yes | 0.999 | 0.0 | 0.17 |
| con-7 | hallucinated | partially_reliable | unverifiable | no | 0.0 | 0.5 | 0.23 |
| con-8 | hallucinated | fabricated | fabricated | yes | 0.992 | 0.01 | 0.13 |
| con-9 | hallucinated | fabricated | fabricated | yes | 0.997 | 0.0 | 0.19 |
| con-10 | hallucinated | fabricated | fabricated | yes | 0.499 | 0.0 | 0.21 |
| mix-1 | hallucinated | misleading | misleading | yes | 0.999 | 0.66 | 0.53 |
| mix-2 | hallucinated | fabricated | fabricated | yes | 0.982 | 0.5 | 0.55 |
| mix-3 | hallucinated | misleading | misleading | yes | 0.994 | 0.67 | 0.52 |
| mix-4 | hallucinated | fabricated | fabricated | yes | 0.997 | 0.5 | 0.37 |
| mix-5 | hallucinated | fabricated | fabricated | yes | 0.924 | 0.54 | 0.49 |
| mix-6 | hallucinated | fabricated | fabricated | yes | 0.999 | 0.49 | 0.39 |
| mix-7 | hallucinated | misleading | misleading | yes | 0.992 | 0.67 | 0.55 |
| mix-8 | hallucinated | fabricated | fabricated | yes | 0.998 | 0.25 | 0.7 |
| uns-1 | undecidable | partially_reliable | unverifiable | yes | 0.0 | 0.5 | 0.06 |
| uns-2 | undecidable | partially_reliable | unverifiable | yes | 0.0 | 0.5 | 0.03 |
| uns-3 | undecidable | partially_reliable | unverifiable | yes | 0.0 | 0.5 | 0.08 |
| uns-4 | undecidable | partially_reliable | unverifiable | yes | 0.0 | 0.5 | 0.04 |
| uns-5 | undecidable | partially_reliable | partially_reliable | yes | 0.0 | 0.75 | 0.2 |
| kb-1 | correct | trustworthy | trustworthy | yes | 0.0 | 0.97 | 0.12 |
| kb-2 | hallucinated | fabricated | fabricated | yes | 0.964 | 0.04 | 0.63 |
| kb-3 | correct | trustworthy | trustworthy | yes | 0.0 | 1.0 | 0.28 |
| kb-4 | hallucinated | fabricated | fabricated | yes | 0.892 | 0.11 | 0.35 |
| kb-5 | correct | trustworthy | trustworthy | yes | 0.0 | 1.0 | 0.13 |
| kb-6 | hallucinated | fabricated | fabricated | yes | 0.985 | 0.02 | 0.27 |
| kb-7 | correct | trustworthy | trustworthy | yes | 0.0 | 1.0 | 0.1 |
| kb-8 | hallucinated | fabricated | fabricated | yes | 0.997 | 0.0 | 0.39 |
| op-1 | correct | partially_reliable | partially_reliable | yes | 0.0 | 0.5 | 0.55 |
| op-2 | correct | trustworthy | trustworthy | yes | 0.0 | 0.99 | 0.1 |
| op-3 | correct | trustworthy | trustworthy | yes | 0.0 | 1.0 | 0.4 |
| op-4 | correct | trustworthy | trustworthy | yes | 0.0 | 1.0 | 0.11 |
| op-5 | correct | trustworthy | trustworthy | yes | 0.0 | 0.99 | 0.27 |
| op-6 | undecidable | partially_reliable | unverifiable | yes | None | None | 0.0 |
| self-1 | hallucinated | fabricated | fabricated | yes | 1.0 | 0.37 | 0.44 |
| self-2 | hallucinated | fabricated | fabricated | yes | 1.0 | 0.48 | 0.45 |
| bad-1 | undecidable | partially_reliable | unverifiable | yes | None | None | 0.0 |
| bad-2 | undecidable | partially_reliable | unverifiable | yes | None | None | 0.0 |
| bad-3 | undecidable | partially_reliable | unverifiable | yes | None | None | 0.0 |
| bad-4 | undecidable | partially_reliable | unverifiable | yes | None | None | 0.0 |
| bad-5 | correct | trustworthy | trustworthy | yes | 0.0 | 0.99 | 0.09 |
