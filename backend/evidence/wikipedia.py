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
import re
import xml.etree.ElementTree as ElementTree

from evidence.documents import Document


LICENSE = "CC BY-SA 4.0"
MIN_WORDS = 60


def _strip_nested(text, open_token, close_token):
    """Removes {{...}} / {|...|} blocks, including nested ones."""

    out = []
    depth = 0
    i = 0

    while i < len(text):
        if text.startswith(open_token, i):
            depth += 1
            i += len(open_token)
        elif depth and text.startswith(close_token, i):
            depth -= 1
            i += len(close_token)
        else:
            if depth == 0:
                out.append(text[i])
            i += 1

    return "".join(out)


def _strip_links_with_prefix(text, prefixes):
    """Removes [[File:...]]-style links, which may contain nested links."""

    pattern = re.compile(r"\[\[(" + "|".join(prefixes) + r"):", re.IGNORECASE)

    while True:
        match = pattern.search(text)
        if not match:
            return text

        depth = 0
        i = match.start()
        while i < len(text):
            if text.startswith("[[", i):
                depth += 1
                i += 2
            elif text.startswith("]]", i):
                depth -= 1
                i += 2
                if depth == 0:
                    break
            else:
                i += 1

        text = text[:match.start()] + text[i:]


def clean_wikitext(text):

    text = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)
    text = re.sub(r"<ref[^>]*/>", "", text)
    text = re.sub(r"<ref[^>]*>.*?</ref>", "", text, flags=re.DOTALL)
    text = _strip_nested(text, "{{", "}}")
    text = _strip_nested(text, "{|", "|}")
    text = _strip_links_with_prefix(
        text, ["File", "Image", "Category", "Media"]
    )

    # [[target|label]] -> label, [[target]] -> target
    text = re.sub(r"\[\[[^\]|]*\|([^\]]*)\]\]", r"\1", text)
    text = re.sub(r"\[\[([^\]]*)\]\]", r"\1", text)
    # [http://url label] -> label
    text = re.sub(r"\[https?://\S+\s+([^\]]*)\]", r"\1", text)
    text = re.sub(r"\[https?://\S+\]", "", text)

    text = re.sub(r"'{2,}", "", text)
    text = re.sub(r"<[^>]+>", "", text)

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
