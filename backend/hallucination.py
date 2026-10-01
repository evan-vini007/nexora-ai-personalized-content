import re


# ============================================================
# SENTENCE EXTRACTION
# ============================================================

def _extract_sentences(content):
    """Extract readable sentences from generated Markdown."""

    if not content:
        return []

    content = re.sub(
        r"```.*?```",
        "",
        content,
        flags=re.DOTALL
    )

    content = re.sub(
        r"^\s*#{1,6}\s*",
        "",
        content,
        flags=re.MULTILINE
    )

    content = re.sub(
        r"^\s*[-*]\s+",
        "",
        content,
        flags=re.MULTILINE
    )

    sentences = re.split(
        r"(?<=[.!?])\s+",
        content
    )

    return [
        sentence.strip()
        for sentence in sentences
        if sentence.strip()
    ]


# ============================================================
# CLAIM DETECTION
# ============================================================

def _looks_like_claim(sentence):

    claim_patterns = [
        r"\bis\b",
        r"\bare\b",
        r"\bwas\b",
        r"\bwere\b",
        r"\bhas\b",
        r"\bhave\b",
        r"\bcan\b",
        r"\bcannot\b",
        r"\bcan't\b",
        r"\bcauses\b",
        r"\bcontains\b",
        r"\buses\b",
        r"\bused\b",
        r"\bhelps\b",
        r"\ballows\b",
        r"\bprovides\b",
        r"\bconsists\b",
        r"\bmeans\b",
        r"\brequires\b",
        r"\bprevents\b",
        r"\bsupports\b",
        r"\bimproves\b",
        r"\bdepends\b",
        r"\bworks\b",
        r"\breturns\b"
    ]

    sentence_lower = sentence.lower()

    return any(
        re.search(pattern, sentence_lower)
        for pattern in claim_patterns
    )


# ============================================================
# LOCAL KNOWLEDGE BASE
# ============================================================

KNOWLEDGE_BASE = {

    "recursion": [
        "recursion is a technique where a method calls itself",
        "a recursive method calls itself",
        "recursion requires a base condition",
        "the base condition stops recursive calls",
        "recursion can be used to solve problems",
        "factorial is a common example of recursion",
        "recursive calls use the call stack",
        "recursion can use additional memory"
    ],

    "inheritance": [
        "inheritance allows a class to acquire properties",
        "inheritance allows a class to acquire methods",
        "inheritance supports code reuse",
        "a subclass can inherit from a superclass",
        "inheritance represents an is-a relationship"
    ],

    "encapsulation": [
        "encapsulation bundles data and methods",
        "encapsulation controls access to data",
        "private variables can be accessed through methods",
        "getters and setters are commonly used",
        "encapsulation is an object oriented programming concept"
    ],

    "polymorphism": [
        "polymorphism allows one interface to have multiple implementations",
        "polymorphism means many forms",
        "method overloading is compile time polymorphism",
        "method overriding is runtime polymorphism",
        "polymorphism is an object oriented programming concept"
    ],

    "abstraction": [
        "abstraction hides implementation details",
        "abstraction focuses on essential features",
        "abstract classes can contain abstract methods",
        "interfaces can be used to achieve abstraction"
    ],

    "machine learning": [
        "machine learning is a branch of artificial intelligence",
        "machine learning enables systems to learn from data",
        "machine learning uses data to identify patterns",
        "machine learning models can make predictions",
        "machine learning can be used for classification",
        "machine learning can be used for regression"
    ],

    "artificial intelligence": [
        "artificial intelligence is a field of computer science",
        "artificial intelligence focuses on intelligent behavior",
        "artificial intelligence can be used for problem solving",
        "machine learning is a subset of artificial intelligence"
    ],

    "object oriented programming": [
        "object oriented programming uses objects and classes",
        "encapsulation is an object oriented programming concept",
        "inheritance is an object oriented programming concept",
        "polymorphism is an object oriented programming concept",
        "abstraction is an object oriented programming concept"
    ],

    "cyber security": [
        "cyber security protects systems and data",
        "cyber security helps protect against unauthorized access",
        "authentication verifies user identity",
        "encryption can protect information",
        "firewalls can help control network traffic"
    ]
}


# ============================================================
# TOPIC NORMALIZATION
# ============================================================

def _normalize_topic(topic):

    topic = str(topic or "")
    topic_lower = topic.lower()

    aliases = {
        "recursion in java": "recursion",
        "java recursion": "recursion",

        "inheritance in java": "inheritance",
        "java inheritance": "inheritance",

        "encapsulation in java": "encapsulation",
        "java encapsulation": "encapsulation",

        "polymorphism in java": "polymorphism",
        "java polymorphism": "polymorphism",

        "abstraction in java": "abstraction",
        "java abstraction": "abstraction",

        "machine learning": "machine learning",
        "ml": "machine learning",

        "artificial intelligence": "artificial intelligence",
        "ai": "artificial intelligence",

        "object oriented programming": "object oriented programming",
        "oop": "object oriented programming",

        "cyber security": "cyber security",
        "cybersecurity": "cyber security"
    }

    # Whole-word matching: a plain substring test made "ai"
    # match "explain" and "ml" match "html".
    def mentions(phrase):
        return re.search(
            r"\b" + re.escape(phrase) + r"\b",
            topic_lower
        )

    for alias, normalized in aliases.items():
        if mentions(alias):
            return normalized

    for key in KNOWLEDGE_BASE:
        if mentions(key):
            return key

    return None


