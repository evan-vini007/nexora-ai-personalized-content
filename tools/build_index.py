"""
Build or update Nexora's evidence index.

    # index knowledge/curated and knowledge/user (also happens on app start)
    python tools/build_index.py

    # additionally import a Wikipedia dump
    python tools/build_index.py --wikipedia D:/data/simplewiki-latest-pages-articles.xml.bz2

    # show what is indexed
    python tools/build_index.py --stats
"""

import argparse
import os
import sys
import time

sys.path.insert(
    0,
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "backend")
)

import config  # noqa: E402
from evidence import EvidenceStore, sync_knowledge  # noqa: E402
from evidence.wikipedia import import_dump  # noqa: E402


def main():

    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--wikipedia", metavar="DUMP",
                        help="MediaWiki XML dump (.xml or .xml.bz2) to import")
    parser.add_argument("--limit", type=int,
                        help="import at most this many Wikipedia articles")
    parser.add_argument("--stats", action="store_true",
                        help="only print index statistics")
    args = parser.parse_args()

    store = EvidenceStore(config.INDEX_PATH)
    print(f"Index: {config.INDEX_PATH}")

    if not args.stats:
        started = time.time()
        print("Syncing knowledge/ folders ...")
        print(" ", sync_knowledge(store))

        if args.wikipedia:
            print(f"Importing {args.wikipedia} ...")
            print(" ", import_dump(store, args.wikipedia, limit=args.limit))

        print(f"Done in {time.time() - started:.1f} s")

    stats = store.stats()
    print(f"{stats['documents']:,} documents, {stats['chunks']:,} chunks")
    for source in stats["sources"]:
        print(f"  {source['source_label']}: {source['documents']:,} documents, "
              f"{source['chunks']:,} chunks")


if __name__ == "__main__":
    main()
