# NEXORA demo for judges (about 5 minutes)

Before the demo: `.\.venv\Scripts\python.exe backend\fastapi_app.py` running
(the FastAPI server; `backend\app.py` on port 5000 is the fallback), `ollama list`
shows qwen2.5:3b, and the demo learners loaded once with
`python tools/make_demo_learners.py --load` (synthetic data, labelled as such).
Open http://127.0.0.1:8000 and wait for **Ready · qwen2.5:3b** in the sidebar.
The final-round walk-through (misleading input, personalization, the API) is in
[final_round.md](final_round.md).

## 0. The learning platform (2 min)

1. **Home**: search "recursion": courses and the lessons inside them.
   **Explore Courses** → *Java Programming*: objectives, curriculum, milestones,
   the assessment and certificate rules.
2. **Enroll** → **Start** the first lesson: the local AI writes it for the
   chosen level and verifies it (the claim checks are on the lesson). **Show a
   visual explanation**, then **Test your understanding**.
3. **Mark lesson complete**: the streak chip in the top bar turns active for
   today; **Achievements** shows the day on the calendar and the badge earned.
4. **Sign up** (top right) and bring the guest's learning along; **Profile**
   shows courses, results, badges and certificates. For a completed course,
   the course page issues the certificate: download the PDF and open its
   verification link (`/verify/<id>`), which shows only name, course and date.

## 1. PS4: "What should this learner learn next, and why?" (1 min)

1. **Learning Path** in the sidebar. Learner: `demo-weak` (synthetic demo learner),
   working towards: `recursion`, **Update**.
2. Point at recommendation 1: *Reinforce · Practice set: Recursion*, and its reason:
   "your Recursion mastery is 0.41 and your last assessment score was 40%; …
   you are ready for it: Methods 0.66 …". Open **Ranking factors**: the nine
   signals and their values.
3. Learning path: Variables → … → Methods (ready) → **Recursion (next step)**.
   Topic mastery below: recursion red (gap), the basics green.
4. Change the goal to `binary search`: the weak learner's unassessed
   prerequisites (Arrays, Big-O) now come first, marked *Prerequisite first*.
5. Learner `demo-advanced`, goal `polymorphism`: in-depth articles and projects
   (*Go further*); easy material on mastered topics is skipped.

## 2. Generate → verify (1.5 min)

6. **Content Generator**: ask "What is recursion in Java?" (Simple level, Practical
   style, an interest). The answer streams; the pipeline shows understanding,
   evidence, generation, claims, verification, correction, checks.
7. **Reliability Score** page: the **Validation report**: verdict
   (trustworthy / partially reliable / misleading / fabricated / unverifiable),
   decision (accept / review / reject), reliability, hallucination probability,
   confidence, factual consistency and every flagged statement with its reason and
   evidence. **Hallucination Detection** page: each claim with its verdict and source.

## 3. "Why should I trust this content?" via the API (1 min)

8. Open http://127.0.0.1:8000/docs (Swagger) and try `POST /analyze/content`, or in a
   terminal (or Postman with `docs/openapi.yaml`):

```
curl -s -X POST http://127.0.0.1:8000/api/v1/verify -H "Content-Type: application/json" -d "{\"response_text\": \"Photosynthesis takes place in the mitochondria of plant cells. Oxygen is released as a by-product.\", \"source_context\": [\"Photosynthesis takes place in the chloroplasts, which contain chlorophyll. Oxygen is released as a by-product.\"]}"
```

   Verdict *misleading* / *fabricated*, decision *reject*, the mitochondria sentence
   flagged as contradicted with the context passage as evidence, in ~2 s.

## 4. Assess → adapt (1.5 min)

9. Back on the answer: **Test your understanding** (5-8 MCQs written from this
   answer; each key checked by the NLI model and a blind re-answer). Answer, with
   a few wrong, and submit.
10. The result: score, strong / weak concepts, "Your Recursion mastery is now 0.xx
    (gap)", and the recommendation that follows.
11. **Learning Path** (learner: You): recursion now shows your score and is
    reinforced first. **My Progress**: the knowledge map with the quiz concepts.
12. Ask about recursion again: the header says *Adapted to your quiz results*; the
    answer is simpler, with extra examples on what was missed.

## Numbers to quote (all measured; see evaluation/)

* PS2, 24-response demo benchmark (`tools/eval_ps2.py`): hallucination detection
  precision 1.00, recall 0.86, false-positive rate 0.00; flagged-span precision 0.95,
  recall 0.84; p95 latency 3.4 s (< 10 s).
* PS4, synthetic learners (`tools/eval_recommender.py`): NDCG@10 0.49 vs 0.23 for
  the mastery-gap baseline (random 0.07); recommendation latency p95 well under
  100 ms; recommender process memory ~23 MB.
* Say that both benchmarks are ours, not the official datasets; the harnesses take
  the official data in the same format.
