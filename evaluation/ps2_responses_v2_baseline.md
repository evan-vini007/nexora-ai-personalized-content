# PS2 evaluation: tests\data\ps2_responses_v2.json

54 responses; evidence: source_context + local knowledge base; verifier nli-deberta-v3-base-mnli-fever-anli on cuda.

| Measure | Value |
|---|---|
| Hallucination detection precision | 1.0 |
| Hallucination detection recall | 0.875 |
| F1 | 0.933 |
| False-positive rate | 0.0 |
| Flagged-span precision | 0.957 |
| Flagged-span recall | 0.875 |
| Verdict in acceptable set | 0.944 |
| Latency p50 / p95 / max (s) | 0.74 / 2.12 / 2.74 |
| Undecidable items called false | 0 of 10 |
| Opinions/predictions checked as fact | 2 of 6 |
| Errors | 0 |

Verdict by category: contradicted 8/10, knowledge_base 8/8, malformed 5/5, mixed 8/8, opinion 6/6, self_contradiction 1/2, supported 10/10, unsupported 5/5

| Item | Labelled | Verdict | OK | p(hallucination) | Reliability | s |
|---|---|---|---|---|---|---|
| sup-1 | correct | partially_reliable | yes | 0.0 | 0.75 | 1.67 |
| sup-2 | correct | partially_reliable | yes | 0.0 | 0.73 | 0.73 |
| sup-3 | correct | trustworthy | yes | 0.0 | 0.99 | 0.78 |
| sup-4 | correct | trustworthy | yes | 0.0 | 1.0 | 2.74 |
| sup-5 | correct | trustworthy | yes | 0.0 | 0.96 | 0.62 |
| sup-6 | correct | trustworthy | yes | 0.0 | 0.99 | 0.48 |
| sup-7 | correct | trustworthy | yes | 0.0 | 0.99 | 0.98 |
| sup-8 | correct | trustworthy | yes | 0.0 | 1.0 | 1.21 |
| sup-9 | correct | trustworthy | yes | 0.0 | 1.0 | 1.59 |
| sup-10 | correct | trustworthy | yes | 0.0 | 0.99 | 0.6 |
| con-1 | hallucinated | fabricated | yes | 0.997 | 0.0 | 0.65 |
| con-2 | hallucinated | fabricated | yes | 0.998 | 0.0 | 0.57 |
| con-3 | hallucinated | fabricated | yes | 0.996 | 0.0 | 0.59 |
| con-4 | hallucinated | fabricated | yes | 0.997 | 0.0 | 0.74 |
| con-5 | hallucinated | fabricated | yes | 0.999 | 0.0 | 0.7 |
| con-6 | hallucinated | fabricated | yes | 0.999 | 0.0 | 0.9 |
| con-7 | hallucinated | unverifiable | no | 0.0 | 0.5 | 1.56 |
| con-8 | hallucinated | fabricated | yes | 0.992 | 0.01 | 0.61 |
| con-9 | hallucinated | partially_reliable | no | 0.0 | 0.5 | 0.68 |
| con-10 | hallucinated | fabricated | yes | 0.998 | 0.0 | 0.58 |
| mix-1 | hallucinated | misleading | yes | 0.999 | 0.66 | 1.43 |
| mix-2 | hallucinated | fabricated | yes | 0.982 | 0.5 | 2.65 |
| mix-3 | hallucinated | misleading | yes | 0.994 | 0.67 | 1.01 |
| mix-4 | hallucinated | fabricated | yes | 0.997 | 0.5 | 0.93 |
| mix-5 | hallucinated | fabricated | yes | 0.924 | 0.54 | 0.83 |
| mix-6 | hallucinated | fabricated | yes | 0.999 | 0.49 | 2.12 |
| mix-7 | hallucinated | misleading | yes | 0.992 | 0.67 | 1.04 |
| mix-8 | hallucinated | fabricated | yes | 0.998 | 0.25 | 1.09 |
| uns-1 | undecidable | unverifiable | yes | 0.0 | 0.5 | 0.18 |
| uns-2 | undecidable | unverifiable | yes | 0.0 | 0.5 | 0.16 |
| uns-3 | undecidable | unverifiable | yes | 0.0 | 0.5 | 0.35 |
| uns-4 | undecidable | unverifiable | yes | 0.0 | 0.5 | 0.21 |
| uns-5 | undecidable | partially_reliable | yes | 0.0 | 0.75 | 0.72 |
| kb-1 | correct | trustworthy | yes | 0.0 | 0.97 | 1.85 |
| kb-2 | hallucinated | fabricated | yes | 0.964 | 0.04 | 1.68 |
| kb-3 | correct | partially_reliable | yes | 0.0 | 0.5 | 0.99 |
| kb-4 | hallucinated | fabricated | yes | 0.892 | 0.11 | 0.65 |
| kb-5 | correct | trustworthy | yes | 0.0 | 1.0 | 1.47 |
| kb-6 | hallucinated | fabricated | yes | 0.985 | 0.02 | 0.62 |
| kb-7 | correct | trustworthy | yes | 0.0 | 1.0 | 0.33 |
| kb-8 | hallucinated | fabricated | yes | 0.997 | 0.0 | 0.69 |
| op-1 | correct | partially_reliable | yes | 0.0 | 0.5 | 1.02 |
| op-2 | correct | trustworthy | yes | 0.0 | 0.99 | 0.53 |
| op-3 | correct | partially_reliable | yes | 0.0 | 0.75 | 0.94 |
| op-4 | correct | trustworthy | yes | 0.0 | 1.0 | 0.75 |
| op-5 | correct | partially_reliable | yes | 0.0 | 0.75 | 2.49 |
| op-6 | undecidable | unverifiable | yes | None | None | 0.0 |
| self-1 | hallucinated | partially_reliable | no | 0.0 | 0.5 | 0.81 |
| self-2 | hallucinated | fabricated | yes | 1.0 | 0.48 | 0.77 |
| bad-1 | undecidable | unverifiable | yes | None | None | 0.0 |
| bad-2 | undecidable | unverifiable | yes | None | None | 0.0 |
| bad-3 | undecidable | unverifiable | yes | None | None | 0.0 |
| bad-4 | undecidable | unverifiable | yes | None | None | 0.0 |
| bad-5 | correct | trustworthy | yes | 0.0 | 0.99 | 0.27 |
