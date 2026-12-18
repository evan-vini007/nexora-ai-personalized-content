# ============================================================
# EVIDENCE LAYER
# ============================================================
#
# knowledge/<origin>/*.md|txt  ->  chunks  ->  SQLite FTS5 index
#                                               |
#                         question / claim  ->  search()  ->  passages
#
# Knowledge sources are folders under knowledge/. Adding a source is
# adding files to a folder (or registering a new folder in SOURCES).

import os
import threading

import config
from evidence.documents import SUPPORTED_EXTENSIONS, Document, load_document
from evidence.store import EvidenceStore


# origin -> label shown to users for documents without their own
SOURCES = {
    "curated": "Nexora curated notes",
    "user": "Your documents",
}

_store = None
_lock = threading.Lock()


def get_store():
    global _store

    with _lock:
        if _store is None:
            _store = EvidenceStore(config.INDEX_PATH)
            sync_knowledge(_store)

    return _store


def sync_knowledge(store, knowledge_dir=None):
    """
    Brings the index in line with the files under knowledge/:
    new or changed files are (re)indexed, deleted files removed.
    Unchanged files are skipped, so this is cheap on every start.
    """

    knowledge_dir = knowledge_dir or config.KNOWLEDGE_DIR
    report = {"added_or_updated": 0, "unchanged": 0, "removed": 0}

    with store.connect() as db:

        for origin, label in SOURCES.items():

            folder = os.path.join(knowledge_dir, origin)
            seen = set()

            if os.path.isdir(folder):
                for name in sorted(os.listdir(folder)):
                    if not name.lower().endswith(SUPPORTED_EXTENSIONS):
                        continue

                    document = load_document(
                        os.path.join(folder, name), origin, label
                    )
                    seen.add(document.doc_id)

                    if store.add_document(document, db):
                        report["added_or_updated"] += 1
                    else:
                        report["unchanged"] += 1

            report["removed"] += store.remove_missing(origin, seen, db)

    return report


def search(query, k=5, min_coverage=None):
    if min_coverage is None:
        return get_store().search(query, k=k)
    return get_store().search(query, k=k, min_coverage=min_coverage)


def title_passages(name, query, k=3):
    return get_store().title_passages(name, query, k=k)


__all__ = [
    "Document",
    "EvidenceStore",
    "get_store",
    "search",
    "sync_knowledge",
    "title_passages",
]
