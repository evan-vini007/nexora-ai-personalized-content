# NEXORA judge preparation guide

AI-powered personalized learning with hallucination detection.
How to explain the project, a demo talk track, and the questions judges are
likely to ask, with short answers.

> **Draft for the compliance phase.** Every number names the file it comes
> from. `TODO(orchestrator)` marks numbers to refresh after the PS2/PS4 changes
> are integrated and measured; do not quote those until they are filled in.
> All results are on **our own test sets** (internal results): the official PS2
> benchmark and PS4 dataset were not available to us.

## How to use this guide

1. Read the 30-second pitch and the 2-minute explanation until you can say
   them in your own words.
2. Practise the demo talk track out loud once, on the real machine.
3. Read the questions. Do not memorise answers: understand the idea, then say
   it simply. If a number is not in this guide, say you have not measured it.

---

## 1. How to explain NEXORA

### The 30-second pitch

"AI tutors write answers that sound right, but students cannot tell which
sentences are true. NEXORA writes a lesson for your level and style, then
checks every factual sentence against a knowledge base before you trust it.
Each answer comes with its evidence and a reliability score, and any text can
be checked through our API. NEXORA also tracks what each learner has mastered
and recommends what to learn next, with a reason for every suggestion.
Everything runs on one computer: no ChatGPT, no cloud AI, no cost per
question, and no student data leaves the machine."

### The 2-minute explanation

**The problem.** AI models sometimes hallucinate: they say false things in a
confident voice. A student cannot easily spot the mistake. And generic
content ignores what a student already knows.

**Our solution, in four parts.**

* **Personalize**: the learner chooses level, style and interests; the local
  model writes for them.
* **Verify (PS2)**: NEXORA splits the text into small factual statements
  called claims, sets aside opinions and assumptions, checks citations, finds
  evidence in its local knowledge base, and a fact-checking model (NLI)
  decides whether the evidence supports or contradicts each claim.
* **Explain**: every claim is shown with its verdict, its evidence and a
  plain-language reason, plus one reliability score and a verdict for the
  whole text.
* **Recommend (PS4)**: from quiz and assessment results NEXORA estimates
  mastery per topic, finds gaps and prerequisites, and ranks the next
  resources, each with a reason in the learner's own numbers.

**What makes it special.** The learner's own question is checked separately
from the answer: a false statement in the question is flagged, and a correct
answer that fixes it is not punished. Missing evidence is never called false.
And everything works offline: the language model runs in Ollama on the
laptop, the fact-checker runs on the laptop, the knowledge base is on the
laptop.

### A simple analogy

"Think of NEXORA as three people working together. A teacher writes a lesson
just for you. A strict examiner underlines every fact in it and checks each
one in the library. A tutor looks at your results and says what to study
next, and why. You get the lesson, the examiner's report (confirmed, wrong,
or could not be checked) and the tutor's plan."

### The flow in one line

Question → understand it → check the question's own claims → find evidence →
write the lesson (3 levels) → split into claims → check citations → verify
each claim (NLI) → reliability score and verdict → show everything → quiz →
mastery → next recommendations.

---

## 2. Demo talk track (about 6 minutes)

**Before the judges arrive:** close heavy applications, start the server
(`.\.venv\Scripts\python.exe backend\fastapi_app.py`, or
`docker compose up --build`), open http://127.0.0.1:8000 and wait until the
sidebar says **Ready · qwen2.5:3b**. A full answer at three levels took 196 s
(Test 1 in `evaluation/fastapi_checks.md`) and 241 s alone over HTTP
(`docs/final_round.md`) on the laptop GPU; ask the first question early and
talk while it works. On a CPU-only (Docker) machine it is much slower: one
answer took 300 s with the verifier on the CPU (`docs/deployment.md`).
Load the demo learners beforehand (`python tools/make_demo_learners.py --load`).

