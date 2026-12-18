# ============================================================
# NEXORA - QUESTION UNDERSTANDING
# ============================================================
#
# Two layers:
#   1. Deterministic rules decide intent and the requires_* flags.
#      They are predictable, testable, and need no model.
#   2. The local model classifies what rules cannot judge well:
#      domain, subject and difficulty (and intent when no rule
#      matched).
#
# Every field records where it came from in "sources", so the UI
# never presents a model guess as a rule-based fact.

import json
import re

from generator import extract_subject
from llm import LLMUnavailable


# ------------------------------------------------------------
# RULES
# ------------------------------------------------------------
# Ordered: the first matching intent wins. Add new intents here.

CODE_PATTERN = (
    r"\b(write|give|show|create|implement)\b.{0,40}"
    r"\b(code|program|function|script|class|method|algorithm)\b"
    r"|\bcode (for|to)\b|\bprogram (for|to)\b|\bwith code\b"
    r"|\bimplement(ation)?\b|\bsyntax\b"
    # A language name alone ("polymorphism in Java") is conceptual;
    # it means code only together with a request to write something.
    r"|\b(write|give|show|create)\b.{0,60}\bin (python|java|javascript|c\+\+|c#|go|rust)\b"
)

# Kept narrow on purpose: "Machine learning is 100% accurate" is a
# claim, not a calculation, and "how to solve a conflict" is not
# algebra.
MATH_PATTERN = (
    r"\d+(\.\d+)?\s*[-+*/x×÷^]\s*\d"
    r"|\bcalculate\b|\bcompute\b.*\d|\bsimplify\b.*\d"
    r"|\bsolve\b.*(\d|equation|\bfor [a-z]\b)"
    r"|\b\d+(\.\d+)?\s*%\s*of\b|\bpercentage\b"
    r"|\bprobability of\b.*\d"
    r"|\b(derivative|integral|integrate)\s+(of\s+)?[a-z0-9(]"
    r"|\b\d*[a-z]\s*[\^²]\s*\d|\b\d*[a-z]\s*[-+]\s*\d+\s*=\s*\d"
)

COMPARISON_PATTERN = (
    r"\b(compare|comparison|versus|vs\.?|differentiate between|distinguish)\b"
    r"|\bdifferences? between\b|\bhow (is|are|does|do) .+ differ\b"
)

# Needs software-failure wording; "why do bridges fail" is not
# troubleshooting.
TROUBLESHOOT_PATTERN = (
    # No leading \b: catches NullPointerException, TypeError, ...
    r"(error|exception)s?\b"
    r"|\b(not working|doesn't work|does not work|"
    r"crash(es|ing)?|bug|debug|stack ?trace)\b"
    r"|\bhow (do|can) i fix\b"
)

STEPS_PATTERN = (
    r"\b(how to|how do i|how can i|steps? (to|for|of)|procedure|"
    r"process of|guide to)\b"
)

INTENT_RULES = [
    ("coding", CODE_PATTERN),
    ("mathematics", MATH_PATTERN),
    ("comparison", COMPARISON_PATTERN),
    ("troubleshooting", TROUBLESHOOT_PATTERN),
    ("advantages_disadvantages",
        r"\b(advantages|benefits|pros)\b.*\b(disadvantages|drawbacks|limitations|cons)\b"),
    ("advantages", r"\b(advantages|benefits|pros|why use)\b"),
    ("disadvantages", r"\b(disadvantages|drawbacks|limitations|cons|risks)\b"),
    ("procedure", STEPS_PATTERN),
    ("why", r"^\s*why\b|\bwhy (is|are|do|does|did|can|can't|should)\b"),
    ("how", r"^\s*how (does|do|is|are|can)\b"),
    ("example", r"\b(example|examples|instance of)\b"),
    ("definition", r"^\s*(what (is|are)|define|definition of|meaning of|what do you mean by)\b"),
    ("explanation", r"\b(explain|describe|elaborate|overview of|tell me about)\b"),
    ("factual", r"^\s*(who|when|where|which|how many|how much)\b"),
    ("analytical", r"\b(should|evaluate|analy[sz]e|impact of|effect of|is it (good|better|worth))\b"),
]

