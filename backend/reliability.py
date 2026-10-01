def calculate_reliability(hallucination_result):
    """
    Calculates a reliability score from hallucination detection results.

    The score is based on:
    - Base detector score
    - Number of detected issues
    - Number of claims checked
    """

    detector_score = hallucination_result.get("score", 0.0)
    issues = hallucination_result.get("issues", [])
    claims_checked = hallucination_result.get("claims_checked", 0)

    # Content with no knowledge behind it cannot be scored.
    # Reporting a number here would claim a verification
    # that never happened.
    if hallucination_result.get("verifiable") is False:

        return {
            "reliability_score": None,
            "risk_level": "UNVERIFIED",
            "issues_count": len(issues),
            "claims_checked": claims_checked
        }

    # Convert detector score to percentage
    base_score = detector_score * 100

    # Apply a small penalty for each detected issue
    issue_penalty = len(issues) * 5

    reliability_score = base_score - issue_penalty

    # Keep the score between 0 and 100
    reliability_score = max(
        0,
        min(100, round(reliability_score))
    )

    # Determine risk level
    if reliability_score >= 85:
        risk_level = "LOW"
    elif reliability_score >= 60:
        risk_level = "MEDIUM"
    else:
        risk_level = "HIGH"

    return {
        "reliability_score": reliability_score,
        "risk_level": risk_level,
        "issues_count": len(issues),
        "claims_checked": claims_checked
    }