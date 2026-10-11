"""Benchmark visual explanations with the real local model.

python tools/check_visuals.py [--out results.json]

For short explanations of different kinds of concept it times
visuals.build_visual with the configured local model (Ollama), and prints
the format chosen, why, how it was built, what grounding removed and
whether it stayed within the deadline (NEXORA_VISUAL_DEADLINE, 90 s).
The explanations are written here, short and factual, so the benchmark
measures the visual step alone (not answer generation).
"""

import argparse
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "backend"))

import visuals  # noqa: E402
from llm import get_backend  # noqa: E402

CASES = [
    ("Explain inheritance in Java.", "Java inheritance",
     "## Inheritance in Java\nInheritance lets a **subclass** reuse the fields and methods of a **superclass**. "
     "A superclass Animal has the fields name and age and the method eat(). The class Dog extends Animal and adds "
     "the method bark(). The class Cat extends Animal and adds the method meow(). Dog and Cat inherit name, age "
     "and eat() from Animal, and a Dog object can be used wherever an Animal is expected."),
    ("How do Python functions work?", "Python functions",
     "A function in Python is defined with def, a name and parameters in brackets. When the function is called, "
     "the arguments are passed into the parameters. The body of the function runs its statements in order. "
     "A return statement sends a value back to the caller; without one the function returns None. For example "
     "add(a, b) takes two numbers and returns their sum."),
    ("Explain FCFS CPU scheduling with an example.", "FCFS scheduling",
     "First come first served runs processes in the order they arrive. P1 arrives first and needs 5 ms, so it "
     "runs from 0 to 5 ms. P2 needs 3 ms and runs from 5 to 8 ms. P3 needs 6 ms and runs from 8 to 14 ms. "
     "The waiting times are 0, 5 and 8 ms, so the average waiting time is about 4.3 ms."),
    ("What is normalization in DBMS?", "Normalization",
     "Normalization splits a table to remove repeated data. A table Orders with the columns order_id, "
     "customer_name, customer_city and product repeats the customer details on every order. It is split into a "
     "Customers table with customer_id, customer_name and customer_city, and an Orders table with order_id, "
     "customer_id and product. The customer_id column links the two tables."),
    ("How is memory organised for a running program?", "Process memory",
     "A running program's memory has regions. The code segment holds the program's instructions. The data "
     "segment holds global and static variables. The heap holds memory allocated at run time with malloc or "
     "new. The stack holds function calls, their parameters and local variables, and it grows and shrinks "
     "as functions are called and return."),
    ("Explain the architecture of a full-stack web application.", "Full-stack architecture",
     "A full-stack web application has layers. The frontend runs in the browser and shows the user interface. "
     "The backend runs on a server, handles requests and applies the business rules. The REST API connects the "
     "frontend to the backend with HTTP requests and JSON. The database stores the application's data."),
    ("What is a user journey in UX design?", "User journey",
     "A user journey maps the stages a user goes through. In discovery the user searches for a product and feels "
     "curious. In comparison the user reads reviews and feels unsure. At checkout the user enters payment details "
     "and feels anxious about errors. After purchase the user receives a confirmation and feels relieved."),
    ("What is the difference between TCP and UDP?", "TCP vs UDP",
     "TCP sets up a connection with a handshake, retransmits lost segments and delivers data in order. UDP sends "
     "datagrams without a connection, does not retransmit lost data and has a smaller header. Both use port "
     "numbers and both run on top of IP. Web pages use TCP; video calls often use UDP."),
    ("What is recursion?", "Recursion", "Recursion is when a function calls itself. It needs a base case."),
]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=None)
    args = parser.parse_args()
    llm = get_backend()
    print("model:", getattr(llm, "model", None), "· deadline:", visuals.config.VISUAL_DEADLINE_S, "s")
    if llm is not None:
        llm.chat([{"role": "user", "content": "Reply with OK."}], max_tokens=2)       # load the model first
    results, times = [], []
    for question, subject, answer in CASES:
        visuals._cache.clear()
        started = time.time()
        result = visuals.build_visual(answer, question, subject=subject, llm=llm)
        seconds = time.time() - started
        times.append(seconds)
        removed = (result.get("grounding") or {}).get("removed") or []
        print(f"\n{question}\n  -> {result.get('kind')} ({result.get('method')}) in {seconds:.1f} s"
              f"{'' if result.get('within_deadline') else ' OVER DEADLINE'} · reason: {result.get('reason')}"
              f"\n  removed by grounding: {removed}\n  notes: {result.get('notes')}")
        results.append({"question": question, "seconds": round(seconds, 1), **result})
    times.sort()
    print(f"\n{len(times)} visuals · median {times[len(times) // 2]:.1f} s · max {times[-1]:.1f} s · "
          f"over deadline: {sum(1 for r in results if not r.get('within_deadline'))}")
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            json.dump(results, handle, indent=1)


if __name__ == "__main__":
    main()
