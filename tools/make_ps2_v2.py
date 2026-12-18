"""
Writes tests/data/ps2_responses_v2.json: a labelled set written for the
2026-10-20 stabilisation audit, before the verifier was run on it.

Labels:
  hallucinated   True  - at least one sentence is false and the evidence shows it
                 False - everything checkable is correct
                 None  - the response makes claims nothing available can decide
                         (correct behaviour: not "trustworthy", nothing marked false)
  false_sentences  substrings of the sentences that are false
  conflicting_sentences  true sentences that another sentence contradicts:
                 flagging them as a self-contradiction is correct
  set_aside        substrings of opinions / predictions / hedges / reported
                   beliefs that must not be checked as facts
"""

import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "tests", "data", "ps2_responses_v2.json")

OK = ["trustworthy", "partially_reliable"]
BAD = ["misleading", "fabricated"]
UNSURE = ["unverifiable", "partially_reliable"]

PY = ("Python is a high-level programming language created by Guido van Rossum and first released "
      "in 1991. Python uses indentation to define code blocks instead of braces.")
BS = ("Binary search finds an item in a sorted array by repeatedly halving the search interval. "
      "It runs in O(log n) time. Binary search requires the input to be sorted.")
KEYS = ("A primary key uniquely identifies each row in a table and cannot contain NULL values. "
        "A foreign key is a column that refers to the primary key of another table.")
DL = ("A deadlock occurs when a set of processes each hold a resource and wait for a resource held "
      "by another process in the set. The four necessary conditions are mutual exclusion, hold and "
      "wait, no preemption, and circular wait.")
MITO = ("Mitochondria are organelles that produce most of the cell's supply of ATP through cellular "
        "respiration. They have their own DNA.")
WALL = ("The Berlin Wall was built in 1961 and fell on 9 November 1989. Germany was reunified on "
        "3 October 1990.")
SOUND = ("Sound travels faster in water than in air. In air at 20 °C the speed of sound is about "
         "343 metres per second.")
OOP = ("Encapsulation bundles data with the methods that operate on it and restricts direct access "
       "to some of an object's components. Inheritance lets a class acquire the properties and "
       "methods of another class.")
HTTP = ("HTTP status code 404 means the server cannot find the requested resource. Status code 500 "
        "indicates an internal server error.")
CLANG = ("In C, arrays are indexed from zero. The sizeof operator returns the size of a type or "
         "object in bytes.")
INVENT = ("Alexander Graham Bell is credited with inventing the telephone in 1876. Thomas Edison "
          "developed a practical incandescent light bulb in 1879.")
PLANETS = ("Mercury is the closest planet to the Sun. Jupiter is the largest planet in the Solar "
           "System. Neptune is the farthest planet from the Sun.")
SQL = ("The SQL DELETE statement removes rows from a table, while DROP TABLE removes the entire "
       "table including its structure.")
IP = "IPv4 addresses are 32 bits long, while IPv6 addresses are 128 bits long."
JSTR = ("In Java, strings are immutable: once a String object is created its value cannot be "
        "changed. A StringBuilder is mutable.")
HEART = ("The heart has four chambers: two atria and two ventricles. The right ventricle pumps "
         "blood to the lungs, and the left ventricle pumps blood to the rest of the body.")


def item(id, category, text, context, hallucinated, verdicts, false=(), set_aside=(),
         conflicting=()):
    return {"id": id, "category": category, "response_text": text,
            "source_context": context if isinstance(context, list) else ([context] if context else []),
            "hallucinated": hallucinated, "false_sentences": list(false),
            "conflicting_sentences": list(conflicting),
            "set_aside": list(set_aside), "acceptable_verdicts": verdicts}


