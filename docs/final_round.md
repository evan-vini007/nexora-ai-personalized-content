# NEXORA: final-round guide

Everything here was run on the development machine (Windows 11, RTX 3050
4 GB, 16 GB RAM, qwen2.5:3b in Ollama); each number names the tool that
produced it, so it can be re-run.

## A. Technical documentation

### Problem

AI tutors write fluent explanations, but a learner cannot tell which
sentences are true. A learner's own question can also carry a false premise
("Java recursion is 100% guaranteed to be faster than loops"), and a tutor
that simply builds on it teaches the mistake.

### Solution

NEXORA writes a personalised explanation with a **local** language model and
then checks it claim by claim against a **local** knowledge base, so every
answer arrives with its evidence and a reliability score. The learner's own
input is analysed separately, so a misleading question is flagged and
corrected without lowering the score of a correct answer.

### Architecture and data flow

```
Browser ──► uvicorn: backend/fastapi_app.py  (http://127.0.0.1:8000, API docs at /docs)
              ├─ typed endpoints (Pydantic): /health /generate /adapt /analyze/input /analyze/content
              │     validate, then run the web app's views in-process (same learner, limits, history)
              └─ everything else ──► Flask backend/app.py: pages, streamed answers, accounts, courses, ...

question
  1 understanding        local model + rules: intent, subject; a statement to check?   understanding.py
  2 input claim analysis wording signals (certainty, absolute claims, numbers, authority) hallucination.py
                         + the statement checked against evidence                       verification.py
  3 evidence             BM25 over curated notes + Simple English Wikipedia (157,758
                         articles), plus the opening of the subject's article           evidence/
  4 generation           qwen2.5:3b via Ollama, level / style / interests in the prompt;
                         unmet requirements (length, table, code, story) revised once  answering.py, prompts.py
  5 claims               sentences split into checkable claims; opinions, questions,
                         exclamations, instructions set aside                          claims.py
  6 verification         local NLI (DeBERTa-v3, MNLI/FEVER/ANLI) per claim and evidence verification.py
  7 self-correction      contradicted sentences rewritten, re-verified before use      correction.py
  8 exact checks         code compiled and run (confined), maths recomputed             code_check.py, math_check.py
  9 reliability          from the answer's own claims only                             reliability.py, trust.py
 10 three levels         beginner first (streamed), intermediate and advanced after     multilevel.py
```

### Technology

Python 3.12 · FastAPI 0.142 + uvicorn 0.54 (a2wsgi mounts the Flask 3.1 app) ·
Ollama with qwen2.5:3b · transformers + PyTorch (DeBERTa NLI) · SQLite (FTS5
search, history, learners, courses) · vanilla JavaScript frontend (marked +
DOMPurify) · reportlab (certificates). No hosted AI service, no paid service.

### Installation and running (PowerShell)

```powershell
cd D:\AI-Personalized-Content
python -m venv .venv                                   # once
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
ollama pull qwen2.5:3b                                 # once (~2 GB)
.\.venv\Scripts\python.exe backend\fastapi_app.py      # the app: http://127.0.0.1:8000
                                                       # fallback: .\.venv\Scripts\python.exe backend\app.py (port 5000)
```

The NLI model goes in `models/` and the knowledge index in `data/index/`
(see README, "Setup"). Tests: `.\.venv\Scripts\python.exe -m pytest -q`.

### API

| Method | Path | |
|---|---|---|
| GET | `/health` | model, verifier, knowledge base |
| POST | `/generate` | `{"topic": "...", "preferences": {"level", "style", "interests"}}` → answer at three levels, claims, verification, reliability, `input_claim_analysis` |
| POST | `/adapt` | as `/generate` with `"adaptation": "simpler" \| "practical" \| "story" \| "visual"` |
| POST | `/analyze/input` | `{"text": "..."}` → wording signals + evidence check of a statement |
| POST | `/analyze/content` | `{"response_text": "...", "source_context": [...]}` → verdict, flagged spans, hallucination probability |
| GET | `/docs` | Swagger, try every endpoint in the browser |

Errors: `{"status": "error", "message": "...", "errors": [...]}` with 422
(invalid request), 429 (too many answers being written for this
learner/address), 503 (model or verifier unavailable), 500. Full examples:
README, "FastAPI server".

## B. Demo workflow (about 6 minutes)

Before: start the server, open http://127.0.0.1:8000, wait for **Ready ·
qwen2.5:3b** in the sidebar (up to a minute). Answers take 1-3 minutes for the
first level on this GPU; ask the next question while explaining the last.

1. **Normal question.** Content Generator: *What is recursion in Java?*,
   Beginner, Simple. The pipeline stages light up; the answer streams in.
   **Hallucination Detection** page: each claim with its verdict and source.
   No input warning (a question makes no claim).
