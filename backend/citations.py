# ============================================================
# NEXORA - CITATION AND REFERENCE VERIFICATION (PS2)
# ============================================================
#
# PS2 asks the detector to find incorrect or fabricated references and
# citations. A response can cite in five ways, and each is found here:
#
#   url           https://example.org/page, www.example.org
#   doi           doi:10.1038/nature12373, https://doi.org/10.1038/...
#   author_year   (Smith, 2019), (Smith et al., 2019), (Smith & Lee, 2019),
#                 Smith et al. (2019)
#   numeric       [1], [2, 3], [1-3] markers, with a reference list
#                 ("References" heading or lines opening with "[n] ")
#   attribution   "according to X", "a study by X found", "as reported by X"
#
# Each citation gets one status:
#
#   verified      the cited source was found (in the request's
#                 source_context or the local knowledge base) and the
#                 statement attached to it is supported, or nothing is
#                 attached to it to check
#   unverified    the source could not be found. NEXORA works offline: it
#                 cannot prove that a real paper or page does not exist,
#                 so "not found" is UNCERTAIN, never "fabricated", and it
#                 adds nothing to the hallucination probability
#   malformed     the reference cannot be right as written: a DOI that
#                 breaks the DOI syntax, a URL with an impossible host,
#                 a publication year in the future, a [n] marker whose
#                 entry is missing from the reference list the response
#                 gives. These are certain from the text alone
#   contradicted  the cited source was found, and the statement attached
#                 to the citation is contradicted by evidence from that
#                 same source
#
# False positives cost more than misses (PS2 penalises flagging correct
# statements), so the rules are narrow:
#   - only syntax that cannot be valid is "malformed": an unusual but
#     well-formed DOI or URL is merely unverified;
#   - a [n] marker in a response with no reference list at all is
#     unverified (pasted encyclopedia text keeps its [n] marks), not
#     malformed; only a list that lacks the entry makes it malformed;
#   - years are malformed only when after the current year (historic
#     sources such as "(Euclid, 300 BC)" are not matched at all);
#   - "contradicted" needs the claim's own verifier verdict to be
#     CONTRADICTED by a passage from the cited source.
#
# Code blocks and inline code are ignored (arr[1] is not a citation).

import datetime
import re

# ------------------------------------------------------------
# PATTERNS
# ------------------------------------------------------------

URL = re.compile(r"\b(?:https?://|www\.)[^\s<>\"'`\]]+", re.IGNORECASE)
# A DOI candidate: anything after an explicit "doi:" / doi.org prefix
# (checked for syntax below), or a bare DOI that already looks valid
# ("10.5 seconds" and "10.12/3" are numbers, never DOIs).
DOI = re.compile(r"(?:\bdoi:\s*|\bhttps?://(?:dx\.)?doi\.org/)([^\s<>\"'`]+)"
                 r"|(?<![\w./])(10\.\d{4,9}(?:\.\d+)*/[^\s<>\"'`]+)", re.IGNORECASE)
# The DOI syntax (Crossref): "10." + a registrant code of 4-9 digits
# (optionally with dot-separated sub-codes) + "/" + a non-empty suffix.
DOI_VALID = re.compile(r"^10\.\d{4,9}(?:\.\d+)*/\S+$")

# An author is a capitalised name that is not a month or season: "(June
# 2031)" is a date, not a citation. The comma is required unless "et al."
# is there, so "(Python 3)" or "(Windows 2000)" are never citations.
_NAME = (r"(?!(?:January|February|March|April|May|June|July|August|September|October|November|"
         r"December|Spring|Summer|Autumn|Fall|Winter|Version|Since|Circa|Around|Released|Updated)\b)"
         r"[A-Z][A-Za-z'’\-]+")
AUTHOR_YEAR = re.compile(
    r"\((" + _NAME + r"(?:\s+et\s+al\.?,?|(?:\s+(?:and|&)\s+" + _NAME + r")?,))"
    r"\s+(\d{4})[a-z]?(?:,\s*(?:p|pp)\.\s*\d+(?:[-–]\d+)?)?\)")
NARRATIVE_AUTHOR_YEAR = re.compile(
    r"\b(" + _NAME + r"\s+(?:et\s+al\.?|(?:and|&)\s+" + _NAME + r"))\s+\((\d{4})[a-z]?\)")

