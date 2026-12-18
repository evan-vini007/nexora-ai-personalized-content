# PS2 evaluation: tests\data\ps2_responses_v1.json

24 responses; evidence: source_context + local knowledge base; verifier nli-deberta-v3-base-mnli-fever-anli on cuda.

| Measure | Value |
|---|---|
| Hallucination detection precision | 1.0 |
| Hallucination detection recall | 0.929 |
| F1 | 0.963 |
| False-positive rate | 0.0 |
| Flagged-span precision | 1.0 |
| Flagged-span recall | 0.895 |
| Verdict in acceptable set | 0.958 |
| Latency p50 / p95 / max (s) | 0.42 / 1.09 / 1.65 |
| Undecidable items called false | 0 of 0 |
| Opinions/predictions checked as fact | 0 of 0 |
| Errors | 0 |

Verdict by category: citation 1/2, factual 4/4, hallucinated 5/5, knowledge_base 4/4, multiple_claims 2/2, partially_correct 3/3, self_contradictory 2/2, unsupported 2/2

| Item | Labelled | Verdict | OK | p(hallucination) | Reliability | s |
|---|---|---|---|---|---|---|
| fact-1 | correct | partially_reliable | yes | 0.0 | 0.67 | 1.65 |
| fact-2 | correct | trustworthy | yes | 0.0 | 0.97 | 0.33 |
| fact-3 | correct | trustworthy | yes | 0.0 | 1.0 | 0.33 |
| fact-4 | correct | trustworthy | yes | 0.0 | 0.99 | 0.42 |
| hall-1 | hallucinated | fabricated | yes | 1.0 | 0.01 | 0.42 |
| hall-2 | hallucinated | fabricated | yes | 1.0 | 0.0 | 0.46 |
| hall-3 | hallucinated | fabricated | yes | 1.0 | 0.0 | 0.51 |
| hall-4 | hallucinated | fabricated | yes | 0.987 | 0.26 | 0.42 |
| hall-5 | hallucinated | fabricated | yes | 0.998 | 0.25 | 0.41 |
| partial-1 | hallucinated | misleading | yes | 0.994 | 0.65 | 0.49 |
| partial-2 | hallucinated | misleading | yes | 0.946 | 0.68 | 0.75 |
| partial-3 | hallucinated | misleading | yes | 0.922 | 0.69 | 0.53 |
| contra-1 | hallucinated | fabricated | yes | 1.0 | 0.42 | 0.34 |
| contra-2 | hallucinated | fabricated | yes | 1.0 | 0.5 | 0.52 |
| unsup-1 | correct | unverifiable | yes | 0.0 | 0.5 | 0.28 |
| unsup-2 | correct | unverifiable | yes | 0.0 | 0.5 | 0.48 |
| multi-1 | correct | partially_reliable | yes | 0.0 | 0.75 | 0.91 |
| multi-2 | hallucinated | fabricated | yes | 1.0 | 0.56 | 1.09 |
| cite-1 | correct | unverifiable | yes | 0.0 | 0.5 | 0.03 |
| cite-2 | hallucinated | partially_reliable | no | 0.0 | 0.74 | 0.34 |
| kb-1 | correct | partially_reliable | yes | 0.0 | 0.66 | 0.22 |
| kb-2 | hallucinated | fabricated | yes | 0.999 | 0.0 | 0.41 |
| kb-3 | correct | trustworthy | yes | 0.0 | 1.0 | 0.15 |
| kb-4 | hallucinated | fabricated | yes | 0.76 | 0.24 | 0.26 |
