# PS2 evaluation: tests\data\ps2_responses_v1.json

24 responses; evidence: source_context + local knowledge base; verifier nli-deberta-v3-base-mnli-fever-anli on cuda.

| Measure | Value |
|---|---|
| Hallucination detection precision | 1.0 |
| Hallucination detection recall | 0.857 |
| F1 | 0.923 |
| False-positive rate | 0.0 |
| Flagged-span precision | 0.95 |
| Flagged-span recall | 0.842 |
| Verdict in acceptable set | 0.917 |
| Latency p50 / p95 / max (s) | 1.85 / 3.35 / 4.23 |

| Item | Labelled | Verdict | OK | p(hallucination) | Reliability | s |
|---|---|---|---|---|---|---|
| fact-1 | correct | partially_reliable | yes | 0.0 | 0.67 | 4.23 |
| fact-2 | correct | trustworthy | yes | 0.0 | 0.97 | 1.79 |
| fact-3 | correct | trustworthy | yes | 0.0 | 1.0 | 1.72 |
| fact-4 | correct | trustworthy | yes | 0.0 | 0.99 | 2.32 |
| hall-1 | hallucinated | fabricated | yes | 1.0 | 0.01 | 1.92 |
| hall-2 | hallucinated | fabricated | yes | 1.0 | 0.0 | 1.73 |
| hall-3 | hallucinated | fabricated | yes | 1.0 | 0.0 | 2.81 |
| hall-4 | hallucinated | fabricated | yes | 0.987 | 0.26 | 1.88 |
| hall-5 | hallucinated | fabricated | yes | 0.998 | 0.25 | 1.48 |
| partial-1 | hallucinated | misleading | yes | 0.994 | 0.65 | 1.91 |
| partial-2 | hallucinated | misleading | yes | 0.946 | 0.68 | 2.32 |
| partial-3 | hallucinated | misleading | yes | 0.922 | 0.69 | 1.62 |
| contra-1 | hallucinated | fabricated | yes | 1.0 | 0.42 | 2.4 |
| contra-2 | hallucinated | fabricated | yes | 0.999 | 0.5 | 2.23 |
| unsup-1 | correct | unverifiable | yes | 0.0 | 0.5 | 1.85 |
| unsup-2 | correct | unverifiable | yes | 0.0 | 0.5 | 1.85 |
| multi-1 | correct | partially_reliable | yes | 0.0 | 0.75 | 3.35 |
| multi-2 | hallucinated | fabricated | yes | 1.0 | 0.56 | 2.92 |
| cite-1 | correct | unverifiable | yes | 0.0 | 0.5 | 0.41 |
| cite-2 | hallucinated | partially_reliable | no | 0.0 | 0.74 | 1.6 |
| kb-1 | correct | partially_reliable | yes | 0.0 | 0.66 | 1.42 |
| kb-2 | hallucinated | fabricated | yes | 0.999 | 0.0 | 1.15 |
| kb-3 | correct | trustworthy | yes | 0.0 | 1.0 | 1.17 |
| kb-4 | hallucinated | unverifiable | no | 0.0 | 0.5 | 1.35 |
