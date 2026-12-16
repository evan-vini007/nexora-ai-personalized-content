# PS2 evaluation: tests\data\ps2_responses_v2.json

54 responses; evidence: source_context + local knowledge base; verifier nli-deberta-v3-base-mnli-fever-anli on cuda.

| Measure | Value |
|---|---|
| Hallucination detection precision | 1.0 |
| Hallucination detection recall | 0.958 |
| F1 | 0.979 |
| False-positive rate | 0.0 |
| Flagged-span precision | 1.0 |
| Flagged-span recall | 0.958 |
| Verdict in acceptable set | 0.981 |
| Latency p50 / p95 / max (s) | 0.47 / 0.98 / 1.34 |
| Undecidable items called false | 0 of 10 |
| Opinions/predictions checked as fact | 0 of 6 |
| Errors | 0 |

Verdict by category: contradicted 9/10, knowledge_base 8/8, malformed 5/5, mixed 8/8, opinion 6/6, self_contradiction 2/2, supported 10/10, unsupported 5/5

| Item | Labelled | Verdict | OK | p(hallucination) | Reliability | s |
|---|---|---|---|---|---|---|
| sup-1 | correct | partially_reliable | yes | 0.0 | 0.75 | 1.14 |
| sup-2 | correct | partially_reliable | yes | 0.0 | 0.73 | 0.65 |
| sup-3 | correct | trustworthy | yes | 0.0 | 0.99 | 0.38 |
| sup-4 | correct | trustworthy | yes | 0.0 | 1.0 | 0.4 |
| sup-5 | correct | trustworthy | yes | 0.0 | 0.96 | 0.39 |
| sup-6 | correct | trustworthy | yes | 0.0 | 0.99 | 0.4 |
| sup-7 | correct | trustworthy | yes | 0.0 | 0.99 | 0.46 |
| sup-8 | correct | trustworthy | yes | 0.0 | 1.0 | 0.9 |
| sup-9 | correct | trustworthy | yes | 0.0 | 1.0 | 0.33 |
| sup-10 | correct | trustworthy | yes | 0.0 | 0.99 | 0.36 |
| con-1 | hallucinated | fabricated | yes | 0.997 | 0.0 | 0.31 |
| con-2 | hallucinated | fabricated | yes | 0.998 | 0.0 | 0.3 |
| con-3 | hallucinated | fabricated | yes | 0.996 | 0.0 | 0.55 |
| con-4 | hallucinated | fabricated | yes | 0.997 | 0.0 | 0.39 |
| con-5 | hallucinated | fabricated | yes | 0.999 | 0.0 | 0.4 |
| con-6 | hallucinated | fabricated | yes | 0.999 | 0.0 | 0.42 |
| con-7 | hallucinated | unverifiable | no | 0.0 | 0.5 | 0.54 |
| con-8 | hallucinated | fabricated | yes | 0.992 | 0.01 | 0.68 |
| con-9 | hallucinated | fabricated | yes | 0.997 | 0.0 | 0.85 |
| con-10 | hallucinated | fabricated | yes | 0.998 | 0.0 | 0.44 |
| mix-1 | hallucinated | misleading | yes | 0.999 | 0.66 | 1.34 |
| mix-2 | hallucinated | fabricated | yes | 0.982 | 0.5 | 0.88 |
| mix-3 | hallucinated | misleading | yes | 0.994 | 0.67 | 0.9 |
| mix-4 | hallucinated | fabricated | yes | 0.997 | 0.5 | 0.58 |
| mix-5 | hallucinated | fabricated | yes | 0.924 | 0.54 | 0.8 |
| mix-6 | hallucinated | fabricated | yes | 0.999 | 0.49 | 0.75 |
| mix-7 | hallucinated | misleading | yes | 0.992 | 0.67 | 0.61 |
| mix-8 | hallucinated | fabricated | yes | 0.998 | 0.25 | 0.82 |
| uns-1 | undecidable | unverifiable | yes | 0.0 | 0.5 | 0.12 |
| uns-2 | undecidable | unverifiable | yes | 0.0 | 0.5 | 0.09 |
| uns-3 | undecidable | unverifiable | yes | 0.0 | 0.5 | 0.25 |
| uns-4 | undecidable | unverifiable | yes | 0.0 | 0.5 | 0.08 |
| uns-5 | undecidable | partially_reliable | yes | 0.0 | 0.75 | 0.54 |
| kb-1 | correct | trustworthy | yes | 0.0 | 0.97 | 0.53 |
| kb-2 | hallucinated | fabricated | yes | 0.964 | 0.04 | 0.98 |
| kb-3 | correct | trustworthy | yes | 0.0 | 1.0 | 0.46 |
| kb-4 | hallucinated | fabricated | yes | 0.892 | 0.11 | 0.68 |
| kb-5 | correct | trustworthy | yes | 0.0 | 1.0 | 0.48 |
| kb-6 | hallucinated | fabricated | yes | 0.985 | 0.02 | 0.75 |
| kb-7 | correct | trustworthy | yes | 0.0 | 1.0 | 0.27 |
| kb-8 | hallucinated | fabricated | yes | 0.997 | 0.0 | 0.7 |
| op-1 | correct | partially_reliable | yes | 0.0 | 0.5 | 0.86 |
| op-2 | correct | trustworthy | yes | 0.0 | 0.99 | 0.29 |
| op-3 | correct | trustworthy | yes | 0.0 | 1.0 | 0.58 |
| op-4 | correct | trustworthy | yes | 0.0 | 1.0 | 0.31 |
| op-5 | correct | trustworthy | yes | 0.0 | 0.99 | 0.65 |
| op-6 | undecidable | unverifiable | yes | None | None | 0.0 |
| self-1 | hallucinated | fabricated | yes | 1.0 | 0.37 | 1.12 |
| self-2 | hallucinated | fabricated | yes | 1.0 | 0.48 | 0.93 |
| bad-1 | undecidable | unverifiable | yes | None | None | 0.0 |
| bad-2 | undecidable | unverifiable | yes | None | None | 0.0 |
| bad-3 | undecidable | unverifiable | yes | None | None | 0.0 |
| bad-4 | undecidable | unverifiable | yes | None | None | 0.0 |
| bad-5 | correct | trustworthy | yes | 0.0 | 0.99 | 0.09 |