| Step | What you do | What you say |
|---|---|---|
| 1. Normal question | Ask: *What is recursion in Java?* | "Watch the pipeline: it understands the question, finds evidence, writes the answer, then checks every claim. The chosen level comes first; the other levels are written in the background." |
| 2. Show the checking | Open **Hallucination Detection** | "Each sentence is a claim. Green: the evidence supports it. Red: the evidence contradicts it. Grey: we could not find evidence, and we say so instead of guessing. Every claim shows its source." |
| 3. A wrong idea in the question | Ask: *Java recursion is 100% guaranteed to be faster than loops and can never cause memory problems.* | "The question itself is flagged: strong certainty, an absolute claim, a number, and the knowledge base contradicts it (`evaluation/fastapi_checks.md`, Test 2). The answer's score comes only from the answer, so a good correction is not punished." |
| 4. Personalization | Click the level tabs; choose *Story-based* and an interest, ask again | "Same topic, three depths; style and interests change the framing and the examples." |
| 5. The official PS2 API | Open http://127.0.0.1:8000/docs, run `POST /api/v1/verify` with *Water boils at 50 degrees Celsius at sea level.* | "Any app can send text to be checked. This is marked fabricated with a hallucination probability of 0.999 and the evidence that says 100 °C (`evaluation/fastapi_checks.md`, Test 7). Each flagged span has a reason, a classification, its evidence and the source." |
| 6. Reliability score | Open **Reliability Score** | "The score is the expected share of correct claims, weighted by how sure the fact-checker is. It is not a promise of truth; it says how much of the answer the evidence confirms. It is a heuristic and we label it uncalibrated." |
| 7. PS4 recommendations | Open **Learning Path**, choose learner `demo-weak`; then run `POST /api/v1/recommend` in `/docs` | "Mastery per topic, the gaps, and the next resources in order. Each one has a reason with this learner's own numbers, and the factors behind its score. Prerequisites that are not ready come first." |
| 8. Adaptive plan (if time) | `GET /api/v1/students/demo-weak/adaptive-plan` in `/docs` | "Diagnostic topics where we know nothing yet, then learn, reinforce, skip or advance for each topic, in prerequisite order." TODO(orchestrator): confirm the endpoint is merged. |

**If something goes wrong:** if the model is slow, keep talking about the
pipeline, or show steps 5, 7 and 8, which do not need the language model. If
the model is not available, NEXORA says so and answers only with its curated
notes or quotes from its sources, labelled as offline. It never pretends.

---

## 3. Questions judges may ask

### A. The idea

**What problem are you solving?**
AI tutors sometimes give false information confidently, and students cannot
tell. We make every answer come with proof: each fact is checked and the
student sees which facts are confirmed. And we tell each learner what to
study next, based on what they have actually mastered.

**Who is it for?**
Students and self-learners first; teachers who want to use AI safely. Because
it runs offline, it suits schools with weak internet or strict privacy rules.

**Why not just use ChatGPT?**
It gives one answer without proof, sends the student's data to a company and
costs money at scale. NEXORA checks its own answers, shows the evidence,
adapts to the learner and runs on a local computer.

**What is new here?**
Checking the learner's question separately from the answer; claim-level
verification with evidence shown to the learner; never calling something
false without evidence; recommendations that explain themselves; all of it
offline on a normal laptop.

### B. How it works

**Which AI models do you use?**
Two local models. qwen2.5:3b (4-bit, through Ollama) writes the lessons,
answers and quizzes. A DeBERTa-v3-base NLI model
(`MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli`, trained on MNLI, FEVER and
ANLI) checks the claims (`docs/model_card.md`). The recommender uses no
neural model. No external AI API is used.

**What is NLI?**
Natural Language Inference: given a piece of evidence and a claim, the model
says whether the evidence supports the claim, contradicts it, or says nothing
about it. We use it as an automatic fact-checker.

