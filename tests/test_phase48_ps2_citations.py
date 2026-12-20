"""PS2: detecting incorrect or fabricated references and citations (citations.py).

Offline, "not found" can never prove a source does not exist: such a
citation is unverified and adds nothing to the hallucination probability.
Only what cannot be right as written (malformed) or a found source that
contradicts the statement (contradicted) is flagged. The no-false-positive
cases matter as much as the detections.
"""

import pytest

import citations
import trust
from test_phase48_ps2_contract import CONTEXT, TRUE_1, TRUE_2, FakeNLI

NOW = 2026


def kinds(text):
    return [(c["kind"], c["text"]) for c in citations.find(text)]


def statuses(text, passages=(), claims=(), lookup=None):
    return {c["text"]: c["status"] for c in citations.check(text, passages, claims, lookup, now_year=NOW)}


def verify(text, context=CONTEXT):
    return trust.verify_text(text, context, use_knowledge_base=False, nli=FakeNLI())


# ------------------------------------------------------------
# detection
# ------------------------------------------------------------

def test_the_five_kinds_of_citation_are_found():
    text = ("Water boils at 100 degrees (Smith et al., 2019). Lee and Park (2018) agree. "
            "See https://example.org/water and doi:10.1038/nature12373. "
            "According to the World Health Organization, water is essential [1].\n\n"
            "## References\n[1] WHO. Water facts. 2020.\n")
    found = kinds(text)
    assert ("author_year", "(Smith et al., 2019)") in found
    assert ("author_year", "Lee and Park (2018)") in found
    assert ("url", "https://example.org/water") in found
    assert ("doi", "doi:10.1038/nature12373") in found
    assert ("attribution", "According to the World Health Organization") in found
    assert ("numeric", "[1] WHO. Water facts. 2020.") in found


@pytest.mark.parametrize("text", [
    "The loop runs 10.5 times faster than before.",                  # a decimal, not a DOI
    "Use arr[1] to read the second element.",                        # indexing
    "The array [1, 2, 3] is already sorted.",                        # a value
    "x = [4] and the function returns [1].",                         # values
    "The probe launched in June 2031 will reach Jupiter (June 2031).",  # a date in brackets
    "Windows (2000) and Python (3) were popular.",                   # no author-year comma
    "```python\nprint(data[1])\nurl = 'http://www..com'\n```",       # code
    "Use `items[2]` here.",                                          # inline code
    "according to this rule, the value doubles.",                    # not a named source
])
def test_things_that_are_not_citations_are_not_found(text):
    assert citations.find(text) == []


def test_ratios_and_versions_are_not_dois():
    assert citations.find("The ratio 10.12/3 and version 10.1 are numbers.") == []


# ------------------------------------------------------------
# malformed: certain from the text alone
# ------------------------------------------------------------

@pytest.mark.parametrize("text, fragment", [
    ("This was shown in doi:10.12/abc.", "registrant code"),
    ("This was shown in doi:12.3456/abc.", "registrant code"),
    ("This was shown in doi:10.1234.", "'/'"),
    ("It was proven (Smith et al., 2031).", "future"),
    ("Brown and Green (2099) proved it.", "future"),
    ("Read more at http://www..com/page.", "host name"),
    ("Read more at https://localhost/page.", "host name"),
])
def test_malformed_references_are_flagged_with_the_reason(text, fragment):
    [found] = citations.check(text, now_year=NOW)
    assert found["status"] == "malformed" and fragment in found["reason"]
    assert found["confidence"] == 1.0


def test_a_marker_without_an_entry_in_the_reference_list_is_malformed():
    text = "Water boils at 100 degrees [1]. Ice melts at 0 degrees [3].\n\nReferences:\n[1] Physics notes, 2015.\n"
    result = statuses(text)
    assert result["[3]"] == "malformed"
    assert result["[1] Physics notes, 2015."] == "unverified"


def test_a_reference_entry_with_a_bad_doi_or_future_year_is_malformed():
    text = ("Water boils at 100 degrees [1][2].\n\n## Sources\n"
            "[1] Smith, J. Boiling. doi:10.99/xyz\n[2] Fake, A. Water. Nature, 2088.\n")
    result = statuses(text)
    assert result["[1] Smith, J. Boiling. doi:10.99/xyz"] == "malformed"
    assert result["[2] Fake, A. Water. Nature, 2088."] == "malformed"


# ------------------------------------------------------------
# unverified: not found is not false
# ------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "Water boils at 100 degrees at sea level (Smith et al., 2019).",
    "See doi:10.1038/nature12373 for details.",
    "See https://www.example.org/boiling for details.",
    "Water boils at 100 degrees at sea level [4].",                  # no reference list at all
    "According to the Royal Society, water boils at 100 degrees.",
    "Historians date it to (Herodotus, 1850).",                      # past years are plausible
])
def test_well_formed_sources_that_cannot_be_found_are_unverified(text):
    [found] = citations.check(text, now_year=NOW)
    assert found["status"] == "unverified"
    assert "not" in found["reason"]


def test_an_unverified_citation_does_not_raise_the_hallucination_probability():
    plain = verify(f"{TRUE_1} {TRUE_2}")
    cited = verify(f"{TRUE_1[:-1]} (Smith et al., 2019). {TRUE_2}")
    assert cited["hallucination_probability"] == plain["hallucination_probability"] == 0
    assert cited["verdict"] == plain["verdict"] == "trustworthy"
    assert [c["status"] for c in cited["citations"]] == ["unverified"]


