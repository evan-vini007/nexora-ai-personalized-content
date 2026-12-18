# NEXORA: one-page summary

**HackWithAMYPO 2026 · PS2 (AI hallucination detection & reliability scoring) + PS4 (AI-powered personalized content suggestion)**

## The problem
Learners need to know *what to learn next*, and AI tutors that generate the
material cannot be trusted blindly. NEXORA answers both questions in one local
system: **what should this learner learn next, can NEXORA generate it for them,
and can it show that the generated content is trustworthy?**

## The loop
**PERSONALIZE → RECOMMEND → GENERATE → VERIFY → EXPLAIN → ASSESS → ADAPT**

1. **Recommend (PS4)**: mastery per topic (0-1) from assessment history, gaps on
   a prerequisite graph, and a transparent ranking of the content catalog (nine
   signals: gap, relevance, difficulty fit, readiness, reinforcement, format,
   time, goals, popularity). Every recommendation states its reason with the
   learner's own numbers ("your Recursion mastery is 0.41 and your last score was
   40%").
2. **Generate**: a local LLM (qwen2.5:3b) explains the resource at the learner's
   level, style and interests, simpler with more examples where their quizzes
   were weak, deeper where they were strong.
3. **Verify (PS2)**: the answer is split into claims; each is checked against the
   local knowledge base (curated notes + 157k Wikipedia articles) or a given
   context by a local NLI model, with two-way contradiction checks and
   self-consistency; the result is a validation report: reliability, confidence,
   hallucination probability, verdict (trustworthy / partially reliable /
   misleading / fabricated / unverifiable), accept / review / reject, and every
   flagged sentence with its reason and evidence. Unverified is never counted as
   false.
4. **Assess**: 5-8 MCQs written from the answer's distinct facts; every key is
   checked by the NLI model and a blind re-answer before it is shown.
5. **Adapt**: the score updates mastery, which re-ranks recommendations and
   changes the next answer.

## Measured
| | Result | Data |
|---|---|---|
| PS2 hallucination detection | precision 1.00, recall 0.86, FPR 0.00; span P/R 0.95/0.84; p95 3.4 s | 24 labelled responses (ours, not official) |
| PS4 ranking | NDCG@10 0.49 vs 0.23 mastery-gap baseline, 0.07 random; P@5 0.34 vs 0.16 | 300 synthetic learners, temporal split |
| PS4 latency / memory | p95 15-52 ms; 23 MB | live path |
| Claim verifier | see `evaluation/` (held-out claims) | hand-labelled claims |

## Engineering
Flask API (`/api/v1/verify`, `/recommend`, `/students/{id}/mastery`, `/health`,
OpenAPI spec), SQLite storage, data ingestion with validation, Docker files,
497 automated tests plus 404 browser checks, evaluation harnesses ready for the
official datasets. No paid or third-party AI API; all data stays on the machine.

## Honest limits
Benchmarks are ours or synthetic until the official data is available;
recommender weights are hand-set; verification covers what the local knowledge
base covers; the Docker image is built and tested, its compose `ollama`
service is not; a 3B model limits answer and quiz
quality on some topics.