# ============================================================
# TEXT NORMALIZATION
# ============================================================

def _normalize_text(text):

    text = str(text or "").lower()

    text = re.sub(
        r"[*_`#]",
        "",
        text
    )

    text = re.sub(
        r"[^a-z0-9\s]",
        " ",
        text
    )

    text = re.sub(
        r"\s+",
        " ",
        text
    )

    return text.strip()


# ============================================================
# SUSPICIOUS CLAIM DETECTION
# ============================================================

def _contains_strong_certainty(sentence):

    certainty_patterns = [
        r"\balways\b",
        r"\bnever\b",
        r"\bdefinitely\b",
        r"\bcertainly\b",
        r"\bguaranteed\b",
        r"\b100\s*%\b",
        r"\bproven\b",
        r"\bcompletely\b",
        r"\bperfectly\b",
        r"\bimpossible to fail\b",
        r"\bwithout any risk\b",
        r"\bwithout exception\b"
    ]

    sentence_lower = sentence.lower()

    return any(
        re.search(pattern, sentence_lower)
        for pattern in certainty_patterns
    )


def _contains_authority_claim(sentence):

    authority_patterns = [
        r"studies show",
        r"research proves",
        r"experts say",
        r"scientists agree",
        r"according to research",
        r"according to experts",
        r"research shows"
    ]

    sentence_lower = sentence.lower()

    return any(
        re.search(pattern, sentence_lower)
        for pattern in authority_patterns
    )


def _contains_absolute_performance_claim(sentence):

    performance_patterns = [
        r"always faster",
        r"always better",
        r"guaranteed to",
        r"never causes",
        r"\bcan never\b",
        r"always performs",
        r"100\s*%\s*faster",
        r"100\s*%\s*accurate",
        r"completely eliminates",
        r"cannot fail"
    ]

    sentence_lower = sentence.lower()

    return any(
        re.search(pattern, sentence_lower)
        for pattern in performance_patterns
    )


# ============================================================
# INPUT CLAIM ANALYSIS
# ============================================================

def analyze_input_claim(question, topic=None):
    """
    Analyze the user's original statement/question for
    potentially exaggerated or unsupported factual claims.

    This is separate from generated-content hallucination
    detection.
    """

    question = str(question or "").strip()

    if not question:
        return {
            "claim_detected": False,
            "risk": "LOW",
            "issues": [],
            "claims_checked": 0,
            "score": 1.0
        }

    sentences = _extract_sentences(question)

    if not sentences:
        sentences = [question]

    claims = [
        sentence
        for sentence in sentences
        if _looks_like_claim(sentence)
        or _contains_strong_certainty(sentence)
        or _contains_absolute_performance_claim(sentence)
    ]

    if not claims:
        claims = [question]

    issues = []

    certainty_claims = [
        claim
        for claim in claims
        if _contains_strong_certainty(claim)
    ]

    performance_claims = [
        claim
        for claim in claims
        if _contains_absolute_performance_claim(claim)
    ]

    numerical_claims = [
        claim
        for claim in claims
        if re.search(
            r"\b\d+(?:\.\d+)?\s*%\b",
            claim
        )
    ]

    authority_claims = [
        claim
        for claim in claims
        if _contains_authority_claim(claim)
    ]

    if certainty_claims:
        issues.append(
            f"{len(certainty_claims)} input claim(s) use unusually strong certainty."
        )

    if performance_claims:
        issues.append(
            f"{len(performance_claims)} input claim(s) make absolute performance claims."
        )

    if numerical_claims:
        issues.append(
            f"{len(numerical_claims)} input claim(s) contain numerical information requiring verification."
        )

    if authority_claims:
        issues.append(
            f"{len(authority_claims)} input claim(s) reference research or experts without supporting evidence."
        )

    score = 1.0

    score -= min(
        0.35,
        len(certainty_claims) * 0.20
    )

    score -= min(
        0.30,
        len(performance_claims) * 0.20
    )

    score -= min(
        0.15,
        len(numerical_claims) * 0.05
    )

    score -= min(
        0.15,
        len(authority_claims) * 0.10
    )

    score = max(
        0.0,
        min(
            1.0,
            round(score, 2)
        )
    )

    if score >= 0.85:
        risk = "LOW"
    elif score >= 0.60:
        risk = "MEDIUM"
    else:
        risk = "HIGH"

    return {
        "claim_detected": len(issues) > 0,
        "risk": risk,
        "issues": issues,
        "claims_checked": len(claims),
        "score": score
    }


