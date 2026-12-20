# ============================================================
# NEXORA - ARCHITECTURE DIAGRAM
# ============================================================
#
#   python tools/render_architecture.py            -> docs/architecture.png
#   python tools/render_architecture.py --pdf      -> also docs/architecture.pdf
#
# Draws the submission's architecture diagram with matplotlib (already in
# the development venv; not needed by the app itself). Every box names the
# module that implements it, so the picture can be checked against the code
# (docs/architecture.md has the same structure in text). Boxes marked "*"
# are the components added in the PS2/PS4 compliance phase.

import argparse
import os

import matplotlib

matplotlib.use("Agg")                      # files only, no window
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# colours per area (colour-blind safe pairs, dark text on light fill)
UI = ("#e8eef7", "#3b5b8c")
SERVER = ("#eef2f6", "#44546a")
PS2 = ("#fdecea", "#a23b2a")
PS4 = ("#e7f4ea", "#2e7044")
GEN = ("#fff4df", "#9a6a00")
STORE = ("#f1edf7", "#5b4a87")
NEW = "#c0392b"


def box(ax, x, y, w, h, title, lines=(), colours=SERVER, new=False, title_size=10.5):
    fill, edge = colours
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.25,rounding_size=0.9",
                                linewidth=2.2 if new else 1.4, edgecolor=NEW if new else edge,
                                facecolor=fill, linestyle="--" if new else "-"))
    ax.text(x + w / 2, y + h - 1.3, title + (" *" if new else ""), ha="center", va="top",
            fontsize=title_size, fontweight="bold", color=edge)
    for i, line in enumerate(lines):
        ax.text(x + w / 2, y + h - 3.6 - i * 1.75, line, ha="center", va="top", fontsize=8.2, color="#222222")
    return (x, y, w, h)


def arrow(ax, start, end, colour="#555555", style="-|>", dashed=False, rad=0.0):
    ax.add_patch(FancyArrowPatch(start, end, arrowstyle=style, mutation_scale=13, linewidth=1.4,
                                 color=colour, linestyle="--" if dashed else "-",
                                 connectionstyle=f"arc3,rad={rad}"))


def bottom(b):
    return (b[0] + b[2] / 2, b[1])


def top(b):
    return (b[0] + b[2] / 2, b[1] + b[3])


def left(b):
    return (b[0], b[1] + b[3] / 2)


def right(b):
    return (b[0] + b[2], b[1] + b[3] / 2)