# A sentence that asserts something rather than asking. Nexora
# treats these as claims to assess ("Java recursion is always
# faster than iteration.").
QUESTION_START = (
    r"^\s*(what|why|how|who|when|where|which|is|are|do|does|did|can|could|"
    r"should|would|will|explain|describe|define|compare|write|give|show|"
    r"list|tell|solve|calculate|find|create|implement|help|teach|summari[sz]e|"
    r"introduce|walk me through|guide me|show me|i want to learn|i'?d like to learn)\b"
)

ANSWER_TYPES = {
    "coding": "code",
    "mathematics": "worked_solution",
    "comparison": "comparison_table",
    "troubleshooting": "diagnosis",
    "advantages_disadvantages": "pros_and_cons",
    "advantages": "pros_and_cons",
    "disadvantages": "pros_and_cons",
    "procedure": "steps",
    "claim_assessment": "claim_assessment",
}


def _matches(pattern, text):
    return re.search(pattern, text, re.IGNORECASE) is not None


# A statement asserts something, so it has a verb. "Stack vs Queue" or
# "photosynthesis in plants" are topics, not claims to fact-check.
STATEMENT_VERB = re.compile(
    r"\b(is|are|was|were|be|been|has|have|had|does|do|did|can|cannot|"
    r"can't|will|won't|should|must|may|might|could|would|uses|provides|"
    r"guarantees|causes|makes|means|requires|supports|prevents|improves|"
    r"reduces|increases|contains|runs|works|needs|gives|takes|creates|"
    r"never|always)\b",
    re.IGNORECASE
)


def is_claim_statement(question):
    q = question.strip()

    if q.endswith("?") or _matches(QUESTION_START, q) or len(q.split()) < 3:
        return False

    return bool(STATEMENT_VERB.search(q))


# "X. Is that true?", "True or false: X", "Is it true that X?": the
# user asks NEXORA to check a statement, which is verified like one.
VERIFY_QUESTION = re.compile(
    r"\b(is|are|was|were) (that|this|it|these|those|the (statement|claim)) "
    r"(really )?(true|correct|right|accurate|valid|a fact|a myth)\b|\btrue or false\b|"
    r"\bfact or (myth|fiction)\b|\b(am i|is that) right\b",
    re.IGNORECASE
)
STATEMENT_LEAD = re.compile(
    r"^(?:is it (?:really )?(?:true|correct|right|a fact) that|did you know that|"
    r"true or false[:,]?|fact or (?:myth|fiction)[:,]?)\s+(.+?)\s*\??$",
    re.IGNORECASE
)


def statement_in(question):
    """
    The statement the user asks NEXORA to check, or "": the whole input
    when it is a statement, else a statement inside a question.
    """

    q = question.strip()
    if is_claim_statement(q):
        return q
    # the user says it is a statement: no verb list needed ("orbits", "boils")
    lead = STATEMENT_LEAD.match(q)
    if lead and len(lead.group(1).split()) >= 3:
        text = lead.group(1).strip().rstrip("?.")
        return text[:1].upper() + text[1:] + "."
    if VERIFY_QUESTION.search(q):
        parts = re.split(r"(?<=[.!?])\s+", q)
        declared = [p for p in parts if not p.rstrip().endswith("?") and len(p.split()) >= 3]
        if declared:
            return " ".join(declared)
    return ""


def rule_based_analysis(question):

    q = question.strip()

    intent = None
    statement = statement_in(q)

    if statement:
        intent = "claim_assessment"

    else:
        for name, pattern in INTENT_RULES:
            if _matches(pattern, q):
                intent = name
                break

    requires_code = _matches(CODE_PATTERN, q)
    requires_calculation = _matches(MATH_PATTERN, q)
    requires_comparison = _matches(COMPARISON_PATTERN, q)
    requires_steps = (
        _matches(STEPS_PATTERN, q)
        or intent in ("procedure", "troubleshooting")
    )

    return {
        "intent": intent,
        "statement": statement,
        "requires_code": requires_code,
        "requires_calculation": requires_calculation,
        "requires_comparison": requires_comparison,
        "requires_steps": requires_steps,
    }


# ------------------------------------------------------------
# MODEL CLASSIFICATION
# ------------------------------------------------------------