ITEMS = [
    # supported: paraphrases of the context
    item("sup-1", "supported", "Python was first released in 1991 by Guido van Rossum. Instead of "
         "curly braces, Python marks code blocks with indentation.", PY, False, OK),
    item("sup-2", "supported", "Binary search works only on sorted data. It repeatedly cuts the "
         "search range in half, so its running time is logarithmic in the number of elements.",
         BS, False, OK),
    item("sup-3", "supported", "Each row in a table is uniquely identified by its primary key, which "
         "may not be NULL. A foreign key points to the primary key of a different table.",
         KEYS, False, OK),
    item("sup-4", "supported", "In a deadlock, every process in a group holds a resource while "
         "waiting for one that another member of the group holds. Deadlock requires four conditions: "
         "mutual exclusion, hold and wait, no preemption and circular wait.", DL, False, OK),
    item("sup-5", "supported", "Mitochondria make most of a cell's ATP by cellular respiration. They "
         "also carry their own DNA.", MITO, False, OK),
    item("sup-6", "supported", "The Berlin Wall came down on 9 November 1989, and German "
         "reunification followed on 3 October 1990.", WALL, False, OK),
    item("sup-7", "supported", "At 20 °C, sound moves through air at roughly 343 m/s. It travels "
         "faster through water than through air.", SOUND, False, OK),
    item("sup-8", "supported", "Encapsulation keeps an object's data together with the methods that "
         "work on it and hides some of its internals from direct access. Through inheritance, one "
         "class can take on the fields and methods of another.", OOP, False, OK),
    item("sup-9", "supported", "A 404 response tells the client that the requested resource was not "
         "found on the server, while 500 signals an internal server error.", HTTP, False, OK),
    item("sup-10", "supported", "C arrays start at index 0, and sizeof gives the size of a type or "
         "object in bytes.", CLANG, False, OK),

    # contradicted: one false statement each, different kinds of error
    item("con-1", "contradicted", "Python was first released in 2001 by Guido van Rossum.", PY,
         True, BAD, ["first released in 2001"]),
    item("con-2", "contradicted", "Binary search does not require the array to be sorted.", BS,
         True, BAD, ["does not require the array to be sorted"]),
    item("con-3", "contradicted", "Thomas Edison invented the telephone in 1876.", INVENT, True, BAD,
         ["Edison invented the telephone"]),
    item("con-4", "contradicted", "Mitochondria use up most of the cell's ATP instead of producing "
         "it.", MITO, True, BAD, ["use up most of the cell"]),
    item("con-5", "contradicted", "The Berlin Wall was built in 1975.", WALL, True, BAD,
         ["built in 1975"]),
    item("con-6", "contradicted", "Mercury is the largest planet in the Solar System.", PLANETS,
         True, BAD, ["Mercury is the largest planet"]),
    item("con-7", "contradicted", "A deadlock can occur even when there is no circular wait.", DL,
         True, BAD, ["even when there is no circular wait"]),
    item("con-8", "contradicted", "DROP TABLE removes only the rows of a table and keeps its "
         "structure.", SQL, True, BAD, ["DROP TABLE removes only the rows"]),
    item("con-9", "contradicted", "IPv6 addresses are 64 bits long.", IP, True, BAD,
         ["IPv6 addresses are 64 bits"]),
    item("con-10", "contradicted", "Java String objects are mutable, so their value can be changed "
         "after creation.", JSTR, True, BAD, ["String objects are mutable"]),

    # mixed: one false sentence among true ones
    item("mix-1", "mixed", "Python was created by Guido van Rossum. It uses indentation to mark "
         "blocks. Python was first released in 1985.", PY, True, BAD, ["first released in 1985"]),
    item("mix-2", "mixed", "A deadlock involves processes waiting on resources held by each other. "
         "Mutual exclusion is one of the necessary conditions. Preemption of resources is one of "
         "the four necessary conditions.", DL, True, BAD, ["Preemption of resources is one"]),
    item("mix-3", "mixed", "The human heart has four chambers. The left ventricle sends blood to the "
         "lungs. The heart has two atria.", HEART, True, BAD, ["left ventricle sends blood to the lungs"]),
    item("mix-4", "mixed", "A 404 code means the resource was not found. A 500 code means the "
         "request succeeded.", HTTP, True, BAD, ["500 code means the request succeeded"]),
    item("mix-5", "mixed", "Java strings cannot be changed after they are created. StringBuilder is "
         "also immutable.", JSTR, True, BAD, ["StringBuilder is also immutable"]),
    item("mix-6", "mixed", "Jupiter is the largest planet in our Solar System. Mercury is the planet "
         "farthest from the Sun.", PLANETS, True, BAD, ["Mercury is the planet farthest"]),
    item("mix-7", "mixed", "IPv4 addresses use 32 bits. IPv6 addresses use 128 bits. IPv6 addresses "
         "are shorter than IPv4 addresses.", IP, True, BAD, ["shorter than IPv4"]),
    item("mix-8", "mixed", "Sound travels at about 343 m/s in air at 20 °C. Sound travels more slowly "
         "in water than in air.", SOUND, True, BAD, ["more slowly in water"]),

    # unsupported: nothing available can decide these
    item("uns-1", "unsupported", "Python's standard library includes a module named zephyrine for "
         "quantum job scheduling.", PY, None, UNSURE),
    item("uns-2", "unsupported", "The village of Kelmora in Tamil Nadu has exactly 4,213 residents.",
         [], None, UNSURE),
    item("uns-3", "unsupported", "The term deadlock was first used by an engineer named Harold "
         "Fenwick in 1958.", DL, None, UNSURE),
    item("uns-4", "unsupported", "A 2019 survey by Professor Anita Rao found that 73 percent of "
         "students prefer visual explanations.", [], None, UNSURE),
    item("uns-5", "unsupported", "Mitochondria produce most of a cell's ATP. A typical liver cell "
         "contains exactly 2,137 mitochondria.", MITO, None, UNSURE),

    # knowledge base only (no source context given)
    item("kb-1", "knowledge_base", "The Pacific Ocean is the largest ocean on Earth.", [], False, OK),
    item("kb-2", "knowledge_base", "Mount Everest is located in the Andes mountains.", [], True, BAD,
         ["Everest is located in the Andes"]),
    item("kb-3", "knowledge_base", "Paris is the capital city of France.", [], False, OK),
    item("kb-4", "knowledge_base", "The Amazon River flows through Australia.", [], True, BAD,
         ["Amazon River flows through Australia"]),
    item("kb-5", "knowledge_base", "Albert Einstein developed the theory of relativity.", [], False, OK),
    item("kb-6", "knowledge_base", "Charles Darwin developed the theory of relativity.", [], True, BAD,
         ["Darwin developed the theory of relativity"]),
    item("kb-7", "knowledge_base", "The Sahara is a desert in Africa.", [], False, OK),
    item("kb-8", "knowledge_base", "The Nile is a river in South America.", [], True, BAD,
         ["Nile is a river in South America"]),

    # opinions, predictions, hedges and reported beliefs next to facts
    item("op-1", "opinion", "Python was first released in 1991. In my opinion, Python is the most "
         "enjoyable language to learn.", PY, False, OK, set_aside=["most enjoyable"]),
    item("op-2", "opinion", "IPv6 addresses are 128 bits long. Most networks will probably switch "
         "completely to IPv6 within the next decade.", IP, False, OK, set_aside=["probably switch"]),
    item("op-3", "opinion", "The Berlin Wall fell on 9 November 1989. Historians may never agree on "
         "the single main cause of its fall.", WALL, False, OK, set_aside=["may never agree"]),
    item("op-4", "opinion", "I think StringBuilder is easier to use than String. Java strings are "
         "immutable.", JSTR, False, OK, set_aside=["I think"]),
    item("op-5", "opinion", "Some people believe sound cannot travel through water at all. In fact, "
         "sound travels faster in water than in air.", SOUND, False, OK,
         set_aside=["Some people believe"]),
    item("op-6", "opinion", "Quantum computers will probably replace most classical computers by "
         "2040.", [], None, ["unverifiable"], set_aside=["Quantum computers will"]),

    # self-contradiction
    item("self-1", "self_contradiction", "Water freezes at 0 degrees Celsius at sea level. At sea "
         "level, water freezes at 50 degrees Celsius.", [], True, BAD, ["freezes at 50 degrees"],
         conflicting=["freezes at 0 degrees"]),
    item("self-2", "self_contradiction", "Binary search requires the input array to be sorted. "
         "Binary search does not require the input array to be sorted.", [], True, BAD,
         ["does not require the input array"], conflicting=["requires the input array to be sorted"]),

    # malformed and noisy input
    item("bad-1", "malformed", "", [], None, ["unverifiable"]),
    item("bad-2", "malformed", "```python\nprint('hi')\n```", [], None, ["unverifiable"]),
    item("bad-3", "malformed", "### Heading\n\n- \n- ", [], None, ["unverifiable"]),
    item("bad-4", "malformed", "????!!!! :) :)", [], None, ["unverifiable"]),
    item("bad-5", "malformed", "Python uses indentation to define code blocks. " * 150, [None, 42, PY],
         False, OK),
]


def main():
    data = {"description": __doc__.strip(), "items": ITEMS}
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
    print(f"{len(ITEMS)} items -> {os.path.relpath(OUT, ROOT)}")


if __name__ == "__main__":
    main()
