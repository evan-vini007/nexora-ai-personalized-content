# ============================================================
# EVIDENCE - WIKIPEDIA DUMP IMPORT
# ============================================================
#
# Imports articles from a MediaWiki XML dump, for example
#   simplewiki-latest-pages-articles.xml.bz2
# from https://dumps.wikimedia.org/simplewiki/latest/
#
# The dump is streamed, so memory use stays flat however large it is.
# Wikitext is reduced to plain paragraphs with "##" headings; the
# cleanup is deliberately conservative (templates, tables and
# references are dropped rather than guessed at).

import bz2
import html
import re
import xml.etree.ElementTree as ElementTree

from evidence.documents import Document


LICENSE = "CC BY-SA 4.0"
MIN_WORDS = 60


# Innermost templates / tables: no nested opener inside. Removing them
# repeatedly peels nested blocks from the inside out, entirely inside
# the regex engine (a character loop in Python ran at ~60 articles/s).
INNER_TEMPLATE = re.compile(r"\{\{(?:(?!\{\{|\}\}).)*\}\}", re.DOTALL)
INNER_TABLE = re.compile(r"\{\|(?:(?!\{\||\|\}).)*\|\}", re.DOTALL)


def _strip_nested(text, pattern):
    """Removes {{...}} or {|...|} blocks, including nested ones."""

    while True:
        text, count = pattern.subn("", text)
        if count == 0:
            return text


MEDIA_PREFIX = r"(?:File|Image|Category|Media)"

# An ordinary link with nothing nested inside: [[target]] or
# [[target|label]] -> its label.
PLAIN_LINK = re.compile(
    r"\[\[(?!" + MEDIA_PREFIX + r":)(?:[^\[\]|]*\|)?([^\[\]]*)\]\]",
    re.IGNORECASE
)

# A file or category link once the links inside its caption are gone.
MEDIA_LINK = re.compile(r"\[\[" + MEDIA_PREFIX + r":[^\[\]]*\]\]", re.IGNORECASE)


def _replace_links(text):
    """
    Ordinary links become their text and [[File:...]] / [[Category:...]]
    links are dropped. Inner links are resolved first, so a file link
    whose caption contains links ends up with nothing nested and can be
    removed by a single pattern.
    """

    while True:
        text, plain = PLAIN_LINK.subn(r"\1", text)
        text, media = MEDIA_LINK.subn("", text)
        if plain == 0 and media == 0:
            return text


def clean_wikitext(text):

    text = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)
    text = re.sub(r"<ref[^>]*/>", "", text)
    text = re.sub(r"<ref[^>]*>.*?</ref>", "", text, flags=re.DOTALL)
    text = re.sub(r"<gallery[^>]*>.*?</gallery>", "", text,
                  flags=re.DOTALL | re.IGNORECASE)
    text = _strip_nested(text, INNER_TEMPLATE)
    text = _strip_nested(text, INNER_TABLE)
    text = _replace_links(text)
    # [http://url label] -> label
    text = re.sub(r"\[https?://\S+\s+([^\]]*)\]", r"\1", text)
    text = re.sub(r"\[https?://\S+\]", "", text)

    text = re.sub(r"'{2,}", "", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text).replace("\u00a0", " ")

    lines = []

    for line in text.splitlines():
        stripped = line.strip()

        heading = re.match(r"^(={2,6})\s*(.*?)\s*\1$", stripped)
        if heading:
            name = heading.group(2)
            # Sections that list links or sources are not evidence.
            if name.lower() in ("references", "other websites",
                                "related pages", "external links",
                                "notes", "sources", "further reading"):
                break
            lines.append("#" * len(heading.group(1)) + " " + name)
            continue

        # Remnants of tables, galleries or unbalanced templates.
        if re.match(r"^(\||!|\}\}|\]\]|\{\{)", stripped):
            continue

        stripped = re.sub(r"^[*#:;]+\s*", "- ", stripped) if re.match(r"^[*#:;]", stripped) else stripped
        lines.append(stripped)

    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text)

    return text.strip()


def iter_articles(dump_path, base_url="https://simple.wikipedia.org/wiki/"):
    """Yields Documents for main-namespace, non-redirect articles."""

    opener = bz2.open if dump_path.endswith(".bz2") else open

    with opener(dump_path, "rb") as handle:

        title = None
        namespace = None
        redirect = False

        for event, element in ElementTree.iterparse(handle, events=("end",)):

            tag = element.tag.rsplit("}", 1)[-1]

            if tag == "title":
                title = element.text or ""
            elif tag == "ns":
                namespace = element.text
            elif tag == "redirect":
                redirect = True
            elif tag == "text":
                raw = element.text or ""

                if namespace == "0" and not redirect and title:
                    lowered = raw.lower()
                    is_disambiguation = (
                        "{{disambig" in lowered or "{{disambiguation" in lowered
                    )

                    if not is_disambiguation:
                        body = clean_wikitext(raw)

                        if len(body.split()) >= MIN_WORDS:
                            yield Document(
                                title=title,
                                text=body,
                                origin="wikipedia",
                                source_label="Simple English Wikipedia",
                                path=title,
                                url=base_url + title.replace(" ", "_"),
                                license=LICENSE
                            )

            elif tag == "page":
                title = None
                namespace = None
                redirect = False
                element.clear()


def import_dump(store, dump_path, limit=None, progress_every=5000, log=print):

    added = 0
    seen = 0

    with store.connect() as db:
        for document in iter_articles(dump_path):
            seen += 1
            if store.add_document(document, db):
                added += 1

            if progress_every and seen % progress_every == 0:
                db.commit()
                log(f"  {seen:,} articles processed ({added:,} new or updated)")

            if limit and seen >= limit:
                break

    return {"articles": seen, "added_or_updated": added}
