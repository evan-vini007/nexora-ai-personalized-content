# ============================================================
# NEXORA - RECOMMENDATION RANKING MODEL (PS4)
# ============================================================
#
# Where the recommender's weights come from. The recommender scores a
# resource as a weighted sum of 0-1 features (recommender.FEATURES); this
# module FITS those weights from what learners actually did, and falls
# back to the hand-set weights (recommender.WEIGHTS, the documented
# prior) when there is too little data to trust a fit.
#
# Model: logistic regression, pointwise learning-to-rank
#
#   P(useful | resource, learner, time t) = sigmoid(b + sum_k w_k * f_k)
#
#   training examples   (learner, time t, resource available at t)
#                       label 1  the learner completed it in (t, t + window],
#                                or it was shown (recommendation_log) and
#                                then completed
#                       label 0  available (or shown) and not completed
#                       Features are recomputed AS OF t (the recommender's
#                       `before`), so no later event leaks into them.
#   loss                mean log-loss + L2 (l2 / 2) * |w|^2 (b not penalised)
#   constraints         w_k >= 0 for every feature: each feature is oriented
#                       so that more means more suitable (a larger mastery
#                       gap, a better difficulty fit, ready prerequisites...).
#                       A fit that wants a negative weight is telling us the
#                       data contradicts the pedagogy (or is too noisy); the
#                       weight is held at 0 instead of making the ranker
#                       prefer, say, resources whose prerequisites are NOT
#                       ready. (fit(..., nonneg=False) shows the raw signs.)
#   optimiser           projected gradient descent with step 1/L (L the
#                       Lipschitz constant of the loss): converges, no tuning,
#                       numpy only, < 50 ms for thousands of examples
#   scale               only the direction of w matters for ranking; the fit
#                       is normalised to sum 1, like the prior
#   shrinkage           weights = a * fitted + (1 - a) * prior,
#                       a = positives / (positives + PRIOR_STRENGTH):
#                       with little evidence the prior dominates
#   too little data     fewer than MIN_POSITIVES positives or MIN_EXAMPLES
#                       examples, or a single class: no fit, the prior is used
#
# A fit is judged on a held-out 20% of the LEARNERS (not of the rows): the
# pairwise AUC of the fitted weights and of the prior on the same held-out
# examples is stored with the weights, so a fit can be seen to help or not.
#
# The fitted weights are saved as JSON (weights_path(): NEXORA_RANKING_WEIGHTS,
# else ranking_weights.json next to the learner store they were fitted on)
# only when fit_from_store(save=True) or the command line runs. The
# recommender reads them when present and valid, else uses the prior.
#
# Honesty: weights fitted on synthetic learners (tools/make_demo_learners.py)
# reproduce the simulator's assumptions; they say nothing about real
# learners. The saved file records the data source.
#
# Caution, measured (synthetic data, 300 learners, 2026-12-20): fitted on
# the behaviour before the cutoff, the weights ranked held-out learners'
# pre-cutoff completions better than the prior (AUC 0.887 vs 0.766), yet
# ranked the post-cutoff completions WORSE (NDCG@10 0.352 vs 0.516 with
# the prior): a fit learns what learners did (there: easy resources in
# their favourite subjects), which is not necessarily what helps them next.
# Hence nothing fits automatically: an operator runs --fit on real logs and
# checks the held-out numbers before keeping the file.
#
#   python backend/ranking_model.py --fit [--until ISO] [--dry-run]

import hashlib
import json
import math
import os
import random
from datetime import datetime, timedelta

import numpy as np

MODEL = "logistic-ltr"
PRIOR_MODEL = "hand-set-prior"
PRIOR_VERSION = "prior-2"          # recommender.WEIGHTS; bump when they change
MIN_EXAMPLES = 100
MIN_POSITIVES = 30
PRIOR_STRENGTH = 50                # positives at which fit and prior weigh equally
L2 = 0.01
ITERATIONS = 3000