**Where does the evidence come from?**
From the request's own source context, if given, and our local knowledge
base: curated study notes, documents the user uploads, and Simple English
Wikipedia (about 157 thousand articles; TODO(orchestrator): quote the exact
`documents` count from `GET /api/v1/health`, since `README.md` and
`docs/final_round.md` give slightly different figures). It is stored in
SQLite with full-text search (BM25).

**Do you use embeddings or semantic search?**
For **evidence**, no: retrieval is keyword-based (BM25), and the app never
claims otherwise. For **PS4**, this phase adds a content embedding layer:
each catalog resource gets a vector from TF-IDF reduced with truncated SVD
(numpy, no model download), and similarity between resources and to what
the learner is studying is one ranking signal (`backend/content_embedding.py`).
It is a content representation for recommendations, not semantic evidence
search, and not a neural embedding model.

**What is a claim?**
One small factual statement from the text, for example "Recursion uses a
stack frame for each call". Opinions, predictions, questions and
instructions are not judged as facts; they are labelled as such.

**How do you personalize?**
Level, style and interests go into the model's instructions, and the
learner's record (weak topics, missed points) shapes the next answer. After
writing, the answer is checked: too short for its level, a missing table or
code block, or a story style without a story is sent back once.

**How do recommendations work?**
Mastery per topic is a recency-weighted average of the learner's scores,
pulled towards a prior from their declared level. Candidates the learner has
not completed are filtered (prerequisites clearly not ready, easy material on
mastered topics) and ranked on mastery gap, relevance, difficulty fit,
prerequisite readiness, reinforcement, format, time, goal, popularity and
content similarity. Every item gets a reason (`docs/model_card.md`, section 3).

### C. Hallucination detection

**How do you detect a hallucination?**
For each factual claim we look for evidence. If the evidence clearly
contradicts it in both directions (evidence vs claim and claim vs evidence),
it is contradicted. If the evidence supports it, it is supported. Otherwise
it is uncertain. We never call something false without evidence.

**Uncertain versus contradicted?**
Contradicted: we found evidence that says the opposite. Uncertain: we could
not decide, for example because the knowledge base does not cover it.
Uncertain is not counted as false.

**What about fake references and citations?**
This phase adds a citation check (`backend/citations.py`): URLs, DOIs,
"(Author, Year)", "[1]" and "according to X" are found, their format is
validated, and we look for them in the source context and the knowledge
base. A malformed or contradicted citation is flagged. One that we simply
cannot find offline is "unverified", not "fabricated": we cannot search the
web, and we say so. TODO(orchestrator): add the measured citation results.

**Facts, opinions, assumptions?**
Each claim is classified as fact, assumption, opinion, inference, citation or
unverifiable (`backend/claim_kinds.py`, this phase). Only facts are judged
true or false.

**How do you check the user's question?**
Two ways. First, wording signals: strong certainty, absolute claims, numbers.
That is a screening, not a fact check, and the app says so. Second, the
statement is checked against the evidence like any other claim.

**Can it check code and maths?**
Yes. Code in an answer is compiled and run in a locked-down sandbox; maths is
solved independently with SymPy and every written step is recomputed.

**Does it fix wrong answers?**
Contradicted sentences are rewritten from the evidence, and a rewrite is
kept only if it verifies better.

### D. The reliability score

**How is it calculated?**
Each claim gets a probability of being correct from its evidence check; the
score is the expected share of correct claims. Risk: 80 and above LOW, 60 to
79 MEDIUM, below 60 HIGH; a text with a contradicted claim is never LOW
(`backend/reliability.py`).

**And the verdict?**
trustworthy (nothing contradicted, at least 80 % supported), partially
reliable (nothing contradicted, parts unconfirmed), misleading (something
contradicted), fabricated (half or more of the decided claims contradicted);
decision accept / review / reject (`backend/trust.py`). Text with nothing we
could decide is classified "unverifiable" in a separate field; the official
verdict field stays within the four official values.

