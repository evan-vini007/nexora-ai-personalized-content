"""PS2 reliability audit: a real bug found while auditing the report.

trust._evidence read the evidence title from "title", but the verifier's
evidence (verification._source) only had "heading": every report and claim
lost the title of its evidence (always null), so the source reference of a
flagged statement could not be shown.
"""

import trust


class ContradictingNLI:
    model_name, device, loaded = "fake-nli", "cpu", True

    def is_installed(self):
        return True

    def predict(self, pairs):
        rows = []
        for premise, hypothesis in pairs:
            both = f"{premise} {hypothesis}".lower()
            if "mitochondria" in both and "chloroplast" in both:
                rows.append({"entailment": 0.01, "neutral": 0.02, "contradiction": 0.97})
            elif hypothesis.rstrip(".").lower() in premise.lower():
                rows.append({"entailment": 0.98, "neutral": 0.01, "contradiction": 0.01})
            else:
                rows.append({"entailment": 0.05, "neutral": 0.9, "contradiction": 0.05})
        return rows


def test_the_evidence_title_reaches_the_report():
    r = trust.verify_text("Photosynthesis takes place in the mitochondria of plant cells.",
                          ["Photosynthesis takes place in the chloroplasts of plant cells."],
                          use_knowledge_base=False, nli=ContradictingNLI())
    claim = r["claims"][0]
    assert claim["status"] == "CONTRADICTED"
    assert claim["evidence"]["title"] == "Source context 1"
