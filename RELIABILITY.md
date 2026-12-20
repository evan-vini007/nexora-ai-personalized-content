# How Nexora scores reliability

Nexora never scores an answer as a whole by how it sounds. It breaks the
answer into factual claims, checks each claim against evidence, and only
then combines the results. This file explains every step and number.

## 1. Claims

`backend/claims.py` splits the answer into sentences, list items and table
cells, and keeps the ones that state facts. Stories, analogies, questions,
instructions and code are set aside (each with a recorded reason), because
they make no claim that evidence could confirm or refute. So are opinions
("in my opinion", "arguably"), stated uncertainty ("perhaps", "it is still
debated"), predictions ("is expected to") and talk about the answer itself
("Sure, let's expand the answer..."): they are listed with their reason and
never counted as false.

## 2. Verdicts

`backend/verification.py` checks every claim:

1. It retrieves passages from the local knowledge base (curated notes,
   Simple English Wikipedia, documents you upload): those that share most
   of the claim's words, and the opening of the article about the claim's
   subject ("Python" for "Python was created by ..."). The opening is
   needed because a passage that contradicts a false claim lacks the
   claim's false details, so a word match alone never finds it.
2. It picks the sentences in those passages that share the most words with
   the claim.
3. A local natural-language-inference model
   (DeBERTa-v3-base trained on MNLI, FEVER and ANLI) gives, for each
   sentence, the probability that it **entails**, is **neutral** towards,
   or **contradicts** the claim.

| Verdict | Rule |
|---|---|
| Supported | entailment ≥ 0.80 |
| Likely supported | entailment ≥ 0.50 |
| Contradicted | contradiction ≥ 0.70 in **both** directions, and higher than entailment |
| Uncertain | relevant evidence found, but no clear verdict, or the evidence disagrees with itself |
| Not verified | no relevant evidence at all |

Why "both directions": NLI models sometimes report a contradiction between
two sentences that are simply about different things (a sentence about
method *overloading* "contradicting" a claim about *overriding*). Measured
on Nexora's answers, such false alarms scored 0.74–0.94 one way but only
0.01–0.24 the other way, while every real contradiction scored at least
0.93 both ways.

Only a sentence that names the claim's subject may contradict it. With
Wikipedia in the index, sentences about something else that shares the
same words (oxygen dissolved in the ocean "contradicting" a claim about
photosynthesis) otherwise produced false contradictions. One exception: a
sentence that states the same thing with another subject ("Oxygen is
released as a by-product of photosynthesis" against "Nitrogen is
released...") does contradict it; every other content word of the claim
(at least three) must be in that sentence. On the second held-out set this
raised contradiction recall from 65% to 71% with precision unchanged at
100%. Each passage
contributes at most two sentences, so one long source cannot crowd out
the others.

A sentence that joins several statements ("..., which ..., and ...")
should reach this step as separate claims. When it does not (the split was
rejected, or the text came through `POST /api/v1/verify`), it is called
contradicted only when the same evidence also contradicts one of its parts
on its own (the main clause, or a later clause of five words or more), both
ways. Otherwise it stays uncertain, with that reason. Measured on a real
answer: "the leaf converts these ingredients into glucose, which it uses for
energy, and releases oxygen into the air" was contradicted (0.79) as a whole
by a sentence about glucose in respiration, which contradicts none of its
parts (at most 0.46).

A claim without evidence is never marked supported, however plausible it
sounds.

What the scores do not cover is listed with every report (`limitations`):
claims the evidence could not decide are not counted as false, so the
hallucination probability covers only the decided claims; evidence is
limited to the local knowledge base and any source context; the scores are
estimates from the NLI model, not calibrated probabilities. Each report
also gives a `recommended_action` for its verdict.

## 3. Reliability

**Reliability is the expected share of the answer's claims that are
correct.** Each claim gets a probability of being correct:

| Verdict | Probability used | Why |
|---|---|---|
| Supported / likely supported | its entailment probability | the evidence's own strength |
| Contradicted | 1 − its contradiction probability | almost certainly wrong |
| Uncertain / not verified | 0.5 | nothing is known either way, so the claim is neither credited nor condemned |

Reliability is the average of these probabilities.

**Self-contradiction.** If two claims in the same answer contradict each
other (checked with the same two-direction NLI rule), at most one of them
can be true, so their probabilities must add up to at most 1. The claim
with weaker evidence is lowered until they do.

**Risk level.** Low at 80% or more, medium at 60% or more, high below
that. An answer with any contradicted claim is never shown as low risk.
When verification confidence is below 40% and nothing was contradicted,
the label is **insufficient evidence** instead: a low score that comes
from not knowing does not mean the answer is probably wrong.

## 4. Verification confidence

Reliability alone can mislead: an answer whose claims could not be checked
scores 50% — not because it is half wrong, but because nothing is known.
**Verification confidence** says how much of the answer the evidence could
actually decide. Each claim contributes the strength of the strongest
verdict it received (its best entailment or contradiction probability), or
0 if no evidence was found; confidence is the average.

| Confidence | Label |
|---|---|
| ≥ 70% | Well verified |
| ≥ 40% | Partially verified |
| below 40% | Insufficient evidence |

## 5. Factors

The panel shows the ratios behind the score. Each one is computed from the
verdicts, never set by hand:

| Factor | Meaning |
|---|---|
| Evidence coverage | claims with relevant evidence ÷ all claims |
| Supported claims | supported or likely supported ÷ all claims |
| Free of contradictions | claims not contradicted ÷ all claims |
| Internal consistency | claims not in a self-contradiction ÷ all claims |
| Qualified wording | claims that are either supported or avoid absolute words (always, never, 100%) ÷ all claims |
| Calculations correct | recomputed calculations that are right ÷ calculations recomputed |
| Code runs | code blocks that compiled and ran (or compiled, when there is nothing to run) ÷ code blocks checked |

The last two are empty ("no calculation to check", "no code to run") when
the answer has none.

## 5a. Exact checks: code and maths

Code and arithmetic are checked exactly instead of against text
(`backend/code_check.py`, `backend/math_check.py`,
`backend/deterministic.py`). Each check becomes a claim with method
`deterministic`, shown as **Passed / Failed exact check**:

| Check | How | Claim |
|---|---|---|
| Code | Python is parsed, Java compiled with javac, JavaScript checked with `node --check`; then run in a fresh temporary folder, no input, minimal environment, 10 s limit | "The Java code runs without errors" (or "compiles", "is valid") |
| Final result | The question's maths is solved with SymPy (equations, systems, percentages, arithmetic, derivatives, integrals); an equation answer is substituted back into the original equation | "Final result: 2x + 3 = 11 gives x = 4" |
| Written steps | Every `a = b` in the answer is recomputed exactly; for equations, each rearranged equation must keep the original solutions | a sentence containing steps gets the exact verdict instead of the evidence verdict |

An exact check counts with probability 1 (passed) or 0 (failed): it is
certain about what it checks. What it does **not** check is said in the
claim: code that ran works on that input, not on every input; a method
without a `main` compiles but is not run; code that opens files, uses the
network or processes, or reads input is not run at all.

Maths that cannot be read is reported as "not found", never as correct or
wrong. Calculus answers are judged wrong only when the answer states
plainly "the derivative is ...". Code blocks are not read as maths
(`7 / 2 = 3` is right in Java).

Without the verification model no reliability score is shown, even when
code or maths was checked; the exact checks are still listed.

## 6. Self-correction

After checking, Nexora fixes the riskiest sentences (`backend/correction.py`):

| Problem | What happens |
|---|---|
| Claim contradicted by evidence | The sentence is rewritten to agree with the evidence; the rewrite must be **supported** when checked again, otherwise the sentence is **removed** |
| Absolute wording (always, never, 100%) without support | Rewritten with qualified wording; if that fails, kept and still flagged |
| Self-contradiction | Reported (warning, consistency factor), **not rewritten**: a conflict between two claims does not say which is right |
| Merely uncertain claim | Left alone: rewriting everything the knowledge base cannot confirm would remove most of a correct answer |

A rewrite is accepted only if most of its words come from the original
sentence, the evidence or a small list of qualifiers (no new facts), it
does not comment on the answer itself, absolute wording is gone where that
was the problem, and none of its claims is contradicted when checked again.
A rewrite of a contradicted sentence must also be supported: a paraphrase
of the same error that the evidence merely cannot decide is not a
correction.

Both rules come from real answers: a false claim in a self-contradiction
was handed to the model as "evidence" and copied into a correct sentence,
and a contradicted sentence was "corrected" into a paraphrase of itself.
Only the changed sentences are re-checked; the whole answer is then checked
again for self-contradictions. If the corrected answer had more
contradicted claims than before, every edit is undone.

Table cells are flagged, not edited. Without the language model,
contradicted sentences are removed and nothing is rewritten. The answer
before correction stays available on the page, with every edit and the
reliability before and after.

## 7. Your statements

When you type a statement instead of a question ("TCP is always faster
than UDP."), or ask about one ("The Sun orbits the Earth once a year. Is
that true?", "Is it true that bats are blind?", "True or false: ..."), the
statement itself is checked against the evidence with the same method, and
the page shows the statement and its verdict next to the wording analysis
of your input.

Three things are reported, and kept apart:

| | What it is about | How it is decided | Where |
|---|---|---|---|
| Input claim risk | your own words | wording rules: strong certainty ("100% guaranteed", "can never"), absolute performance claims, numbers, appeals to authority; a screening, not a fact check | `input_claim_analysis` (risk LOW/MEDIUM/HIGH, issues) |
| Your statement's evidence check | your statement | the same NLI check as the answer's claims | `input_claim_analysis.evidence_check` |
| The answer's reliability | the generated answer | sections 1-5: its own claims only | `reliability_score`, `risk_level` |

A misleading input never lowers the answer's score: an answer that
correctly corrects "Java recursion is 100% guaranteed to be faster than
loops" is scored on what it says (tested in `tests/test_phase39_fastapi.py`
and with the real model in `tools/check_fastapi.py`).

## 8. PS2 report: exact formulas and what they are not

**The scores are heuristic. They are not statistically calibrated
probabilities.** They are built from the NLI model's probabilities and the
fixed rules and thresholds in this file; no calibration against labelled
outcomes (reliability bins, ECE, Platt or isotonic scaling) has been
applied. A hallucination probability of 0.8 does not mean that 80% of such
responses contain a false statement. Every report says so in
`methodology` (`calibrated: false`, plus the formulas below).

Only **judged** claims enter the formulas: facts and inferences (section 9).
For a judged claim *i*:

| Quantity | Formula |
|---|---|
| p_i (claim correct) | supported / likely supported → entailment; contradicted → 1 − contradiction; uncertain / not verified → 0.5; for each self-contradicting pair, p(a) + p(b) ≤ 1 by lowering the claim with weaker evidence |
| reliability_score | mean of p_i (0–1) |
| confidence_score | mean of max(entailment, contradiction) per claim, 0 when no evidence |
| factual_consistency | supported ÷ decided (decided = supported, likely supported, contradicted) |
| hallucination_probability | 1 − ∏(1 − q_j) over: each contradicted fact (q = its contradiction probability), each contradicted inference (q = 0.5 × its contradiction probability), each self-contradicting pair (q = their contradiction probability), each malformed reference (q = 0.6) |

Uncertain and unverified claims add nothing to the hallucination
probability: unverified is not false. The product assumes the events are
independent; a false claim that is both contradicted and part of a
self-contradiction is counted twice, so the value is then overstated.
`INFERENCE_WEIGHT` (0.5) and `MALFORMED_CITATION_P` (0.6) are fixed
choices, not measured values.

Audit note (2026-12-20): the formulas above are what `reliability.py` and
`trust.py` compute (checked line by line). One real bug was found and
fixed: the report read the evidence title from a field the verifier never
set, so every evidence title was null (`tests/test_phase48_ps2_bugfix.py`
fails on the earlier code). Known design choice, not changed: an
*uncertain* claim still contributes its best probability to the
verification confidence, so many near-miss uncertain claims can lift the
confidence above 0.4.

### Verdict and classification

The API contract allows four verdicts: trustworthy, partially_reliable,
misleading, fabricated. The report also carries a five-way
`classification` that adds **unverifiable** (no claims, no verifier, or
confidence below 0.4). For the contract field, unverifiable maps to
**partially_reliable** with decision **review**: the response was not
confirmed, so it is not trustworthy; nothing in it was contradicted and
unverified is not false, so it is neither misleading nor fabricated.
Callers that need the distinction read `classification`.

| Classification | Rule | verdict | decision |
|---|---|---|---|
| fabricated | ≥ 50% of decided claims contradicted | fabricated | reject |
| misleading | some claim contradicted, a self-contradiction, or a malformed reference | misleading | reject |
| unverifiable | nothing checkable, or confidence < 0.4 | partially_reliable | review |
| trustworthy | nothing contradicted, ≥ 80% supported, reliability ≥ 0.8 | trustworthy | accept |
| partially_reliable | the rest | partially_reliable | review |

## 9. Facts, inferences, assumptions, opinions, unverifiable statements

`backend/claim_kinds.py` gives every statement a kind, from explicit
wording markers only:

| Kind | Markers (examples) | Judged? |
|---|---|---|
| fact | none of the below | yes |
| inference | "therefore", "thus", "this means", "which suggests", ", so", "is likely", "must be" | yes, half weight when contradicted |
| assumption | "assume", "suppose", "if we consider", "let's say" | no: reported |
| opinion | the extractor's opinion and evaluative words, "elegant", "overrated" | no: reported |
| unverifiable | predictions ("will probably", "by 2045"), private matters ("my team", "I ..."), stated uncertainty | no: reported |

`POST /api/v1/verify` verifies only facts and inferences; the others are
listed in `statements_set_aside` and counted in `statement_kinds`, and are
never flagged. In the other pipelines (answers, content checks) the claims
get the same kinds and a non-judged claim is never counted as false or
flagged in the report.

## 10. Citations and references

`backend/citations.py` finds URLs, DOIs, (Author, Year) / (Author et al.,
Year) / "Author and Author (Year)", numeric [n] markers with a reference
list, and attributions ("according to X", "a study by X").

| Status | When | Effect |
|---|---|---|
| verified | the source is in the source context or the local knowledge base and the attached statement is supported (or nothing is attached) | none |
| unverified | not found | low-severity span; **no** effect on scores: offline, NEXORA cannot prove a source does not exist |
| malformed | a DOI that breaks the syntax (prefix "10." + 4–9 digit registrant + "/" + suffix), an impossible host name, a year after the current year, a [n] marker missing from the response's own reference list | medium span; q = 0.6; classification at least misleading |
| contradicted | the source was found and the evidence from that same source contradicts the attached statement | high span (the statement is already counted as contradicted) |

To keep false positives down: a [n] marker in a text with no reference list
at all is unverified (pasted encyclopedia text keeps its marks); "(June
2031)", "(Windows 2000)", array values "[1, 2, 3]", decimals "10.5" and
code are not citations; a well-formed but unknown DOI or URL is
unverified. Citation markers are removed from a claim before the NLI model
sees it.

## 11. Entity, date and count mismatches

The NLI model often stays neutral on "Python was created by James Gosling
in 1975" against "Python was created by Guido van Rossum and first released
in 1991". When NLI is inconclusive (support < 0.5 and no two-way
contradiction ≥ 0.7), `verification.mismatch` compares the claim with each
premise that names the claim's subject: same relation (created, released,
founded, discovered, born, died) and a different agent ("by X") or year, or
the same verb and unit with a different count. A year or agent belongs to
the nearest relation verb before it, so a release year never contradicts a
creation year; names sharing any word are the same agent; approximate
counts ("about 64 bits") are ignored. A mismatch gives CONTRADICTED with a
fixed contradiction score of 0.8 (heuristic) and
`contradiction_method: "mismatch"`. It never overrides a supported or
contradicted NLI verdict and never uses a passage about another subject.