_cache = {"key": None, "value": None}


def weights_path():
    """NEXORA_RANKING_WEIGHTS, else ranking_weights.json beside the learner store."""

    path = os.environ.get("NEXORA_RANKING_WEIGHTS")
    if path:
        return path
    import config
    return os.path.join(os.path.dirname(os.path.abspath(config.LEARNERS_PATH)), "ranking_weights.json")


# ------------------------------------------------------------
# FITTING
# ------------------------------------------------------------

def _sigmoid(z):
    return 1.0 / (1.0 + np.exp(-np.clip(z, -30, 30)))


def fit(X, y, names, l2=L2, nonneg=True, iterations=ITERATIONS):
    """
    Logistic regression by projected gradient descent.
    X: (n, k) features 0-1; y: (n,) 0/1. Returns {"coef": {name: w}, "bias"}.
    """

    X = np.asarray(X, dtype=float)
    y = np.asarray(y, dtype=float)
    n, k = X.shape
    # L = max eigenvalue of the Hessian bound X'X / 4n (+ l2); the bias is a
    # column of ones, so it is included in the bound.
    Xb = np.hstack([X, np.ones((n, 1))])
    lipschitz = np.linalg.eigvalsh(Xb.T @ Xb / (4 * n)).max() + l2
    step = 1.0 / lipschitz
    w = np.zeros(k)
    b = 0.0
    for _ in range(iterations):
        error = _sigmoid(X @ w + b) - y
        w = w - step * (X.T @ error / n + l2 * w)
        b = b - step * error.mean()
        if nonneg:
            w = np.maximum(w, 0.0)
    return {"coef": {name: float(v) for name, v in zip(names, w)}, "bias": float(b)}


def pairwise_auc(scores, y):
    """Share of (positive, negative) pairs ranked the right way (ties count half)."""

    scores = np.asarray(scores, dtype=float)
    y = np.asarray(y)
    pos, neg = scores[y == 1], scores[y == 0]
    if not len(pos) or not len(neg):
        return None
    greater = (pos[:, None] > neg[None, :]).sum()
    ties = (pos[:, None] == neg[None, :]).sum()
    return round(float((greater + 0.5 * ties) / (len(pos) * len(neg))), 4)


def _normalised(weights):
    total = sum(max(0.0, v) for v in weights.values())
    return {k: max(0.0, v) / total for k, v in weights.items()} if total > 0 else None


def fit_weights(examples, prior, l2=L2, holdout=0.2, seed=0):
    """
    examples: [{"group", "features": {name: 0-1}, "label": 0/1}] (group =
    the learner, for the held-out split). Returns {"source": "fitted" |
    "prior", "weights", ...} with the evidence behind the decision.
    """

    names = list(prior)
    positives = sum(1 for e in examples if e["label"])
    info = {"examples": len(examples), "positives": positives, "features": names}
    if len(examples) < MIN_EXAMPLES or positives < MIN_POSITIVES or positives == len(examples):
        return {**info, "source": "prior", "weights": dict(prior),
                "note": (f"too little data to fit ({len(examples)} examples, {positives} positive; "
                         f"needs {MIN_EXAMPLES} and {MIN_POSITIVES}): the hand-set prior is used")}

    groups = sorted({e["group"] for e in examples})
    random.Random(seed).shuffle(groups)
    held = set(groups[:max(1, int(len(groups) * holdout))]) if len(groups) >= 5 else set()
    train = [e for e in examples if e["group"] not in held] or examples
    test = [e for e in examples if e["group"] in held]

    def matrix(rows):
        return (np.array([[float(r["features"].get(n, 0.0)) for n in names] for r in rows]),
                np.array([1 if r["label"] else 0 for r in rows]))

    X, y = matrix(train)
    raw = fit(X, y, names, l2=l2)
    fitted = _normalised(raw["coef"])
    if fitted is None:
        return {**info, "source": "prior", "weights": dict(prior), "raw": raw,
                "note": "every fitted weight was 0 (no feature separated the classes): the prior is used"}
    share = positives / (positives + PRIOR_STRENGTH)
    blended = {n: round(share * fitted[n] + (1 - share) * prior[n], 4) for n in names}
    total = sum(blended.values())
    blended = {n: round(v / total, 4) for n, v in blended.items()}

    evaluation = {}
    if test:
        Xt, yt = matrix(test)
        for label, w in (("prior", prior), ("fitted", fitted), ("blended", blended)):
            evaluation[f"auc_{label}"] = pairwise_auc(Xt @ np.array([w[n] for n in names]), yt)
        evaluation["held_out_learners"] = len(held)
        evaluation["held_out_examples"] = len(test)
    return {**info, "source": "fitted", "weights": blended, "fitted_unshrunk": {n: round(v, 4) for n, v in
                                                                                fitted.items()},
            "raw": {"coef": {n: round(v, 4) for n, v in raw["coef"].items()}, "bias": round(raw["bias"], 4)},
            "prior_share": round(1 - share, 3), "l2": l2, **evaluation}