# ------------------------------------------------------------
# verified and contradicted: against the source context and the knowledge base
# ------------------------------------------------------------

def test_a_source_in_the_context_is_verified_when_it_supports_the_statement():
    context = [CONTEXT[0] + " (Ingenhousz, 1779)."]
    r = verify(f"{TRUE_1} (Ingenhousz, 1779)", context)
    [found] = r["citations"]
    assert found["status"] == "verified" and found["matched_source"] == "Source context 1"


def test_citing_the_provided_material_for_a_false_statement_is_contradicted():
    r = verify("According to the source context, photosynthesis takes place in the mitochondria of plant cells.")
    [found] = r["citations"]
    assert found["kind"] == "attribution" and found["status"] == "contradicted"
    assert r["verdict"] in ("misleading", "fabricated")
    span = next(s for s in r["flagged_spans"] if s["type"] == "citation_contradicted")
    assert span["classification"] == "citation" and span["verification_verdict"] == "CONTRADICTED"
    assert span["evidence"] and "chloroplasts" in span["evidence"][0]["text"]


def test_the_knowledge_base_lookup_finds_a_cited_source(monkeypatch):
    calls = []

    def lookup(citation):
        calls.append(citation["kind"])
        if citation.get("name") == "the Royal Society":
            return {"title": "Royal Society", "origin": "wikipedia", "doc_id": "wiki-1", "how": "title"}
        return None

    found = citations.check("According to the Royal Society, water boils at 100 degrees.", lookup=lookup,
                            now_year=NOW)
    assert calls == ["attribution"]
    assert found[0]["status"] == "verified" and found[0]["matched_source"] == "Royal Society"


def test_verify_text_uses_the_knowledge_base_lookup_only_when_asked(monkeypatch):
    used = []
    monkeypatch.setattr(citations, "knowledge_base_lookup", lambda c: used.append(c) or None)
    monkeypatch.setattr(trust.evidence_layer, "search", lambda *a, **k: [])
    monkeypatch.setattr(trust.evidence_layer, "title_passages", lambda *a, **k: [])
    trust.verify_text("Water boils at 100 degrees (Smith et al., 2019).", CONTEXT, use_knowledge_base=False,
                      nli=FakeNLI())
    assert used == []
    trust.verify_text("Water boils at 100 degrees (Smith et al., 2019).", CONTEXT, use_knowledge_base=True,
                      nli=FakeNLI())
    assert len(used) == 1


# ------------------------------------------------------------
# effect on the report
# ------------------------------------------------------------

def test_a_malformed_reference_makes_a_correct_text_misleading_and_is_flagged():
    r = verify(f"{TRUE_1} {TRUE_2} This is documented in doi:10.12/fake.")
    assert r["verdict"] == "misleading" and r["decision"] == "reject"
    assert r["hallucination_probability"] == pytest.approx(trust.MALFORMED_CITATION_P)
    span = next(s for s in r["flagged_spans"] if s["type"] == "citation_malformed")
    assert span["classification"] == "citation" and "DOI" in span["explanation"]
    assert span["start"] is not None and span["text"] == "doi:10.12/fake"


def test_the_marker_is_removed_before_the_claim_is_judged():
    r = verify(f"{TRUE_1[:-1]} [2].")
    assert r["claims"][0]["status"] == "SUPPORTED"
    assert r["claims"][0]["text"] == TRUE_1


def test_strip_markers_keeps_dates_and_prose():
    assert citations.strip_markers("Ice melts at 0 degrees [1, 2].") == "Ice melts at 0 degrees."
    assert citations.strip_markers("It began (Smith et al., 2019) in May.") == "It began in May."
    assert citations.strip_markers("It launched (June 1995).") == "It launched (June 1995)."
    assert citations.strip_markers("According to NASA, it is so.") == "According to NASA, it is so."


def test_a_citation_on_its_own_is_not_a_claim():
    r = verify(f"{TRUE_1} (Smith et al., 2019). {TRUE_2}")
    assert [c["text"] for c in r["claims"]] == [TRUE_1, TRUE_2]
    assert r["verdict"] == "trustworthy"
    assert [c["status"] for c in r["citations"]] == ["unverified"]


def test_a_cited_person_is_not_matched_to_an_article_by_surname(monkeypatch):
    # real-model check 2026-12-21: "Smith et al." was reported as found
    # because the knowledge base has "Smith (metalwork)"
    import evidence
    monkeypatch.setattr(evidence, "title_passages",
                        lambda title, query, k=1: [{"title": "Smith (metalwork)", "text": "A smith works metal."}])
    for name in ("Smith et al.", "Dr. Smith", "Smith", "Smith and Jones"):
        assert citations.knowledge_base_lookup({"kind": "attribution", "name": name, "value": name}) is None


def test_an_attribution_is_found_only_under_its_exact_title(monkeypatch):
    import evidence
    monkeypatch.setattr(evidence, "title_passages",
                        lambda title, query, k=1: [{"title": "World Health Organization", "text": "The WHO ..."}])
    assert citations.knowledge_base_lookup({"kind": "attribution", "name": "the World Health Organization",
                                            "value": "the World Health Organization"}) is not None
    monkeypatch.setattr(evidence, "title_passages",
                        lambda title, query, k=1: [{"title": "Health", "text": "Health is ..."}])
    assert citations.knowledge_base_lookup({"kind": "attribution", "name": "the World Health Organization",
                                            "value": "the World Health Organization"}) is None
