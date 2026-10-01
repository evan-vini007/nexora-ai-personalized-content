from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional, List

from generator import generate_content
from hallucination import detect_hallucinations, analyze_input_claim
from reliability import calculate_reliability


app = FastAPI(
    title="NEXORA AI Personalized Content API",
    description="AI Personalized Content Generation with Hallucination Detection and Reliability Scoring",
    version="1.0.0"
)


# ---------------------------------------------------------
# CORS
# ---------------------------------------------------------

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------
# Request Models
# ---------------------------------------------------------

class Preferences(BaseModel):
    level: str = "beginner"
    style: str = "simple"
    interests: List[str] = []


class GenerateRequest(BaseModel):
    topic: str
    preferences: Optional[Preferences] = None


# ---------------------------------------------------------
# Health Check
# ---------------------------------------------------------

@app.get("/")
def root():
    return {
        "status": "success",
        "message": "NEXORA FastAPI backend is running!"
    }


@app.get("/health")
def health():
    return {
        "status": "healthy",
        "framework": "FastAPI",
        "system": "NEXORA AI Personalized Content Generation"
    }


# ---------------------------------------------------------
# Main Processing
# ---------------------------------------------------------

def process_generation(topic: str, preferences: dict):

    # ---------------------------------------------
    # 1. Analyze user's input claim
    # ---------------------------------------------

    input_claim_result = analyze_input_claim(
        topic,
        topic
    )

    # ---------------------------------------------
    # 2. Generate personalized content
    # ---------------------------------------------

    content = generate_content(
        topic,
        preferences
    )

    # ---------------------------------------------
    # 3. Extract generated text
    # ---------------------------------------------

    generated_text = ""

    if isinstance(content, dict):

        if isinstance(content.get("content"), str):
            generated_text = content["content"]

        else:
            parts = []

            for key, value in content.items():

                if key in [
                    "topic",
                    "question_type",
                    "level",
                    "style",
                    "interests"
                ]:
                    continue

                if isinstance(value, str):
                    parts.append(value)

            generated_text = "\n\n".join(parts)

    elif isinstance(content, str):
        generated_text = content

    # ---------------------------------------------
    # 4. Hallucination detection
    # ---------------------------------------------

    hallucination_result = detect_hallucinations(
        generated_text,
        topic
    )

    # ---------------------------------------------
    # 5. Reliability scoring
    # ---------------------------------------------

    reliability_result = calculate_reliability(
        hallucination_result
    )

    # ---------------------------------------------
    # 6. Final response
    # ---------------------------------------------

    return {
        "success": True,

        "topic": topic,

        "content": content,

        "input_claim_analysis": input_claim_result,

        "generated_content_analysis": hallucination_result,

        "hallucination": hallucination_result,

        "reliability": reliability_result,

        "reliability_score": reliability_result.get(
            "reliability_score",
            0
        ),

        "risk_level": reliability_result.get(
            "risk_level",
            "UNKNOWN"
        ),

        "hallucination_detected": hallucination_result.get(
            "hallucination_detected",
            False
        )
    }


# ---------------------------------------------------------
# Generate Endpoint
# ---------------------------------------------------------

@app.post("/generate")
def generate(request: GenerateRequest):

    preferences = (
        request.preferences.model_dump()
        if request.preferences
        else {
            "level": "beginner",
            "style": "simple",
            "interests": []
        }
    )

    return process_generation(
        request.topic,
        preferences
    )


# ---------------------------------------------------------
# Adapt Endpoint
# ---------------------------------------------------------

@app.post("/adapt")
def adapt(request: GenerateRequest):

    preferences = (
        request.preferences.model_dump()
        if request.preferences
        else {
            "level": "beginner",
            "style": "simple",
            "interests": []
        }
    )

    return process_generation(
        request.topic,
        preferences
    )


# ---------------------------------------------------------
# Run with Uvicorn
# ---------------------------------------------------------

if __name__ == "__main__":

    import uvicorn

    uvicorn.run(
        "fastapi_app:app",
        host="127.0.0.1",
        port=8000,
        reload=True
    )