def draw():
    fig, ax = plt.subplots(figsize=(17, 12.5))
    ax.set_xlim(0, 120)
    ax.set_ylim(0, 92)
    ax.axis("off")

    ax.text(60, 90.5, "NEXORA architecture: one local server, two pipelines (PS2 verification, PS4 recommendation)",
            ha="center", va="top", fontsize=15, fontweight="bold", color="#1d2733")
    ax.text(60, 87.6, "Everything runs on one machine: no paid or cloud API, no learner data leaves it. "
            "Dashed red boxes (*) are added in the PS2/PS4 compliance phase.",
            ha="center", va="top", fontsize=9.5, color="#444444")

    # --- entry: browser and the server -------------------------------------------
    browser = box(ax, 3, 74, 22, 9, "Browser UI", ("frontend/ (vanilla JS, vendored libs)",
                                                   "pages: answers, Reliability, Learning Path"), UI)
    server = box(ax, 33, 72, 54, 12, "FastAPI server  backend/fastapi_app.py  :8000",
                 ("typed endpoints + OpenAPI at /docs (docs/openapi.yaml)",
                  "mounts the Flask app  backend/app.py  +  blueprint backend/api_v1.py",
                  "POST /api/v1/verify  POST /api/v1/recommend  GET /api/v1/health  ..."), SERVER)
    client = box(ax, 95, 74, 22, 9, "API clients", ("curl, evaluation tools,", "other apps (local)"), UI)
    arrow(ax, right(browser), left(server))
    arrow(ax, left(client), right(server))

    # --- PS2 pipeline (left column) ---------------------------------------------
    ax.text(18.5, 68.6, "PS2  hallucination detection  (trust.verify_text)", ha="center", fontsize=11,
            fontweight="bold", color=PS2[1])
    h, w, x = 6.6, 33, 2
    p1 = box(ax, x, 59.5, w, h, "1. Claim extraction", ("claims.py: sentences -> atomic claims",
                                                        "claim_kinds.py *: fact / opinion / assumption ..."), PS2)
    p2 = box(ax, x, 51.3, w, h, "2. Citation check", ("citations.py: URL, DOI, (Author, Year), [n]",
                                                      "verified / unverified / malformed"), PS2, new=True)
    p3 = box(ax, x, 43.1, w, h, "3. Evidence retrieval", ("evidence/: SQLite FTS5 (BM25) knowledge base",
                                                          "+ the request's source_context"), PS2)
    p4 = box(ax, x, 34.9, w, h, "4. NLI contradiction detection", ("nli.py: DeBERTa-v3-base MNLI/FEVER/ANLI",
                                                                    "verification.py: two-way check"), PS2)
    p5 = box(ax, x, 26.7, w, h, "5. Reliability scoring", ("reliability.py: expected share of",
                                                           "correct claims, confidence"), PS2)
    p6 = box(ax, x, 18.5, w, h, "6. Explainability report", ("trust.py: verdict, decision, flagged spans",
                                                             "evidence, source reference, explanation"), PS2)
    for a, b in ((p1, p2), (p2, p3), (p3, p4), (p4, p5), (p5, p6)):
        arrow(ax, bottom(a), top(b), PS2[1])
    arrow(ax, (42, 72), top(p1), PS2[1], rad=0.15)

    # --- PS4 pipeline (right column) --------------------------------------------
    ax.text(101.5, 68.6, "PS4  personalized recommendation  (recommender.recommend)", ha="center",
            fontsize=11, fontweight="bold", color=PS4[1])
    x4 = 85
    q1 = box(ax, x4, 59.5, w, h, "1. Data ingestion", ("ingest.py: CSV / JSON, aliases, dedup",
                                                       "migrations.py: schema version + backup *"), PS4)
    q2 = box(ax, x4, 51.3, w, h, "2. Learner store + mastery", ("learner_store.py, learner_events.py",
                                                                "mastery.py: recency-weighted, prior"), PS4)
    q3 = box(ax, x4, 43.1, w, h, "3. Content embedding", ("content_embedding.py: TF-IDF -> SVD",
                                                          "(numpy, no model download)"), PS4, new=True)
    q4 = box(ax, x4, 34.9, w, h, "4. Ranking model", ("ranking_model.py: learned weights,",
                                                      "hand-set weights as the prior"), PS4, new=True)
    q5 = box(ax, x4, 26.7, w, h, "5. Explainability reasons", ("recommender.py: reason per item",
                                                               "with the learner's own numbers"), PS4)
    q6 = box(ax, x4, 18.5, w, h, "6. Adaptive plan", ("adaptive.py: diagnostic -> gaps ->",
                                                      "sequence (learn / reinforce / advance)"), PS4, new=True)
    for a, b in ((q1, q2), (q2, q3), (q3, q4), (q4, q5), (q5, q6)):
        arrow(ax, bottom(a), top(b), PS4[1])
    arrow(ax, (78, 72), top(q1), PS4[1], rad=-0.15)

    # --- content generation (middle) --------------------------------------------
    ax.text(60, 68.6, "Content generation (the app)", ha="center", fontsize=11, fontweight="bold", color=GEN[1])
    g1 = box(ax, 43, 59.5, 34, h, "Question understanding", ("understanding.py, personalization.py",
                                                            "level, style, interests, learner record"), GEN)
    g2 = box(ax, 43, 48.5, 34, 8, "Ollama  qwen2.5:3b  (local)", ("llm/ollama_backend.py -> localhost / compose",
                                                                   "network only; answers, quizzes, lessons",
                                                                   "answering.py, prompts.py, quiz.py"), GEN)
    g3 = box(ax, 43, 37.5, 34, h, "Answer verified by PS2", ("every level's claims -> trust.report",
                                                             "self-correction, code & maths checks"), GEN)
    g4 = box(ax, 43, 26.7, 34, h, "Course preparation", ("course_prep.py: lessons written and",
                                                         "verified before a course opens"), GEN)
    arrow(ax, (60, 72), top(g1), GEN[1])
    arrow(ax, bottom(g1), top(g2), GEN[1])
    arrow(ax, bottom(g2), top(g3), GEN[1])
    arrow(ax, left(g3), right(p1), PS2[1], dashed=True, rad=-0.25)
    arrow(ax, left(q5), (77.3, 62), PS4[1], dashed=True, rad=-0.2)          # "learn this" -> generation
    arrow(ax, top(g4), bottom(g3), GEN[1], dashed=True)                     # same pipeline, ahead of time
    arrow(ax, right(g4), left(q2), PS4[1], dashed=True, rad=0.25)           # quiz / assessment results
    ax.text(80.5, 47.5, "recommended\nresource opened", fontsize=7.5, color=PS4[1], ha="center")
    ax.text(79.5, 31.5, "quiz and\nassessment\nscores", fontsize=7.5, color=PS4[1], ha="center")
    ax.text(38.8, 41.5, "claims of\nevery answer", fontsize=7.5, color=PS2[1], ha="center")

    # --- outputs -------------------------------------------------------------------
    o2 = box(ax, 2, 9.0, 33, 7, "POST /api/v1/verify", ("reliability_score, hallucination_probability,",
                                                        "verdict, flagged_spans, citations"), PS2, title_size=10)
    o4 = box(ax, 85, 9.0, 33, 7, "POST /api/v1/recommend", ("+ GET /api/v1/students/{id}/mastery",
                                                            "+ GET .../adaptive-plan"), PS4, title_size=10)
    arrow(ax, bottom(p6), top(o2), PS2[1])
    arrow(ax, bottom(q6), top(o4), PS4[1])

    # --- local storage ---------------------------------------------------------------
    st = box(ax, 40, 9.5, 40, 14, "Local storage  (data/, models/)",
             ("data/learners.db  learners, mastery, accounts, paths",
              "data/history.db  answers, quizzes",
              "data/courses.db  catalogue + prepared lessons",
              "data/index/nexora.db  evidence index (FTS5)",
              "models/nli-deberta-v3-base-mnli-fever-anli/ (read-only)"), STORE)
    arrow(ax, right(p3), (st[0], st[1] + 11), STORE[1], dashed=True, rad=0.2)
    arrow(ax, left(q2), (st[0] + st[2], st[1] + 11), STORE[1], dashed=True, rad=-0.2)

    ax.text(60, 4.2, "Deployment: docker compose up --build  ->  service 'ollama' (model pulled once into a volume) "
            "+ service 'nexora' (FastAPI :8000, bound to 127.0.0.1, 4 GB RAM cap; ./models and ./data mounted)",
            ha="center", fontsize=9, color="#333333")
    ax.text(60, 1.6, "Generated by tools/render_architecture.py; module names are the files in backend/. "
            "See docs/architecture.md.", ha="center", fontsize=8, color="#777777")
    return fig


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=os.path.join(ROOT, "docs", "architecture.png"))
    parser.add_argument("--pdf", action="store_true", help="also write the PDF next to the PNG")
    args = parser.parse_args()
    fig = draw()
    fig.savefig(args.out, dpi=130, bbox_inches="tight", facecolor="white")
    print("wrote", args.out)
    if args.pdf:
        pdf = os.path.splitext(args.out)[0] + ".pdf"
        fig.savefig(pdf, bbox_inches="tight", facecolor="white")
        print("wrote", pdf)


if __name__ == "__main__":
    main()
