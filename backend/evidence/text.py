# ============================================================
# EVIDENCE - QUERY TERMS
# ============================================================

import re


# Words that say what kind of answer is wanted rather than what it is
# about. They are dropped from search queries.
STOPWORDS = set("""
a about above after again against all also am an and any are as at be because
been before being below between both but by can could did do does doing down
during each either else ever every few for from further get gets give given
had has have having he her here hers him his how however i if in into is it
its itself just let like made make many may me might more most much must my
need no nor not now of off often on once one only or other our out over own
per please same shall she should so some such than that the their them then
there these they this those through to too under until up us use used uses
using very via was we were what when where which while who whom whose why
will with within without would yes yet you your
explain explained explanation describe define definition meaning mean means
tell show write give list simple simply terms term example examples briefly
detail details overview concept concepts basics basic difference differences
compare comparison versus vs work works working happen happens occur occurs
program code implement implementation way ways thing things sometimes
""".split())


def simple_stem(word):
    """
    Light suffix stripping, close enough to SQLite's Porter tokenizer
    for measuring how many query terms a passage contains.
    """

    for suffix, replacement in (
        ("ies", "y"), ("sses", "ss"), ("ing", ""), ("edly", ""),
        ("ed", ""), ("es", ""), ("s", "")
    ):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            return word[: len(word) - len(suffix)] + replacement

    return word


def tokenize(text):
    return re.findall(r"[a-z0-9][a-z0-9+#]*", str(text).lower())


def query_terms(text):
    """Distinct content words of a query, in order."""

    terms = []

    for token in tokenize(text):
        if token in STOPWORDS or len(token) < 2:
            continue
        if token not in terms:
            terms.append(token)

    return terms


def term_coverage(terms, passage):
    """Fraction of query terms (after stemming) present in a passage."""

    if not terms:
        return 0.0

    passage_stems = {simple_stem(t) for t in tokenize(passage)}

    found = sum(1 for t in terms if simple_stem(t) in passage_stems)

    return found / len(terms)