# ------------------------------------------------------------
# TRAINING DATA FROM THE LEARNER STORE
# ------------------------------------------------------------

def _parse(iso):
    return datetime.fromisoformat(str(iso).replace("Z", "+00:00"))


def examples_from_store(until=None, window_days=14, negatives=5, anchors_per_student=3,
                        max_students=None, seed=0):
    """
    Labelled (learner, time, resource) examples from the store's own
    interactions (see the header). `until` ignores every event at or after
    it (fit on the past, evaluate on the future).
    """

    import learner_store as store
    import recommender

    rng = random.Random(seed)
    examples = []
    window = timedelta(days=window_days)
    ids = store.student_ids()
    if max_students:
        ids = ids[:max_students]
    for sid in ids:
        events = [e for e in store.engagement(sid) if not until or e["at"] < until]
        done = sorted((e["at"], e["content_id"]) for e in events
                      if e["event_type"] == "complete" and e["content_id"])
        if not done:
            continue

        def completed_between(start, end):
            return {cid for at, cid in done if start <= at < end}

        # 1. shown, then completed (or not): the recommendation log
        with store.connect() as db:
            logs = db.execute("SELECT generated_at, items FROM recommendation_log WHERE student_id = ? "
                              "ORDER BY generated_at", (sid,)).fetchall()
        for row in logs:
            if until and row["generated_at"] >= until:
                continue
            shown = {i.get("content_id") for i in json.loads(row["items"] or "[]")}
            end = (_parse(row["generated_at"]) + window).isoformat()
            later = completed_between(row["generated_at"], end)
            for item in recommender.candidates(sid, before=row["generated_at"]):
                if item["content_id"] in shown:
                    examples.append({"group": sid, "features": item["features"],
                                     "label": int(item["content_id"] in later)})

        # 2. available at t, completed soon after t or not (no impressions needed)
        times = sorted({at for at, _ in done})[1:]          # the first completion has no history
        if len(times) > anchors_per_student:
            times = [times[round(i * (len(times) - 1) / (anchors_per_student - 1))]
                     for i in range(anchors_per_student)] if anchors_per_student > 1 else times[-1:]
        for t in times:
            end = (_parse(t) + window).isoformat()
            positive = completed_between(t, end)
            rows = recommender.candidates(sid, before=t)
            pos = [r for r in rows if r["content_id"] in positive]
            neg = [r for r in rows if r["content_id"] not in positive]
            if not pos or not neg:
                continue
            neg = rng.sample(neg, min(len(neg), negatives * len(pos)))
            examples += [{"group": sid, "features": r["features"], "label": 1} for r in pos]
            examples += [{"group": sid, "features": r["features"], "label": 0} for r in neg]
    return examples