2. **Suspicious input.** *Java recursion is 100% guaranteed to be faster than
   loops and can never cause memory problems.* The **input analysis** card:
   strong certainty, absolute performance claim, a number, and the
   statement **contradicted** by the curated note "Recursion is not always
   faster than iteration". The answer opens "Verdict: Inaccurate" and teaches
   why. **Reliability Score** page: the answer's own score (75-85 in our
   runs), not lowered by the input's risk.
3. **Personalization.** The level tabs on the answer: beginner, intermediate
   and advanced differ in depth and length (measured 310 / 472 / 599 words in
   our last run). Choose **Story-based** + an interest (e.g. Sports &
   Fitness) and ask again: a story section, examples from that field.
4. **Hallucination detection on any text.** http://127.0.0.1:8000/docs →
   `POST /analyze/content` with *Water boils at 50 degrees Celsius at sea
   level.* → verdict *fabricated*, the sentence flagged as contradicted,
   hallucination probability 0.998. Then *Photosynthesis is the process by
   which plants use sunlight to make food from carbon dioxide and water.* →
   *trustworthy*.
5. **Reliability explained.** Reliability page: score, risk, the factors
   (evidence coverage, supported / contradicted share, exact checks), every
   flagged statement with its reason and evidence. Say what the score is:
   the share of the answer's claims the evidence supports, weighted by how
   decisive the evidence is (RELIABILITY.md), not a guarantee of truth.

If the model is unavailable, NEXORA says so and answers only from quoted
reference sources, labelled "not personalized"; it never pretends.

## C. Presentation support

**Novelty**
- Claim-level verification of every generated answer, with evidence shown,
  fully offline (local model + local NLI + local knowledge base).
- The learner's input is analysed apart from the answer: a false premise is
  flagged and corrected, and a correct correction is not penalised.
- Honest labels: wording screening is called screening; "unverifiable" is a
  verdict of its own, never counted as true or false.
- Exact checks where text checks are weak: code is compiled and run in a
  confined sandbox, maths is recomputed.

**Advantages**: private (nothing leaves the machine), no API costs, every
score traceable to claims and evidence, personalised at three levels from one
question, a full learning platform around it (courses, quizzes, progress,
certificates).

**Limitations (measured, not hidden)**
- Verification covers what the knowledge base covers: a claim it has no
  evidence for is "unverifiable". The NLI model misses some contradictions
  of names and dates: "Python was created by James Gosling in 1975" stays
  *uncertain* even though the Python article's opening (Guido van Rossum,
  1991) now reaches the verifier.
- A 3-billion-parameter model on a 4 GB GPU: 1-5 minutes for three levels;
  it follows style and interest instructions inconsistently (see
  `evaluation/personalization_checks.md`: one sample per case, large run-to-run
  variation).
- Benchmarks are our own labelled sets (no official data yet).

**Future scope**: dense (embedding) retrieval next to BM25; a larger local
model on a bigger GPU; entity-aware contradiction checks for names and
dates; more curated notes for course topics.

## D. Final quality checklist

| Item | Status | Evidence |
|---|---|---|
| Backend operational | ✅ | `pytest`: 972 passed (2026-12-18) |
| FastAPI integration | ✅ | `tests/test_phase39_fastapi.py`; all 22 browser test files pass through FastAPI (`NEXORA_TEST_SERVER=fastapi`) |
| Frontend operational | ✅ | `tools/ui_test/final_round_scenarios.py` 25/25 through FastAPI: normal question, misleading claim and its separate warning, unsupported topic, empty input, levels, styles, interests, backend down, invalid request, double-click, reliability display |
| Real-model API checks | ✅ 25/26 | `tools/check_fastapi.py` (`evaluation/fastapi_checks.md`); the failure is the Python/Gosling claim above |
| Real-model interface through FastAPI | ✅ 13/13 | `NEXORA_TEST_SERVER=fastapi python tools/ui_test/real_models.py`: streaming, claims, score on the page = saved score, an old answer opened while a new one is written, its "ready" notice, maths checks, no JavaScript errors (first answer at three levels: 466 s with the test browser running; 241 s alone over HTTP) |
| Hallucination detection accuracy | ✅ | PS2 v1 recall 0.93, v2 0.958, false-positive rate 0; verification dev 36/38, holdout 32/40 acceptable |
| Personalization measured | ✅ (with limits) | `evaluation/personalization_checks.md` |
| API documentation | ✅ | http://127.0.0.1:8000/docs |
| No critical runtime errors | ✅ | browser tests check for JavaScript errors |
| Demo instructions | ✅ | section B, each step run in the tests above |
