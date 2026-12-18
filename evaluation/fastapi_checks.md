# FastAPI checks with the real local models

`python tools/check_fastapi.py`: 25/26 checks passed (2026-12-18, qwen2.5:3b + NLI verifier, throwaway databases).

| Test | Check | Result | Details |
|---|---|---|---|
| setup | health | PASS | {"llm": "ready", "verifier": true} |
| Test 1 | normal question answered by the local model | PASS | {"seconds": 147.0, "intent": "definition", "subject": "Recursion in Java", "generator": "ollama", "preferences": {"interests": [], "level": "beginner", "style": "simple"}, "levels": ["advanced", "beginner", "intermediate"], "reliability_score": 70, "risk_level": "MEDIUM", "verdict": "partially_reliable", "claim_counts": {"CONTRADICTED": 0, "LIKELY_SUPPORTED": 0, "NOT_VERIFIED": 0, "SUPPORTED": 4,  |
| Test 1 | topic is recursion | PASS | {"subject": "Recursion in Java"} |
| Test 1 | a question raises no input claim | PASS | {"claim_detected": false, "risk": "LOW", "issues": []} |
| Test 2 | answered | PASS | {"seconds": 61.4, "intent": "claim_assessment", "subject": "Java Recursion vs Loops", "generator": "ollama", "preferences": {"interests": [], "level": "beginner", "style": "simple"}, "levels": ["advanced", "beginner", "intermediate"], "reliability_score": 85, "risk_level": "LOW", "verdict": "partially_reliable", "claim_counts": {"CONTRADICTED": 0, "LIKELY_SUPPORTED": 1, "NOT_VERIFIED": 0, "SUPPORT |
| Test 2 | input flagged: certainty, absolute claim, number | PASS | {"claim_detected": true, "risk": "HIGH", "issues": ["1 input claim(s) use unusually strong certainty.", "1 input claim(s) make absolute performance claims.", "1 input claim(s) contain numerical information requiring verification."]} |
| Test 2 | input checked against evidence | PASS | {"input_evidence": "CONTRADICTED"} |
| Test 2 | topic stays Java recursion | PASS | {"subject": "Java Recursion vs Loops"} |
| Test 2 | reliability is the answer's own (from its claims) | PASS | {"reliability_score": 85, "risk_level": "LOW", "verdict": "partially_reliable"} |
| Test 5 | no preferences: the defaults | PASS | {"interests": [], "level": "beginner", "style": "simple"} |
| Test 3 | answered | PASS | {"seconds": 182.8, "intent": "explanation", "subject": "Machine Learning", "generator": "ollama", "preferences": {"interests": [], "level": "intermediate", "style": "story-based"}, "levels": ["advanced", "beginner", "intermediate"], "reliability_score": 74, "risk_level": "MEDIUM", "verdict": "partially_reliable", "claim_counts": {"CONTRADICTED": 0, "LIKELY_SUPPORTED": 4, "NOT_VERIFIED": 1, "SUPPOR |
| Test 3 | topic is machine learning, no switch | PASS | {"subject": "Machine Learning"} |
| Test 6 | intermediate + story-based kept | PASS | {"interests": [], "level": "intermediate", "style": "story-based"} |
| Test 4 | empty topic: 422 with a message | PASS | {"status": 422, "message": "topic: enter a question or topic"} |
| Test 4 | missing topic: 422 with a message | PASS | {"status": 422, "message": "topic: Field required"} |
| Test 4 | unknown level: 422 with a message | PASS | {"status": 422, "message": "preferences.level: level must be beginner, intermediate or advanced"} |
| Test 6 | advanced + visual | PASS | {"seconds": 274.6, "intent": "definition", "subject": "Inheritance in Java", "generator": "ollama", "preferences": {"interests": [], "level": "advanced", "style": "visual"}, "levels": ["advanced", "beginner", "intermediate"], "reliability_score": 71, "risk_level": "MEDIUM", "verdict": "partially_reliable", "claim_counts": {"CONTRADICTED": 0, "LIKELY_SUPPORTED": 1, "NOT_VERIFIED": 0, "SUPPORTED": 8 |
| Test 6 | beginner + practical | PASS | {"seconds": 201.0, "intent": "definition", "subject": "Inheritance in Java", "generator": "ollama", "preferences": {"interests": ["Sports"], "level": "beginner", "style": "practical"}, "levels": ["advanced", "beginner", "intermediate"], "reliability_score": 87, "risk_level": "LOW", "verdict": "trustworthy", "claim_counts": {"LIKELY_SUPPORTED": 2, "SUPPORTED": 14, "UNCERTAIN": 3}, "contradicted_cla |
| Test 7 | false content not called trustworthy | PASS | {"text": "Python was created by James Gosling and first released in 19", "seconds": 0.3, "verdict": "unverifiable", "contradicted": [], "hallucination_probability": 0.0} |
| Test 7 | false claim contradicted by evidence | FAIL | {"text": "Python was created by James Gosling and first released in 19", "seconds": 0.3, "verdict": "unverifiable", "contradicted": [], "hallucination_probability": 0.0} |
| Test 7 | false content not called trustworthy | PASS | {"text": "Water boils at 50 degrees Celsius at sea level.", "seconds": 0.4, "verdict": "fabricated", "contradicted": ["Water boils at 50 degrees Celsius at sea level."], "hallucination_probability": 0.998} |
| Test 7 | false claim contradicted by evidence | PASS | {"text": "Water boils at 50 degrees Celsius at sea level.", "seconds": 0.4, "verdict": "fabricated", "contradicted": ["Water boils at 50 degrees Celsius at sea level."], "hallucination_probability": 0.998} |
| Test 7 | false content not called trustworthy | PASS | {"text": "The Pacific Ocean is the smallest ocean on Earth.", "seconds": 0.2, "verdict": "fabricated", "contradicted": ["The Pacific Ocean is the smallest ocean on Earth."], "hallucination_probability": 0.998} |
| Test 7 | false claim contradicted by evidence | PASS | {"text": "The Pacific Ocean is the smallest ocean on Earth.", "seconds": 0.2, "verdict": "fabricated", "contradicted": ["The Pacific Ocean is the smallest ocean on Earth."], "hallucination_probability": 0.998} |
| Test 7 | true content not flagged as false | PASS | {"seconds": 0.4, "verdict": "trustworthy"} |
| Test 7 | statement: wording and evidence | PASS | {"seconds": 0.1, "wording": ["1 input claim(s) use unusually strong certainty.", "1 input claim(s) make absolute performance claims.", "1 input claim(s) contain numerical information requiring verification."], "evidence_verdict": "fabricated"} |