CLASSIFY_SCHEMA = {
    "type": "object",
    "properties": {
        "domain": {"type": "string"},
        "subdomain": {"type": "string"},
        "subject": {"type": "string"},
        "difficulty": {
            "type": "string",
            "enum": ["basic", "intermediate", "advanced"]
        },
        "intent": {"type": "string"}
    },
    "required": ["domain", "subdomain", "subject", "difficulty", "intent"]
}

CLASSIFY_SYSTEM = """You classify educational questions. Reply with JSON only.

Fields:
- domain: broad academic field, e.g. "Computer Science", "Biology", "Economics", "Mathematics", "Physics", "Chemistry", "History".
- subdomain: narrower area, e.g. "Networking", "Object-Oriented Programming", "Plant Biology", "Macroeconomics".
- subject: the main concept(s) asked about, 1-5 words, e.g. "TCP vs UDP", "photosynthesis".
- difficulty: how advanced the question itself is: "basic", "intermediate" or "advanced".
- intent: one word for what the user wants, e.g. definition, explanation, why, how, comparison, procedure, coding, mathematics, example, factual, analytical."""


def model_classification(question, llm):

    result = llm.chat(
        [
            {"role": "system", "content": CLASSIFY_SYSTEM},
            {"role": "user", "content": question}
        ],
        temperature=0,
        max_tokens=120,
        json_schema=CLASSIFY_SCHEMA
    )

    try:
        data = json.loads(result.text)

    except json.JSONDecodeError as error:
        raise LLMUnavailable(
            "Model returned invalid classification JSON."
        ) from error

    def clean(value, limit=60):
        return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]

    return {
        "domain": clean(data.get("domain")),
        "subdomain": clean(data.get("subdomain")),
        "subject": clean(data.get("subject"), 80),
        "difficulty": clean(data.get("difficulty")).lower(),
        "intent": re.sub(
            r"[^a-z_]", "", clean(data.get("intent")).lower().replace(" ", "_")
        ),
        "latency_ms": result.latency_ms
    }


# ------------------------------------------------------------
# PUBLIC API
# ------------------------------------------------------------

def understand_question(question, llm=None):
    """
    Returns a structured description of the question:

    {
      "question", "intent", "domain", "subdomain", "subject",
      "difficulty", "answer_type",
      "requires_code", "requires_calculation",
      "requires_comparison", "requires_steps",
      "sources": {field: "rules" | "model" | "fallback"}
    }
    """

    question = str(question or "").strip()

    rules = rule_based_analysis(question)

    model = None
    model_error = None

    if llm is not None:
        try:
            model = model_classification(question, llm)
        except LLMUnavailable as error:
            model_error = str(error)

    sources = {}

    # Intent: rules first, model second.
    if rules["intent"]:
        intent = rules["intent"]
        sources["intent"] = "rules"

    elif model and model["intent"]:
        intent = model["intent"]
        sources["intent"] = "model"

    else:
        intent = "general"
        sources["intent"] = "fallback"

    if model and model["domain"]:
        domain = model["domain"]
        subdomain = model["subdomain"]
        sources["domain"] = "model"

    else:
        domain = "Unclassified"
        subdomain = ""
        sources["domain"] = "fallback"

    if model and model["subject"]:
        subject = model["subject"]
        sources["subject"] = "model"

    else:
        subject = extract_subject(question).rstrip("?. ")
        sources["subject"] = "rules"

    if model and model["difficulty"] in ("basic", "intermediate", "advanced"):
        difficulty = model["difficulty"]
        sources["difficulty"] = "model"

    else:
        difficulty = "not assessed"
        sources["difficulty"] = "fallback"

    return {
        "question": question,
        "intent": intent,
        "domain": domain,
        "subdomain": subdomain,
        "subject": subject,
        "difficulty": difficulty,
        "answer_type": ANSWER_TYPES.get(intent, "explanation"),
        # the user's statement to check (claim_assessment), or ""
        "statement": rules["statement"],
        "requires_code": rules["requires_code"],
        "requires_calculation": rules["requires_calculation"],
        "requires_comparison": rules["requires_comparison"],
        "requires_steps": rules["requires_steps"],
        "sources": sources,
        "model_error": model_error,
        "latency_ms": model["latency_ms"] if model else 0
    }
