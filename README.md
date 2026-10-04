# Nexora

**A local AI tutor that checks its own answers.** Nexora answers
educational questions in the learner's level and style, then breaks its
answer into individual factual claims, checks each claim against a local
knowledge base, corrects or removes what the evidence contradicts, and
shows exactly which parts are supported, uncertain or wrong.

Everything runs on the local machine: no hosted AI service is used.

```
question → understanding → evidence → answer (streamed live)
         → claims → verification against evidence → self-correction
         → code run / maths recomputed → reliability → dashboard
```

## What it does

| Step | How |
|---|---|
| Understanding | Rules detect intent (definition, comparison, coding, maths, statement to fact-check, …); the local model classifies domain and difficulty |
| Evidence | Keyword search (SQLite FTS5, BM25) over curated notes, Simple English Wikipedia (157,745 articles) and documents you upload |
| Answer | Local model (`qwen2.5:3b` via Ollama), personalised by level (depth), style (framing) and interests (examples); revised once if it misses a required table, code block or length |
| Claims | The answer is split into factual claims; stories, instructions, code and sentences about the answer's own code are set aside, each with a reason |
| Verification | A local NLI model (DeBERTa-v3, trained on MNLI, FEVER and ANLI) compares each claim with evidence sentences: supported, likely supported, uncertain, contradicted or not verified |
| Self-correction | Strongly contradicted sentences are rewritten from the evidence (the rewrite must itself be supported) or removed; unsupported absolute wording is qualified |
| Code & maths | Code blocks are compiled and run in an isolated temporary folder (Python, Java, JavaScript; 10 s limit). The question's maths is solved independently with SymPy, the answer's result compared and every written step recomputed |
| Diagram (Visual style) | Each level's final answer is drawn as a flowchart (processes, algorithms) or a concept map (ideas and their parts). The local model drafts it as JSON; otherwise it is read from the answer's numbered steps, arrow chains or sections. Every box must be worded in the answer, or it is left out |
| Reliability | Expected share of correct claims, reported next to verification confidence (how much the evidence could decide). Explained in [RELIABILITY.md](RELIABILITY.md) |

Every number on the dashboard is computed from the claim verdicts. Claims
with no evidence are never shown as supported.

## The interface

A dashboard with a collapsible sidebar (an icon rail on desktop, a
drawer with a menu button on phones and tablets) and one page per
feature:

| Page | What it shows |
|---|---|
| **Question Generation** (start page) | Question box, personalization controls (level, style, interests; always visible, with *Save as default*), the live pipeline while an answer is produced, the answer (with the Visual style, its diagram: zoom, fit, full screen and a text version), and a short summary linking to the analysis pages |
| **Hallucination Detection** | The selected answer's overall finding, every claim with its verdict and evidence, code and maths checks, self-correction, and the evidence passages |
| **Reliability Score** | Gauge, verification confidence, verdict breakdown, the factors behind the score and warnings |
| **History** | Every saved question, newest first, with search, open (on any page), delete and clear-all with confirmation |
| **About** | What NEXORA is, and *This installation*: the answer model, verifier, knowledge base, code execution and saved history of the running server |

All pages show the same **selected interaction**. It is part of the URL
(`#/reliability?id=…`), so switching pages, refreshing or reopening the
browser shows the same answer. Opening a saved question shows exactly
what was produced then; nothing is regenerated.

**History** is saved by the server in `data/history.db` (SQLite), once
per completed answer, with the full analysis. The sidebar's (collapsible) recent
questions and the History page read the same data.

| Endpoint | |
|---|---|
| `GET /history?q=&limit=` | saved questions, newest first; `q` matches every word |
| `GET /history/<id>` | one saved interaction, exactly as it was returned |
| `DELETE /history/<id>` | delete one |
| `DELETE /history` with `{"confirm": true}` | delete all |

`/generate`, `/adapt` and `/generate/stream` save the finished answer
and return its `interaction_id`; a failed generation is not saved.

**Stop generating.** While an answer is produced, *Stop generating*
replaces the Generate button. It stops the work on the server, not just
the page: the local model stops writing (the request to Ollama is
closed), no further learning level starts, and verification, checks and
scoring of the unfinished level are not run. Levels that had already
finished stay saved and viewable; the others are marked as stopped, and
if none had finished nothing is saved. The page is free for a new
question at once, and nothing late from the stopped question can replace
the new one.

| Endpoint | |
|---|---|
| `POST /generate/cancel` with `{"job_id"}` | stop a running generation (the id is the first event of `/generate/stream`; closing the stream stops it too) |

## Requirements