LIST_VALUE = re.compile(r"\b(?:array|list|lists|vector|matrix|tuple|set|output|outputs|input|inputs|returns?|"
                        r"prints?|gives|becomes|is|are|equals|contains?|index|element|elements)\s*$",
                        re.IGNORECASE)
NUMERIC = re.compile(r"(?<![\w\]\[])\[(\d{1,3}(?:\s*[,–-]\s*\d{1,3})*)\](?!\()")
REFERENCE_HEADING = re.compile(
    r"^\s*(?:#+\s*|\*\*)?(references|sources|bibliography|works cited|citations|further reading)"
    r"\s*:?\s*(?:\*\*)?\s*:?\s*$", re.IGNORECASE)
ENTRY_BRACKET = re.compile(r"^\s*(?:[-*]\s*)?\[(\d{1,3})\]\s+(\S.*)$")
ENTRY_NUMBER = re.compile(r"^\s*(\d{1,3})[.)]\s+(\S.*)$")

# "according to X" / "as reported by X" / "a (2019) study by X (found)".
# X must be a name (capitalised words, optionally "the ... of ...") or a
# reference to the provided material ("the source", "the text").
_ENTITY = (r"((?:[Tt]he\s+)?(?:[A-Z][\w.&'’-]*|[A-Z]{2,})(?:\s+(?:of|for|on|and|the|de|van|von|"
           r"[A-Z][\w.&'’-]*))*)")
_MATERIAL = (r"([Tt]he\s+(?:provided\s+|given\s+|above\s+)?(?:source\s+(?:context|text|material)|"
             r"source|text|passage|context|document|article|reference|material)s?\b)")
ATTRIBUTION = re.compile(
    r"\b(?i:according\s+to|as\s+(?:reported|stated|noted|described|shown)\s+by|"
    r"(?:an?\s+|the\s+)?(?:\d{4}\s+)?(?:study|report|survey|paper|review|analysis|article)\s+"
    r"(?:by|from|published\s+(?:by|in))|research\s+(?:by|from))\s+"
    r"(" + _MATERIAL + r"|" + _ENTITY + r")")

# The tail of an attribution name that is not part of it.
_NAME_TAIL = re.compile(r"(?:\s+(?:of|for|on|and|the|de|van|von))+$")

# URL hosts: labels of letters, digits and hyphens, a dot, an alphabetic TLD.
HOST_LABEL = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")

MATERIAL_WORDS = re.compile(_MATERIAL, re.IGNORECASE)

FENCED = re.compile(r"```.*?(?:```|$)", re.DOTALL)
INLINE_CODE = re.compile(r"`[^`\n]*`")


def _blank(match):
    return re.sub(r"[^\n]", " ", match.group(0))


def _searchable(text):
    """The text with code blanked out, offsets unchanged."""

    return INLINE_CODE.sub(_blank, FENCED.sub(_blank, text or ""))


# ------------------------------------------------------------
# FORMAT CHECKS
# ------------------------------------------------------------

def doi_problem(doi):
    """Why a DOI cannot be valid, or None."""

    doi = doi.rstrip(".,;:")
    if DOI_VALID.match(doi):
        return None
    if "/" not in doi:
        return "a DOI needs a '/' between the registrant code and the item suffix"
    prefix = doi.split("/", 1)[0]
    if not re.match(r"^10\.\d{4,9}(?:\.\d+)*$", prefix):
        return ("a DOI prefix is '10.' followed by a registrant code of 4 to 9 digits; "
                f"'{prefix}' is not")
    return "a DOI needs an item suffix after the '/'"


def url_problem(url):
    """Why a URL cannot be valid, or None."""

    url = url.rstrip(".,;:!?")
    rest = re.sub(r"^https?://", "", url, flags=re.IGNORECASE)
    host = re.split(r"[/?#]", rest, maxsplit=1)[0]
    host = host.rsplit("@", 1)[-1].split(":", 1)[0]
    if not host:
        return "the address has no host name"
    labels = host.split(".")
    if len(labels) < 2:
        return f"'{host}' is not a host name (no domain ending)"
    if any(not HOST_LABEL.match(label) for label in labels):
        return f"'{host}' is not a valid host name (empty or invalid part)"
    if not re.match(r"^[A-Za-z]{2,24}$", labels[-1]) and not host.replace(".", "").isdigit():
        return f"'{labels[-1]}' is not a domain ending"
    return None