# ============================================================
# MAIN GENERATED-CONTENT DETECTOR
# ============================================================

def detect_hallucinations(content, topic):

    issues = []

    if not content or not content.strip():

        return {
            "hallucination_detected": True,
            "score": 0.0,
            "issues": [
                "Generated content is empty."
            ],
            "claims_checked": 0
        }

    content_lower = content.lower()

    topic_key = _normalize_topic(topic)

    # --------------------------------------------------------
    # TOPIC RELEVANCE
    # --------------------------------------------------------

    topic_words = [
        word
        for word in re.findall(
            r"\b[a-zA-Z]+\b",
            str(topic).lower()
        )
        if len(word) > 2
    ]

    topic_found = any(
        word in content_lower
        for word in topic_words
    )

    if not topic_found:
        issues.append(
            "The generated content does not appear to be related to the requested topic."
        )

    # --------------------------------------------------------
    # CLAIM EXTRACTION
    # --------------------------------------------------------

    sentences = _extract_sentences(content)

    claims = [
        sentence
        for sentence in sentences
        if _looks_like_claim(sentence)
    ]

    claims_checked = len(claims)

    # --------------------------------------------------------
    # STRONG CERTAINTY
    # --------------------------------------------------------

    certainty_claims = [
        claim
        for claim in claims
        if _contains_strong_certainty(claim)
    ]

    if certainty_claims:
        issues.append(
            f"{len(certainty_claims)} claim(s) use unusually strong certainty."
        )

    # --------------------------------------------------------
    # NUMERICAL CLAIMS
    # --------------------------------------------------------

    numerical_claims = []

    for claim in claims:

        if re.search(
            r"\b\d+(?:\.\d+)?\s*%\b",
            claim
        ):
            numerical_claims.append(claim)

        elif re.search(
            r"\b\d+(?:,\d{3})+\b",
            claim
        ):
            numerical_claims.append(claim)

    if numerical_claims:
        issues.append(
            f"{len(numerical_claims)} factual claim(s) contain numerical information that requires verification."
        )

    # --------------------------------------------------------
    # AUTHORITY CLAIMS
    # --------------------------------------------------------

    authority_claims = [
        claim
        for claim in claims
        if _contains_authority_claim(claim)
    ]

    if authority_claims:
        issues.append(
            f"{len(authority_claims)} claim(s) reference research or experts without supporting evidence."
        )

    # --------------------------------------------------------
    # ABSOLUTE PERFORMANCE CLAIMS
    # --------------------------------------------------------

    performance_claims = [
        claim
        for claim in claims
        if _contains_absolute_performance_claim(claim)
    ]

    if performance_claims:
        issues.append(
            f"{len(performance_claims)} potentially unsupported absolute performance claim(s) detected."
        )

    # --------------------------------------------------------
    # UNSUPPORTED CLAIM ANALYSIS
    # --------------------------------------------------------

    unsupported_claims = []

    for claim in claims:

        risky = (
            _contains_strong_certainty(claim)
            or _contains_authority_claim(claim)
            or _contains_absolute_performance_claim(claim)
            or bool(
                re.search(
                    r"\b\d+(?:\.\d+)?\s*%\b",
                    claim
                )
            )
        )

        if risky:
            continue

        if topic_key:

            claim_normalized = _normalize_text(claim)
            claim_words = set(claim_normalized.split())

            verified = False

            for known_claim in KNOWLEDGE_BASE.get(
                topic_key,
                []
            ):

                known_words = set(
                    _normalize_text(known_claim).split()
                )

                overlap = len(
                    claim_words.intersection(
                        known_words
                    )
                )

                if overlap >= 4:
                    verified = True
                    break

            if not verified:

                contradiction_patterns = [
                    r"\bdoes not\b",
                    r"\bnever\b",
                    r"\balways\b",
                    r"\bcannot\b",
                    r"\bimpossible\b"
                ]

                if any(
                    re.search(
                        pattern,
                        claim.lower()
                    )
                    for pattern in contradiction_patterns
                ):
                    unsupported_claims.append(claim)

    if unsupported_claims:
        issues.append(
            f"{len(unsupported_claims)} potentially unsupported factual claim(s) detected."
        )

    # --------------------------------------------------------
    # SCORE
    # --------------------------------------------------------

    if claims_checked == 0:
        score = 0.85
    else:
        score = 0.98

    score -= min(
        0.30,
        len(certainty_claims) * 0.10
    )

    score -= min(
        0.15,
        len(numerical_claims) * 0.05
    )

    score -= min(
        0.20,
        len(authority_claims) * 0.10
    )

    score -= min(
        0.30,
        len(performance_claims) * 0.15
    )

    score -= min(
        0.25,
        len(unsupported_claims) * 0.10
    )

    if not topic_found:
        score -= 0.30

    score = max(
        0.0,
        min(
            1.0,
            round(score, 2)
        )
    )

    return {
        "hallucination_detected": len(issues) > 0,
        "score": score,
        "issues": issues,
        "claims_checked": claims_checked
    }