* Windows, macOS or Linux, Python 3.12
* [Ollama](https://ollama.com) for the answer model
* Optional, for code checks: a JDK (`javac`, `java`) and Node.js
* 16 GB RAM; an NVIDIA GPU with 4 GB is enough (the answer model and the
  verifier share it). Close other heavy applications for a demo.

## Setup

```bash
python -m venv .venv
.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt   # see the file for the CUDA build of torch

ollama pull qwen2.5:3b
```

Download the verification model into
`models/nli-deberta-v3-base-mnli-fever-anli/` as described in
[models/README.md](models/README.md).

Build the evidence index (curated notes and your documents are indexed
automatically on start; Wikipedia is optional but strongly recommended):

```bash
# https://dumps.wikimedia.org/simplewiki/latest/simplewiki-latest-pages-articles.xml.bz2
python tools/build_index.py --wikipedia data/dumps/simplewiki-latest-pages-articles.xml.bz2
```

## Run

```bash
python backend/app.py
```

Open http://127.0.0.1:5000. The bottom of the sidebar shows **Loading
local models…** for up to about a minute after start, then **Ready ·
qwen2.5:3b**. Wait for "Ready" before the first question.

Settings are environment variables (see `backend/config.py`), for example
`NEXORA_LLM_MODEL=llama3.2:3b`, `NEXORA_NLI_ENABLED=0`,
`NEXORA_HISTORY_PATH=...` or `NEXORA_DEBUG=1`.

## Demo script (about 5 minutes)

The buttons under the question box fill in each of these. After each
answer, open **Hallucination Detection** and **Reliability Score** from the
sidebar; every page shows the same answer.

1. **Fact-check a claim**: *TCP is always faster than UDP.* The statement
   itself is marked contradicted, with the exact evidence sentence; the
   answer opens with a verdict.
2. **Compare TCP & UDP**: watch the pipeline steps light up as the
   backend completes them and the answer appear word by word; the
   comparison table's cells are checked one by one.
3. **Write code**: *Write binary search in Java.* The code is compiled
   (and run when it has a `main`); **Code & Maths Checks** shows valid
   syntax / compiled / ran separately, with the output.
4. **Solve an equation**: *Solve 2x + 3 = 11.* SymPy solves it
   independently; the final result and every written step are checked.
   A wrong result is flagged above the answer.
5. **Photosynthesis** with the *Story-based* style, then **Adapt
   Content** with *Advanced*: same facts, different depth and framing.
6. Open **Reliability Score**: the gauge, verification confidence,
   verdict bar, and *Why this score*. On **Hallucination Detection**,
   expand any claim's **Evidence**.
7. Open **History**, search for a question and reopen it: the saved
   answer and analysis come back without regenerating.
8. **Add your own reference document** (.md or .txt, on the
   Hallucination Detection page) and ask about it.

Answers take about 30-60 s end to end on a laptop GPU; the answer starts
appearing after a few seconds and the checks finish while it is read.

## Evaluation

Measured, not asserted: see [evaluation/README.md](evaluation/README.md).
On 40 claims written after all tuning, the verifier marked 94% of its
"supported" and 100% of its "contradicted" verdicts correctly (first run;
after a safety fix it marks no false claim as supported, at the cost of
more "uncertain" verdicts). End to end, 25 of 27 questions from the
project brief passed every automatic check with qwen2.5:3b.

```bash
pytest                                             # unit tests (no models needed)
python tools/ui_test/scenarios.py                  # the pages in headless Chrome (no models needed)
python tools/ui_test/multilevel_scenarios.py       # the three learning levels in the browser
python tools/ui_test/diagram_scenarios.py          # Visual-style diagrams in the browser
python tools/ui_test/stop_scenarios.py             # Stop generating in the browser
python tools/eval_verification.py --set holdout_v2  # verifier accuracy
python tools/eval_end_to_end.py                    # full pipeline, real models
```

## Known limitations

* Verification is only as broad as the knowledge base. Claims it cannot
  match stay **uncertain**, so reliability is often in the 60-80% range for
  correct answers; verification confidence says how much was decided.
* Evidence search is by keywords: paraphrases can be missed. The NLI
  model can be fooled by sentences about a related but different thing;
  several rules guard against this (see RELIABILITY.md), and a few false
  alarms remain.
* Running code shows it works on one input, not that it is correct.
  Methods without a `main` are compiled but not run, and code that uses
  files, the network, processes or keyboard input is not run. The run is
  isolated by a temporary folder, a minimal environment and a time limit,
  not by a container: set `NEXORA_CODE_EXECUTION=0` to keep syntax checks
  only.
* Maths is read from plain text and LaTeX; unusual notation is reported
  as "not found" rather than guessed.
* Diagrams show the answer's structure, not new facts: a box not worded in
  the answer is removed, but whether two boxes are linked in the right way
  is the model's reading of the answer and is not verified. Drafting a
  diagram adds about 15-30 s per level with the model; without it, an
  answer with no numbered steps, arrows or sections gets no diagram.
* `qwen2.5:3b` is under the Qwen Research License (non-commercial use).
