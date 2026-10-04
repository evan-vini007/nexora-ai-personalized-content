
# ============================================================
# AI PERSONALIZED CONTENT - PERSONALIZATION
# ============================================================


VALID_LEVELS = [
    "beginner",
    "intermediate",
    "advanced"
]

DEFAULT_LEVEL = "beginner"

# The page offers General Knowledge and twelve interests.
MAX_INTERESTS = 13
MAX_INTEREST_CHARS = 40

LEVEL_ALIASES = {"simple": "beginner", "basic": "beginner"}
DEFAULT_STYLE = "simple"

STYLE_MAPPING = {
    "story": "story-based",
    "story based": "story-based",
    "story_based": "story-based",
    "story-based": "story-based",

    "visual": "visual",
    "visual based": "visual",
    "visual-based": "visual",

    "practical": "practical",
    "practical based": "practical",
    "practical-based": "practical",

    "simple": "simple",
    "simple explanation": "simple",
    "beginner": "simple"
}


def personalize_preferences(user_data):
    """
    Converts user input into clean preferences
    for the content generator.
    """

    if not isinstance(user_data, dict):
        user_data = {}

    # --------------------------------------------------------
    # LEARNING LEVEL
    # --------------------------------------------------------

    level = str(
        user_data.get("level") or DEFAULT_LEVEL
    ).strip().lower()

    # "simple" and "basic" are what readers call the first level.
    level = LEVEL_ALIASES.get(level, level)

    if level not in VALID_LEVELS:
        level = DEFAULT_LEVEL

    # --------------------------------------------------------
    # LEARNING STYLE
    # --------------------------------------------------------

    style = str(
        user_data.get("style") or DEFAULT_STYLE
    ).strip().lower()

    style = STYLE_MAPPING.get(style, DEFAULT_STYLE)

    # --------------------------------------------------------
    # INTERESTS
    # --------------------------------------------------------

    interests = user_data.get("interests", [])

    if interests is None:
        interests = []

    # If frontend sends a single string
    if isinstance(interests, str):

        # Support comma-separated interests
        interests = interests.split(",")

    # If frontend sends something unexpected
    elif not isinstance(interests, list):
        interests = [interests]

    # Clean individual interests: trimmed, no duplicates, short (they
    # go into the model's prompt), and a limited number.
    cleaned, seen = [], set()
    for interest in interests:
        text = " ".join(str(interest).split())[:MAX_INTEREST_CHARS]
        if text and text.lower() not in seen:
            seen.add(text.lower())
            cleaned.append(text)
    interests = cleaned[:MAX_INTERESTS]

    # --------------------------------------------------------
    # FINAL PREFERENCES
    # --------------------------------------------------------

    return {
        "level": level,
        "style": style,
        "interests": interests
    }


# ============================================================
# ADAPTATION
# ============================================================

ADAPTATIONS = [
    "simpler",
    "practical",
    "story",
    "visual",
    "interests"
]


def apply_adaptation(preferences, adaptation):
    """
    Applies a one-click adaptation on top of clean preferences.

    An empty adaptation keeps the preferences as they are, which
    is how the frontend regenerates content after the user
    changes level, style, or interests.

    Raises ValueError for an unknown adaptation.
    """

    adapted = dict(preferences)

    adaptation = str(adaptation or "").strip().lower()

    if not adaptation or adaptation == "interests":
        return adapted

    if adaptation not in ADAPTATIONS:
        raise ValueError("Unknown adaptation option.")

    if adaptation == "simpler":
        adapted["level"] = "beginner"
        adapted["style"] = "simple"

    elif adaptation == "story":
        adapted["style"] = "story-based"

    else:
        adapted["style"] = adaptation

    return adapted