def year_problem(year, now_year=None):
    now_year = now_year or datetime.date.today().year
    if int(year) > now_year:
        return f"the year {year} is in the future, so no such source can have been published"
    return None


# ------------------------------------------------------------
# FINDING CITATIONS
# ------------------------------------------------------------

def reference_list(text):
    """
    {number: (entry_text, start, end)} and the character span of the list,
    or ({}, None) when the response gives no reference list. Entries are
    numbered lines under a "References"/"Sources" heading, or lines that
    open with "[n] " anywhere.
    """

    entries = {}
    region = None
    offset = 0
    under_heading = False
    for line in text.splitlines(keepends=True):
        stripped = line.strip()
        if REFERENCE_HEADING.match(stripped):
            under_heading = True
            region = region or [offset, offset]
        else:
            match = ENTRY_BRACKET.match(line) or (ENTRY_NUMBER.match(line) if under_heading else None)
            if match:
                number = int(match.group(1))
                start = offset + match.start(2)
                entries.setdefault(number, (match.group(2).strip(), start, offset + len(line.rstrip())))
                region = region or [offset, offset]
                region[1] = offset + len(line)
            elif stripped and under_heading and not entries:
                pass                 # a line of prose right under the heading
            elif stripped:
                under_heading = False
        offset += len(line)
    return entries, (tuple(region) if region and entries else None)


def _expand(numbers):
    found = []
    for part in re.split(r"\s*,\s*", numbers):
        bounds = re.split(r"\s*[–-]\s*", part)
        if len(bounds) == 2 and bounds[0].isdigit() and bounds[1].isdigit():
            low, high = int(bounds[0]), int(bounds[1])
            if 0 < low <= high and high - low <= 20:
                found.extend(range(low, high + 1))
        elif part.isdigit():
            found.append(int(part))
    return found


def _trim_url(url):
    """Trailing punctuation and an unbalanced ")" are not part of a URL."""

    url = url.rstrip(".,;:!?")
    while url.endswith(")") and url.count(")") > url.count("("):
        url = url[:-1].rstrip(".,;:!?")
    return url


def _parts(text, base=0):
    """URL, DOI and author-year citations inside one stretch of text."""

    found = []
    doi_spans = []
    for match in DOI.finditer(text):
        doi = (match.group(1) or match.group(2)).rstrip(".,;:)")
        doi_spans.append((match.start(), match.end()))
        found.append({"kind": "doi", "text": match.group(0).rstrip(".,;:)"), "value": doi,
                      "start": base + match.start(), "end": base + match.start() + len(match.group(0).rstrip(".,;:)"))})
    for match in URL.finditer(text):
        if any(s <= match.start() < e for s, e in doi_spans) or re.search(r"doi\.org/", match.group(0), re.I):
            continue
        url = _trim_url(match.group(0))
        found.append({"kind": "url", "text": url, "value": url,
                      "start": base + match.start(), "end": base + match.start() + len(url)})
    for pattern in (AUTHOR_YEAR, NARRATIVE_AUTHOR_YEAR):
        for match in pattern.finditer(text):
            author = re.sub(r"\s+", " ", match.group(1)).strip().rstrip(",").strip()
            found.append({"kind": "author_year", "text": match.group(0), "value": author,
                          "author": author, "year": match.group(2),
                          "start": base + match.start(), "end": base + match.end()})
    return found