**What does hallucination probability mean?**
The chance that at least one claim is false, computed from the contradicted
claims: 1 − Π(1 − p). "Water boils at 50 °C at sea level" gave 0.999
(`evaluation/fastapi_checks.md`). Unverified claims add nothing.

**Is it a calibrated probability?**
No. It is a heuristic and every report says `calibrated: false`.
TODO(orchestrator): quote the calibration measurement on internal sets if
Agent 5 produced one.

**Does a wrong question lower the answer's score?**
No. The question's risk and the answer's reliability are separate
(`evaluation/fastapi_checks.md`, Test 2).

### E. Testing and accuracy

**How do you know it works?**
Automated tests (1116 passing before this phase, `NEXORA_COMPLIANCE_AUDIT.md`;
TODO(orchestrator): current count), browser tests through the real
interface, and real-model checks. On our labelled set of 54 responses the
first independent run had precision 1.00, recall 0.875 and no false
positives; after fixes tuned on that set, recall 0.958
(`evaluation/README.md`, `evaluation/ps2_responses_v2.md`).
TODO(orchestrator): numbers after this phase.

**Are these official benchmarks?**
No. They are test sets we wrote ourselves. The official PS2 benchmark and
PS4 dataset were not given to us before the event; our evaluation tools
accept the official formats when they are supplied.

**What is your false-positive rate?**
0 on both labelled response sets (`evaluation/ps2_responses_v1.md`,
`evaluation/ps2_responses_v2.md`): no correct response was rejected.

**Did you test it in the real interface?**
Yes: 25 of 25 final-round browser scenarios and 13 of 13 real-model interface
checks through FastAPI (`docs/final_round.md`); 25 of 26 real-model API checks
(`evaluation/fastapi_checks.md`; the failure is the Gosling example below).

**How good are the recommendations?**
On 300 synthetic learners with a time split, NDCG@10 0.493 against 0.096 for
popularity and 0.073 for random (`evaluation/ps4_recommender_synthetic.md`).
Synthetic data: it shows the ranker recovers the signals it was built for, not
real learning gains. TODO(orchestrator): numbers after this phase, with the
ablation.

**Where does it fail?**
If the knowledge base does not cover a topic, claims stay uncertain. The NLI
model misses some name and date swaps: "Python was created by James Gosling
..." stayed unverifiable (`evaluation/fastapi_checks.md`, Test 7).
TODO(orchestrator): re-check after the PS2 changes.

### F. Technology

**What is your stack?**
Python: FastAPI (typed endpoints, OpenAPI at `/docs`) with our Flask app
mounted inside it; Ollama for the language model; PyTorch and Transformers
for the fact-checker; SQLite for search and all data; numpy for the content
embedding; plain JavaScript in the browser.

**Why FastAPI?**
Typed requests, validation, clear errors and free interactive documentation.
We kept the working Flask app inside it so no feature was lost.

**How fast is it?**
Verification usually takes under a second on the GPU: p95 0.98 s on 54
responses (`evaluation/ps2_responses_v2.md`); PS2 asks for under 10 s.
Recommendations: p95 52 ms in process (`evaluation/ps4_recommender_synthetic.md`);
PS4 asks for under 1 s. TODO(orchestrator): both over HTTP, and verify on the
CPU. One answer level takes a median of 47.5 s with qwen2.5:3b
(`evaluation/README.md`, 2026-12-16).

**Can it handle many users?**
Answers are written one at a time (one GPU). One learner may have at most 2
answers waiting and one network address at most 4 (`backend/config.py`).
Verification and recommendations do not wait for the language model.

**One command to start?**
`docker compose up --build`: an Ollama service that pulls the model and a
NEXORA service on port 8000 with a 4 GB memory cap (`docker-compose.yml`).
TODO(orchestrator): confirm after the test build; until then say it was
written and reviewed, and an earlier image was built and run
(`docs/deployment.md`).

### G. Privacy, safety and cost

