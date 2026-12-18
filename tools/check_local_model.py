"""
Checks that the local model really answers, with the real models:

    python tools/check_local_model.py

1. questions on any topic (no rule needed) through the real pipeline:
   the local model was called, no fallback, personalization applied,
   claims verified, a reliability score and verdict produced
2. a Visual-style request draws a diagram from the answer
3. a question asked while the model is busy with another one waits
   for its turn instead of falling back (the original bug)
4. model unavailable (no server, missing model): a clear status, no
   pretend answer

Uses temporary history and learner stores.
"""

import os
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
folder = tempfile.mkdtemp(prefix="nexora-llmcheck-")
os.environ["NEXORA_HISTORY_PATH"] = os.path.join(folder, "history.db")
os.environ["NEXORA_LEARNERS_PATH"] = os.path.join(folder, "learners.db")
sys.path.insert(0, os.path.join(ROOT, "backend"))

import answering  # noqa: E402
import app as nexora  # noqa: E402
import config  # noqa: E402
from llm import get_backend  # noqa: E402
from llm.ollama_backend import OllamaBackend  # noqa: E402

QUESTIONS = [
    "Core Concepts of Java",
    "What is recursion in Java?",
    "Explain machine learning",
    "Why is TCP reliable?",
    "Compare Java and Python",
    "How does OSPF work?",                       # no rule-based template, no curated note
]
PREFS = {"level": "beginner", "style": "practical", "interests": ["Sports & Fitness"]}
PLACEHOLDER = "no built-in explanation"
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"   [{detail}]" if detail else ""), flush=True)


def run(question, prefs=PREFS):
    started = time.perf_counter()
    body = nexora.process_generation(question, dict(prefs), levels=[prefs["level"]])
    return body, time.perf_counter() - started


def main():
    llm = get_backend()
    print(f"model {config.LLM_MODEL} at {config.OLLAMA_HOST}; health: {llm.health(deep=True)}", flush=True)
    nexora.warm_up_models()

    for question in QUESTIONS:
        body, seconds = run(question)
        generator = body["generator"]
        text = body["content"]["content"]
        validation = body["reliability"]["validation"]
        print(f"\n--- {question}  ({seconds:.0f} s, {len(text.split())} words)", flush=True)
        print("   " + text[:240].replace("\n", " ") + " ...", flush=True)
        check(f"{question}: the local model wrote it", generator["backend"] == "ollama"
              and generator["model"] == llm.model and not generator.get("fallback_reason"), generator)
        check(f"{question}: no fallback text", PLACEHOLDER not in text and "reference sources" not in text)
        check(f"{question}: claims verified and scored",
              body["verification"]["available"] and body["reliability_score"] is not None
              and validation and validation["verdict"],
              f"reliability {body['reliability_score']}, verdict {validation and validation['verdict']}, "
              f"claims {validation and validation['claims_decided']}/{validation and validation['claims_total']}")
        check(f"{question}: personalized (practical style, sports interest)",
              body["content"]["style"] == "practical" and body["content"]["interests"] == ["Sports & Fitness"])

    body, _ = run("Explain how a web request travels from the browser to the server",
                  {"level": "beginner", "style": "visual", "interests": []})
    diagram = body.get("diagram") or {}
    check("visual style: a diagram drawn from the answer", diagram.get("available") is True,
          f"{diagram.get('kind')}, {len(diagram.get('nodes') or [])} boxes, {diagram.get('method')}")

    # the original bug: a second question while the model is busy
    answering.clear_cache()
    first = {}
    thread = threading.Thread(target=lambda: first.update(
        body=nexora.process_generation("Explain the history of the Roman Empire in depth",
                                       {"level": "advanced", "style": "simple", "interests": []},
                                       levels=["advanced"])))
    thread.start()
    time.sleep(3)
    started = time.perf_counter()
    # bypass the app's one-at-a-time lock: call the model directly, as a
    # quiz or another tab would, while the first generation holds it
    second = answering.answer_question("What is a hash table?", dict(PREFS), llm=get_backend())
    waited = time.perf_counter() - started
    thread.join(600)
    check("busy model: the second question waited its turn and was answered by the model",
          second["generator"]["backend"] == "ollama", f"{waited:.0f} s, {second['generator']}")
    check("busy model: the first one was not disturbed",
          first.get("body", {}).get("generator", {}).get("backend") == "ollama")

    # unavailable: no server
    answering.clear_cache()
    nowhere = OllamaBackend("http://127.0.0.1:9", config.LLM_MODEL)
    check("no server: health says service_unreachable", nowhere.health()["state"] == "service_unreachable")
    try:
        answering.answer_question("Explain the tuning of a medieval Byzantine lute", dict(PREFS), llm=nowhere)
        check("no server: a clear status instead of an answer", False)
    except answering.ModelUnavailableError as error:
        check("no server: a clear status instead of an answer", "Start Ollama" in str(error), str(error))

    # unavailable: model not installed
    missing = OllamaBackend(config.OLLAMA_HOST, "nexora-no-such-model:1b")
    state = missing.health()
    check("missing model: health says model_missing and lists what is installed",
          state["state"] == "model_missing" and state["installed"], state["installed"])
    try:
        answering.answer_question("Explain the tuning of a medieval Byzantine lute", dict(PREFS), llm=missing)
        check("missing model: a clear status instead of an answer", False)
    except answering.ModelUnavailableError as error:
        check("missing model: a clear status instead of an answer", "ollama pull" in str(error), str(error))

    print(f"\n{sum(results)}/{len(results)} passed")


if __name__ == "__main__":
    main()