## 12. Source credibility

Each evidence item carries `source_type` and `credibility`, a fixed prior
per kind of source (not learned):

| source_type | credibility | Why |
|---|---|---|
| request_context | 1.0 | the text the caller asked us to check against |
| curated_notes | 0.9 | reviewed for this deployment |
| encyclopedia (Simple English Wikipedia) | 0.75 | general reference, broad but unreviewed here |
| user_upload | 0.6 | whatever a user added |
| unknown | 0.5 | origin not known |

It is reported with the evidence and is **not** used in the scores: down-
weighting support by these fixed numbers would change verdicts on the
labelled sets without any measurement behind the numbers.

## 13. Flagged spans

Every flagged span has `text`, `reason`, `classification` (fact, inference
or citation), `verification_verdict` (SUPPORTED / CONTRADICTED /
UNCERTAIN), `evidence` (a list of {text, source, source_type, credibility,
...}), `source_reference`, a plain-language `explanation`, a
`recommendation` and a `confidence` (the contradiction probability for a
contradiction, 1.0 for a malformed reference, null when nothing was found).
Every claim has `classification` and `verification_verdict`.

## Measured accuracy

`python tools/eval_verification.py --set dev` and `--set holdout` run the
verifier on hand-labelled claims and report how often it is right, how many
false claims it marked as supported, and how many true claims it marked as
contradicted.
