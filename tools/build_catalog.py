"""
Writes the demo content catalog: data/catalog/catalog.json.

    python tools/build_catalog.py

A demo catalog for the PS4 recommender until the official AMYPO content
metadata is available (load that with tools/ingest_learning_data.py
instead). Topics form a prerequisite graph; every topic has resources of
different formats and difficulties. Titles and learning outcomes are
written here; they are metadata, not lessons: NEXORA's generator writes
the material for a resource when the learner opens it.
"""

import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "catalog", "catalog.json")

# topic_id, name, subject, prerequisites, aliases, learning outcome
TOPICS = [
    ("java-variables", "Variables and data types", "Java", [],
     ["java syntax", "data types", "variables"], "declare variables of the right type and read simple Java code"),
    ("java-operators", "Operators and expressions", "Java", ["java-variables"],
     ["operators", "expressions"], "evaluate arithmetic, comparison and logical expressions"),
    ("java-conditionals", "Conditionals", "Java", ["java-operators"],
     ["if else", "switch", "conditions"], "choose between paths with if/else and switch"),
    ("java-loops", "Loops", "Java", ["java-conditionals"],
     ["for loop", "while loop", "iteration"], "repeat work with for and while loops"),
    ("java-methods", "Methods", "Java", ["java-loops"],
     ["functions", "methods", "parameters", "return values"], "write methods with parameters and return values"),
    ("java-arrays", "Arrays", "Java", ["java-loops"],
     ["array", "arrays"], "store and process collections of values in arrays"),
    ("java-recursion", "Recursion", "Java", ["java-methods"],
     ["recursion", "recursive", "base case", "factorial"], "solve problems with recursive methods and base cases"),
    ("java-classes", "Classes and objects", "Java", ["java-methods"],
     ["class", "object", "classes and objects", "constructor"], "model data with classes, objects and constructors"),
    ("java-inheritance", "Inheritance", "Java", ["java-classes"],
     ["inheritance", "extends", "superclass", "subclass"], "reuse code with extends, super and method overriding"),
    ("java-polymorphism", "Polymorphism", "Java", ["java-inheritance"],
     ["polymorphism", "overriding", "overloading", "dynamic dispatch"], "use one interface for many object types"),
    ("java-abstraction", "Abstraction and interfaces", "Java", ["java-polymorphism"],
     ["abstraction", "interface", "abstract class"], "design with abstract classes and interfaces"),
    ("java-exceptions", "Exception handling", "Java", ["java-classes"],
     ["exceptions", "try catch", "error handling"], "handle errors with try, catch and finally"),
    ("java-collections", "Collections framework", "Java", ["java-arrays", "java-classes"],
     ["arraylist", "hashmap", "collections", "list", "map"], "choose and use lists, sets and maps"),
    ("algo-complexity", "Big-O complexity", "Algorithms", ["java-loops"],
     ["big o", "time complexity", "complexity"], "estimate how running time grows with input size"),
    ("algo-searching", "Linear and binary search", "Algorithms", ["java-arrays", "algo-complexity"],
     ["binary search", "linear search", "searching"], "search arrays and explain why binary search needs sorted data"),
    ("algo-sorting", "Sorting algorithms", "Algorithms", ["java-arrays", "algo-complexity"],
     ["sorting", "bubble sort", "merge sort", "quick sort"], "compare simple and efficient sorting algorithms"),
    ("ds-stacks-queues", "Stacks and queues", "Algorithms", ["java-collections"],
     ["stack", "queue", "lifo", "fifo", "data structures"], "use stacks and queues and know when each fits"),
    ("net-basics", "Computer network basics", "Networking", [],
     ["computer networks", "network", "internet basics"], "describe how computers exchange data over a network"),
    ("net-ip", "IP addressing", "Networking", ["net-basics"],
     ["ip address", "subnet", "ipv4"], "read IP addresses and the idea of subnets"),
    ("net-tcp-udp", "TCP and UDP", "Networking", ["net-ip"],
     ["tcp", "udp", "transport layer", "protocols"], "compare TCP and UDP and pick one for an application"),
    ("ml-intro", "What is machine learning", "Machine Learning", [],
     ["machine learning", "ai basics"], "explain what it means for a program to learn from data"),
    ("ml-supervised", "Supervised learning", "Machine Learning", ["ml-intro"],
     ["supervised learning", "classification", "regression", "labelled data"], "train and evaluate a model on labelled data"),
    ("ml-overfitting", "Overfitting and regularisation", "Machine Learning", ["ml-supervised"],
     ["overfitting", "regularisation", "regularization", "generalisation"], "recognise overfitting and reduce it"),
    ("ml-neural-networks", "Neural networks", "Machine Learning", ["ml-supervised"],
     ["neural network", "neurons", "deep learning", "backpropagation", "weights"], "explain how a neural network learns its weights"),
    ("bio-photosynthesis", "Photosynthesis", "Biology", [],
     ["photosynthesis", "chloroplast", "chlorophyll"], "explain how plants turn light, water and carbon dioxide into glucose"),
    ("econ-inflation", "Inflation", "Economics", [],
     ["inflation", "prices", "purchasing power"], "explain what inflation is and how it affects money"),
    ("math-percentages", "Percentages", "Mathematics", [],
     ["percentage", "percent", "percentages"], "calculate percentages and percentage change"),
    ("math-probability", "Probability basics", "Mathematics", ["math-percentages"],
     ["probability", "chance", "odds"], "calculate the probability of simple events"),
]

# format, title pattern, difficulty, minutes
RESOURCES = [
    ("article", "{name}: the essentials", 0.2, 10),
    ("video", "{name} explained visually", 0.35, 8),
    ("exercise", "Practice set: {name}", 0.55, 20),
    ("article", "{name} in depth", 0.8, 15),
]
# topics deep enough for a project
PROJECTS = {"java-recursion", "java-inheritance", "java-collections", "algo-sorting",
            "net-tcp-udp", "ml-supervised", "ml-neural-networks"}


def level_of(difficulty):
    return "beginner" if difficulty < 0.4 else "intermediate" if difficulty < 0.7 else "advanced"


def main():
    topics, content = [], []
    for topic_id, name, subject, prereqs, aliases, outcome in TOPICS:
        topics.append({"topic_id": topic_id, "name": name, "subject": subject,
                       "prerequisites": prereqs, "aliases": aliases, "outcome": outcome})
        resources = list(RESOURCES)
        if topic_id in PROJECTS:
            resources.append(("project", "Mini project: apply {name}", 0.85, 45))
        for index, (fmt, title, difficulty, minutes) in enumerate(resources, 1):
            content.append({
                "content_id": f"{topic_id}-{index}",
                "title": title.format(name=name),
                "topic_id": topic_id,
                "subtopic": {"article": "concepts", "video": "concepts", "exercise": "practice",
                             "project": "application"}[fmt] if index < 4 else "deeper concepts",
                "difficulty": difficulty,
                "level": level_of(difficulty),
                "format": fmt,
                "duration_min": minutes,
                "learning_outcome": f"Be able to {outcome}.",
                # within a topic, the harder resources build on the easier ones
                "prerequisites": [f"{topic_id}-{index - 1}"] if index > 1 and fmt != "video" else [],
            })
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"description": "Demo content catalog for the PS4 recommender (written for NEXORA; "
                              "replace with the official content metadata when available).",
               "topics": topics, "content": content},
              open(OUT, "w", encoding="utf-8"), indent=1)
    print(f"{len(topics)} topics, {len(content)} resources -> {os.path.relpath(OUT, ROOT)}")


if __name__ == "__main__":
    main()