def find(text):
    """
    Every citation in the text, in order:
    [{kind, text, start, end, value, ...}]. Reference-list entries are
    reported once each as kind "numeric" (with "entry"); inline [n]
    markers point at them (or are reported alone when the entry is
    missing).
    """

    raw = text or ""
    text = _searchable(raw)
    entries, region = reference_list(text)

    def in_list(position):
        return region is not None and region[0] <= position < region[1]

    citations = []

    # inline URLs, DOIs and author-year references outside the list
    for part in _parts(text):
        if not in_list(part["start"]):
            citations.append(part)

    # attributions
    for match in ATTRIBUTION.finditer(text):
        if in_list(match.start()):
            continue
        name = match.group(1)
        if not MATERIAL_WORDS.fullmatch(name):
            name = _NAME_TAIL.sub("", name)
            if re.match(r"^the\s+", name, re.IGNORECASE) and len(name.split()) == 1:
                continue
        name = name.strip()
        if len(re.sub(r"^the\s+", "", name, flags=re.IGNORECASE)) < 2:
            continue
        end = match.start(1) + len(name)
        citations.append({"kind": "attribution", "text": raw[match.start():end], "value": name,
                          "name": name, "start": match.start(), "end": end})

    # numeric markers and the list entries they point at
    markers = {}
    for match in NUMERIC.finditer(text):
        if in_list(match.start()):
            continue
        # "x = [1, 2]", "the list [3, 1, 2]", "returns [1]" are values, not references
        before = text[max(0, match.start() - 30):match.start()].rstrip()
        if (before and before[-1] in "=([{:,") or LIST_VALUE.search(before):
            continue
        for number in _expand(match.group(1)):
            markers.setdefault(number, []).append((match.start(), match.end(), match.group(0)))

    for number, places in sorted(markers.items()):
        if number not in entries:
            start, end, marker = places[0]
            citations.append({"kind": "numeric", "text": marker, "value": str(number), "number": number,
                              "entry": None, "start": start, "end": end,
                              "has_list": bool(entries), "markers": len(places)})
    for number, (entry, start, end) in sorted(entries.items()):
        marker = (markers.get(number) or [None])[0]
        citations.append({"kind": "numeric", "text": f"[{number}] {entry}", "value": str(number),
                          "number": number, "entry": entry, "start": start, "end": end,
                          "has_list": True, "cited_at": marker[0] if marker else None,
                          "parts": _parts(entry, start)})

    citations.sort(key=lambda c: c["start"])
    return citations


PAREN_LINK = re.compile(r"\s*\(\s*(?:see\s+)?(?:https?://|www\.|doi:)[^)]*\)", re.IGNORECASE)
MARKER = re.compile(r"\s*(?<![\w\]\[])\[\d{1,3}(?:\s*[,–-]\s*\d{1,3})*\](?!\()")


def strip_markers(sentence):
    """
    A claim without its citation marks ("... in 1991 [2]." -> "... in 1991."),
    for the NLI model: a marker or "(Smith, 2019)" is not part of what the
    sentence states and only distracts the model. Prose attributions
    ("according to X") stay.
    """

    text = MARKER.sub("", sentence or "")
    text = AUTHOR_YEAR.sub("", text)
    text = PAREN_LINK.sub("", text)
    text = re.sub(r"\s+([.,;:!?])", r"\1", text)
    return re.sub(r"\s{2,}", " ", text).strip()


# ------------------------------------------------------------
# EXISTENCE: SOURCE CONTEXT AND THE LOCAL KNOWLEDGE BASE
# ------------------------------------------------------------

def _norm_url(url):
    url = re.sub(r"^https?://", "", url.strip().rstrip("/.,;:"), flags=re.IGNORECASE)
    return re.sub(r"^www\.", "", url).lower()


def _wiki_title(url):
    match = re.search(r"wikipedia\.org/wiki/([^?#]+)", url, re.IGNORECASE)
    if not match:
        return None
    from urllib.parse import unquote
    return unquote(match.group(1)).replace("_", " ").strip()


def _surname(author):
    return re.split(r"\s+(?:et\s+al\.?|and|&)\b", author)[0].strip()


def _mentions(passage_text, words):
    text = passage_text.lower()
    return all(re.search(r"(?<!\w)" + re.escape(w.lower()) + r"(?!\w)", text) for w in words if w)


def _source(passage, how):
    return {
        "title": passage.get("title") or passage.get("heading"),
        "source": passage.get("source_label"),
        "origin": passage.get("origin"),
        "doc_id": passage.get("doc_id"),
        "chunk_id": passage.get("chunk_id"),
        "url": passage.get("url"),
        "how": how,
    }