**Is student data safe?**
Nothing is sent to an external service: the only network call goes to the
local Ollama server (`docs/security.md`, S1). Passwords are scrypt hashes,
each learner's records are private to them, Docker exposes the API only on
the machine itself, and an imported dataset can be deleted completely after
the evaluation (`docs/security.md`, S8).

**PS4 data handling?**
The anonymized export is loaded locally (`tools/ingest_learning_data.py`),
never committed, uploaded or copied into a Docker image (`.gitignore`,
`.dockerignore`), and deleted at the end with the documented procedure.

**Can AI-written code harm the computer?**
It runs in a sandbox: Python cannot read files outside its folder, start
programs or open sockets; Java is not run if it uses files, the network,
reflection or threads; every run has a time limit and a 512 MB memory limit
(`docs/security.md`, S12; tests in `tests/test_phase37_security_audit.py`).

**What does it cost?**
No cost per question and no paid API. A computer with a small GPU, or a CPU
with more patience; the models are free to use (qwen2.5:3b under the Qwen
Research License, non-commercial).

### H. Limitations and future

**Main limitations?**
It only knows what is in its knowledge base, found by keywords. The small 3B
model is slow, especially on CPU, and does not always follow style
instructions. Some name and date contradictions are missed. Citations cannot
be confirmed to exist on the web offline. PS4 results are on synthetic data.

**What next?**
Run on the official datasets; semantic evidence retrieval; more curated
notes for course topics; calibrate the scores on labelled data; a bigger
model on a bigger GPU.

**Real-world use?**
A school can run it on one server for a class, offline. Publishers could use
the checking API on their own texts.

### I. PS2 and PS4 compliance

**Which official endpoints do you implement?**
`POST /api/v1/verify` (reliability_score, hallucination_probability, verdict,
flagged_spans), `POST /api/v1/recommend` (student_id, generated_at,
recommendations with content_id, title, score and reason),
`GET /api/v1/students/{id}/mastery`, `GET /api/v1/health`, plus the adaptive
plan. Spec: `docs/openapi.yaml`. `/analyze/content` is our older checking
route; the official one is `/api/v1/verify`.

**You do not have the official datasets. How did you evaluate?**
On our own labelled sets (PS2: 24 and 54 responses, 40 held-out claims) and
300 synthetic learners for PS4, always labelled as internal. The tools take
the official file formats (PS4: `students.csv`, `content_catalog.csv`,
`assessment_scores.csv`, `engagement_logs.csv`, `topic_mastery.csv`) and
will run on them at the event. `topic_mastery.csv` is used only as a
reference, never instead of our computed mastery.

**How are the ranking weights justified?**
The starting weights are set by hand and documented with a reason each
(`backend/recommender.py`, `docs/model_card.md`). In this phase they become
the prior of a learned ranking model (`backend/ranking_model.py`): with enough
logged interactions, weights are fitted from what learners actually completed
and stay pulled towards the prior; with little data the prior is used. The
API says which model and version ranked the list. Fitting on synthetic data
would only reproduce the simulator, so we say that too. TODO(orchestrator):
ablation results.

**PS4 says at most 4 GB of RAM. Do you meet it?**
The recommender uses no neural model: 23.1 MB of process memory before this
phase (`evaluation/ps4_recommender_synthetic.md`). TODO(orchestrator): RSS
after this phase and of the full server with the NLI model on the CPU. The
Docker service is capped at 4 GB. Note: **GPU memory is not RAM**; the models
use VRAM when on the GPU, which is reported separately.

**CPU only?**
Yes. Docker runs everything on the CPU; slower, especially answer
generation. TODO(orchestrator): CPU verify latency.

---

## 4. Tips for answering judges

* **Be honest about limits.** Say "our test sets are our own" and "the small
  model is slow" before they ask.
* **Use the words claim, evidence and verdict.**
* **If you do not know, say so** and how you would find out.
* **Show, do not tell.** Open the app or `/docs`.
* **Keep answers short:** one sentence answer, one reason, one example.
* **Never claim it is always right.**

