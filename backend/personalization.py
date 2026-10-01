
# ============================================================
# AI PERSONALIZED CONTENT - PERSONALIZATION
# ============================================================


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

    level = user_data.get("level", "beginner")

    if not level:
        level = "beginner"

    level = str(level).strip().lower()

    # --------------------------------------------------------
    # LEARNING STYLE
    # --------------------------------------------------------

    style = user_data.get("style", "simple")

    if not style:
        style = "simple"

    style = str(style).strip().lower()

    # Normalize style names
    style_mapping = {
        "story": "story-based",
        "story based": "story-based",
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

    style = style_mapping.get(style, style)

    # --------------------------------------------------------
    # INTERESTS
    # --------------------------------------------------------

    interests = user_data.get("interests", [])

    if interests is None:
        interests = []

    # If frontend sends a single string
    if isinstance(interests, str):

        interests = interests.strip()

        if interests:
            # Support comma-separated interests
            interests = [
                item.strip()
                for item in interests.split(",")
                if item.strip()
            ]
        else:
            interests = []

    # If frontend sends something unexpected
    elif not isinstance(interests, list):
        interests = [str(interests)]

    # Clean individual interests
    cleaned_interests = []

    for interest in interests:

        interest = str(interest).strip()

        if interest:
            cleaned_interests.append(interest)

    interests = cleaned_interests

    # --------------------------------------------------------
    # FINAL PREFERENCES
    # --------------------------------------------------------

    preferences = {
        "level": level,
        "style": style,
        "interests": interests
    }

    return preferences