def in_context(citation, passages):
    """The source_context passage that contains the cited source, or None."""

    kind = citation["kind"]
    for passage in passages or []:
        body = f"{passage.get('title') or ''} {passage.get('text') or ''}"
        if kind == "url":
            if _norm_url(citation["value"]) in _norm_url(body) or _norm_url(citation["value"]) in body.lower():
                return _source(passage, "the URL appears in the source context")
        elif kind == "doi":
            if citation["value"].lower() in body.lower():
                return _source(passage, "the DOI appears in the source context")
        elif kind == "author_year":
            if _mentions(body, [_surname(citation["author"]), citation["year"]]):
                return _source(passage, "the author and year appear in the source context")
        elif kind == "attribution":
            if MATERIAL_WORDS.fullmatch(citation["name"]):
                return _source(passage, "the response cites the provided material")
            name = re.sub(r"^the\s+", "", citation["name"], flags=re.IGNORECASE)
            if _mentions(body, [name]):
                return _source(passage, "the cited name appears in the source context")
    return None


# a single capitalised word is taken as a surname: "according to Wikipedia"
# then stays unverified, the safe side
PERSON = re.compile(r"(?i:\bet\s+al\b|\b(dr|prof|professor|mr|mrs|ms)\b\.?)|^[A-Z][a-z]+(\s+(and|&)\s+[A-Z][a-z]+)?$")


def _names_a_person(name):
    """'Smith et al.', 'Dr. Smith', 'Smith', 'Smith and Jones': people, not titles."""
    return bool(PERSON.search(name.strip().rstrip(".,")))


def _same_title(title, name):
    """The article's title (without a "(disambiguation)" part) is the cited name."""
    base = re.sub(r"\s*\(.*?\)\s*$", "", str(title or "")).strip().lower()
    return bool(base) and base == name.strip().rstrip(".,").lower()


def knowledge_base_lookup(citation):
    """
    The local knowledge base's document for a cited source, or None:
    an exact URL match, or an article titled after a Wikipedia URL, the
    cited name or the cited author. The knowledge base holds curated notes,
    Simple English Wikipedia and uploaded documents; it has no DOIs.
    """

    import evidence as evidence_layer

    kind = citation["kind"]
    try:
        if kind == "url":
            wanted = _norm_url(citation["value"])
            with evidence_layer.get_store().connect() as db:
                for row in db.execute("SELECT doc_id, title, origin, source_label, url FROM documents "
                                      "WHERE url LIKE ? LIMIT 20", (f"%{wanted.split('/', 1)[-1][-60:]}%",)):
                    if row["url"] and _norm_url(row["url"]) == wanted:
                        return _source(dict(row), "the URL is a document of the local knowledge base")
            title = _wiki_title(citation["value"])
            names = [title] if title else []
        elif kind == "attribution":
            name = re.sub(r"^the\s+", "", citation["name"], flags=re.IGNORECASE)
            # a person ("Smith et al.", "Dr. Smith") is not an article: like a
            # bare surname, it would match unrelated titles ("Smith (metalwork)")
            names = [] if _names_a_person(name) else [name]
        elif kind == "author_year":
            names = []          # a surname alone names too many articles to be evidence of a paper
        else:
            names = []
        for name in names:
            found = evidence_layer.title_passages(name, name, k=1)
            # only an article titled exactly after the cited name counts
            if found and _same_title(found[0].get("title"), name):
                return _source(found[0], f"the knowledge base has an article titled \"{found[0].get('title')}\"")
    except Exception:  # noqa: BLE001 - no index, no lookup: the citation stays unverified
        return None
    return None


# ------------------------------------------------------------
# CHECKING
# ------------------------------------------------------------

def _attached_claim(citation, claims, text):
    """The claim whose sentence holds the citation (or its first marker)."""

    from trust import _locate      # same locating rule as the flagged spans

    position = citation.get("cited_at", citation["start"])
    if position is None:
        return None
    for claim in claims or []:
        start, end = _locate(text, claim.get("source_sentence") or claim.get("text"))
        if start is not None and start <= position <= end + 1:
            return claim
    return None


def _from_source(claim, matched):
    """Whether the claim's deciding evidence came from the matched source."""

    evidence = claim.get("evidence") or {}
    if matched.get("origin") == "request" and str(evidence.get("chunk_id") or "").startswith("context-"):
        return matched.get("chunk_id") in (None, evidence.get("chunk_id")) or matched.get("how", "").startswith(
            "the response cites the provided material")
    if matched.get("doc_id") and evidence.get("doc_id") == matched.get("doc_id"):
        return True
    title = (matched.get("title") or "").lower()
    heading = (evidence.get("heading") or "").lower()
    return bool(title) and (heading == title or heading.startswith(title + " >"))