def _data_label():
    import learner_store as store
    with store.connect() as db:
        sources = sorted({r[0] for r in db.execute("SELECT DISTINCT source FROM students")})
    return ", ".join(sources) or "none"


def fit_from_store(prior, until=None, save=False, path=None, **options):
    """Fits from the store; saves the weights (only a real fit) when asked."""

    examples = examples_from_store(until=until, **options)
    result = fit_weights(examples, prior)
    result["data"] = _data_label()
    result["until"] = until
    if result["data"] in ("synthetic", "app, synthetic", "synthetic, app"):
        result["caveat"] = ("fitted on synthetic learners: the weights reproduce the simulator's "
                            "assumptions and are not evidence about real learners")
    if save and result["source"] == "fitted":
        save_weights(result, path)
    return result


# ------------------------------------------------------------
# PERSISTENCE AND THE WEIGHTS IN USE
# ------------------------------------------------------------

def _version(weights):
    digest = hashlib.sha1(json.dumps(weights, sort_keys=True).encode()).hexdigest()[:8]
    return f"ltr-{digest}"


def save_weights(result, path=None):
    path = path or weights_path()
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    record = {"model": MODEL, "version": _version(result["weights"]),
              "fitted_at": datetime.now().astimezone().isoformat(timespec="seconds"),
              **{k: v for k, v in result.items() if k != "source"}}
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(record, handle, indent=1)
    os.replace(tmp, path)
    _cache.update(key=None, value=None)
    return record


def _valid(record, prior):
    weights = record.get("weights") if isinstance(record, dict) else None
    if not isinstance(weights, dict) or not weights:
        return None
    if set(weights) - set(prior):
        return None                      # fitted on features this version does not compute
    clean = {}
    for name in prior:
        value = weights.get(name, 0.0)   # a feature added after the fit gets no weight
        if not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            return None
        clean[name] = float(value)
    if sum(clean.values()) <= 0 or record.get("examples", 0) < MIN_EXAMPLES:
        return None
    return clean


def active_weights(prior):
    """
    (weights, ranking info) the recommender uses: the saved fit when present
    and valid, else the prior. Re-read only when the file changes.
    """

    path = weights_path()
    try:
        stamp = os.path.getmtime(path)
    except OSError:
        stamp = None
    key = (path, stamp, tuple(sorted(prior.items())))
    if _cache["key"] == key:
        return _cache["value"]
    value = (dict(prior), {"model": PRIOR_MODEL, "version": PRIOR_VERSION, "weights": "prior"})
    if stamp is not None:
        try:
            with open(path, encoding="utf-8") as handle:
                record = json.load(handle)
            weights = _valid(record, prior)
            if weights:
                value = (weights, {"model": record.get("model", MODEL),
                                   "version": record.get("version") or _version(weights),
                                   "weights": "fitted", "data": record.get("data"),
                                   "examples": record.get("examples")})
        except (OSError, ValueError):
            pass
    _cache.update(key=key, value=value)
    return value


if __name__ == "__main__":
    import argparse
    import sys

    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    parser = argparse.ArgumentParser(description="Fit the recommender's ranking weights from the learner store.")
    parser.add_argument("--fit", action="store_true")
    parser.add_argument("--until", default=None, help="use only events before this ISO time")
    parser.add_argument("--dry-run", action="store_true", help="fit and print, do not save")
    parser.add_argument("--max-students", type=int, default=None)
    args = parser.parse_args()
    if not args.fit:
        parser.error("nothing to do (use --fit)")
    import learner_store
    import recommender as rec
    learner_store.ensure_catalog()
    out = fit_from_store(rec.WEIGHTS, until=args.until, save=not args.dry_run, max_students=args.max_students)
    print(json.dumps(out, indent=1))
    if not args.dry_run and out["source"] == "fitted":
        print("saved to", weights_path())