| Avoid | Say instead |
|---|---|
| "It is 100 % accurate." | "On our own test set it caught 95.8 % of false statements with no false alarms, after tuning; 87.5 % on the first run." (`evaluation/README.md`) |
| "It verifies the truth." | "It checks each claim against its knowledge base and shows the evidence." |
| "It never makes mistakes." | "When it cannot check something, it says uncertain instead of guessing." |
| "It uses AI to detect lies." | "A fact-checker model compares each claim with evidence." |
| "Official benchmark results." | "Results on our own labelled sets; the official data was not available." |
| "It uses embeddings to find evidence." | "Evidence is found by keyword search; embeddings represent course content for recommendations." |

---

## 5. Key numbers

| What | Number | Source |
|---|---|---|
| PS2 detection, 54 responses, first independent run | precision 1.00, recall 0.875, FPR 0 | `evaluation/README.md`, `evaluation/ps2_responses_v2_baseline.md` |
| PS2 detection, 54 responses, after fixes tuned on the set | precision 1.00, recall 0.958, FPR 0 | `evaluation/ps2_responses_v2.md` |
| PS2 detection, 24 responses, not used for tuning | precision 1.00, recall 0.86, FPR 0 | `evaluation/ps2_responses_v1.md` |
| PS2 after this phase | TODO(orchestrator) | `evaluation/` |
| Claims, 40 held-out, first run: supported / contradicted precision | 94 % / 100 % | `evaluation/README.md` |
| Real-model API checks | 25 of 26 passed | `evaluation/fastapi_checks.md` |
| Browser scenarios through FastAPI | 25 of 25 | `docs/final_round.md` |
| Real-model interface checks through FastAPI | 13 of 13 | `docs/final_round.md` |
| Automated tests | 1116 passing before this phase; TODO(orchestrator) now | `NEXORA_COMPLIANCE_AUDIT.md` |
| Verify latency, GPU, 54 responses | p50 0.47 s, p95 0.98 s | `evaluation/ps2_responses_v2.md` |
| Verify / recommend latency over HTTP | TODO(orchestrator) | — |
| PS4 NDCG@10, synthetic, NEXORA vs popularity vs random | 0.493 / 0.096 / 0.073 | `evaluation/ps4_recommender_synthetic.md` |
| PS4 after this phase, with ablation | TODO(orchestrator) | `evaluation/` |
| Recommender memory before this phase | 23.1 MB | `evaluation/ps4_recommender_synthetic.md` |
| Full server RAM, NLI on CPU | TODO(orchestrator) | — |
| One answer level, qwen2.5:3b | median 47.5 s (39-70 s) | `evaluation/README.md` |
| All three levels | 196 s (Test 1); 241 s alone over HTTP | `evaluation/fastapi_checks.md`, `docs/final_round.md` |
| Knowledge base | curated notes + about 157 thousand Wikipedia articles; TODO(orchestrator) exact count | `GET /api/v1/health` |
| Hardware | i5-13420H, 16 GB RAM, RTX 3050 4 GB, Windows 11 | `evaluation/README.md`, `NEXORA_COMPLIANCE_AUDIT.md` |

**Example results to quote**

* "Water boils at 50 degrees Celsius at sea level": fabricated, hallucination
  probability 0.999 (`evaluation/fastapi_checks.md`).
* "The Pacific Ocean is the smallest ocean on Earth": fabricated, 0.998
  (same file).
* "Java recursion is 100% guaranteed to be faster than loops ...": the
  question flagged HIGH risk and contradicted by evidence; the answer keeps
  its own score, 73 (same file, Test 2).

**Start:** `.\.venv\Scripts\python.exe backend\fastapi_app.py` or
`docker compose up --build`, then http://127.0.0.1:8000; API documentation at
http://127.0.0.1:8000/docs.