def _format_problem(citation, now_year):
    kind = citation["kind"]
    if kind == "doi":
        return doi_problem(citation["value"])
    if kind == "url":
        return url_problem(citation["value"])
    if kind == "author_year":
        return year_problem(citation["year"], now_year)
    if kind == "numeric" and citation.get("entry") is None and citation.get("has_list"):
        return (f"the marker [{citation['number']}] has no entry in the response's reference list")
    if kind == "numeric" and citation.get("entry"):
        for part in citation.get("parts") or []:
            problem = _format_problem(part, now_year)
            if problem:
                return f"its {part['kind'].replace('_', '-')} reference is malformed: {problem}"
        years = re.findall(r"(?<!\d)((?:1[5-9]|2\d)\d\d)(?!\d)", citation["entry"])
        future = [y for y in years if year_problem(y, now_year)]
        if future:
            return year_problem(future[0], now_year)
    return None


def check(text, passages=(), claims=(), lookup=None, now_year=None):
    """
    The citations of a response with their status (see the header):
    [{text, kind, status, reason, matched_source, start, end, claim_id,
      confidence}]. passages: the request's source_context passages;
    lookup: the knowledge-base lookup (knowledge_base_lookup) or None for
    none; claims: the verified claims, for "contradicted".
    """

    results = []
    for citation in find(text):
        entry = {"text": citation["text"], "kind": citation["kind"], "start": citation["start"],
                 "end": citation["end"], "status": "unverified", "reason": "", "matched_source": None,
                 "claim_id": None, "confidence": None}
        claim = _attached_claim(citation, claims, text or "")
        if claim is not None:
            entry["claim_id"] = claim.get("id")

        problem = _format_problem(citation, now_year)
        if problem:
            entry.update(status="malformed", confidence=1.0,
                         reason=f"This reference cannot be correct as written: {problem}.")
            results.append(entry)
            continue

        if citation["kind"] == "numeric" and citation.get("entry") is None:
            entry["reason"] = (f"The text cites [{citation['number']}] but gives no reference list, so the "
                               "source cannot be checked. Not found is not the same as false.")
            results.append(entry)
            continue

        probes = citation.get("parts") or [citation] if citation["kind"] == "numeric" else [citation]
        matched = None
        for probe in probes:
            matched = in_context(probe, passages) or (lookup(probe) if lookup else None)
            if matched:
                break
        if citation["kind"] == "numeric" and not matched and citation.get("entry"):
            # the entry's own title words in the source context
            words = [w for w in re.findall(r"[A-Za-z]{5,}", citation["entry"])][:6]
            for passage in passages or []:
                if len(words) >= 3 and _mentions(passage.get("text") or "", words):
                    matched = _source(passage, "the reference entry's words appear in the source context")
                    break

        if not matched:
            entry["reason"] = ("The cited source was not found in the source context or the local knowledge "
                               "base. NEXORA works offline and cannot prove it does not exist, so it is "
                               "unverified, not judged fabricated.")
            results.append(entry)
            continue

        entry["matched_source"] = matched.get("title") or matched.get("url") or matched.get("source")
        status = (claim or {}).get("status")
        if claim is not None and status == "CONTRADICTED" and _from_source(claim, matched):
            entry.update(status="contradicted", confidence=claim.get("contradiction_score"),
                         reason=(f"The cited source ({entry['matched_source']}) was found, and it contradicts "
                                 f"the statement attributed to it: \"{(claim.get('evidence') or {}).get('text', '')}\"."))
        elif claim is None or status in ("SUPPORTED", "LIKELY_SUPPORTED"):
            entry.update(status="verified", confidence=claim.get("support_score") if claim else None,
                         reason=f"The cited source was found ({matched.get('how')})"
                                + (" and supports the statement." if claim else "."))
        else:
            entry["reason"] = (f"The cited source was found ({matched.get('how')}), but it does not confirm "
                               "the statement attributed to it; unverified, not judged false.")
        results.append(entry)

    return results
