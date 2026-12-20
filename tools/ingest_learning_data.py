"""
Load learner data into NEXORA's local learner store (data/learners.db).

    # the PS4 export, by its official file names, from one folder
    python tools/ingest_learning_data.py --dir path/to/export --source amypo --dry-run
    python tools/ingest_learning_data.py --dir path/to/export --source amypo

    # or file by file (any subset)
    python tools/ingest_learning_data.py --students students.csv \\
        --assessments assessment_scores.csv --engagement engagement_logs.csv \\
        --content content_catalog.csv --topic-mastery topic_mastery.csv --source amypo

Files (columns case-insensitive; common aliases accepted, see backend/ingest.py):

  students.csv           student_id, cohort, grade, enrollment_date (or enrolled_at),
                         level, preferred_format, learning_style, minutes_per_day
  content_catalog.csv    content_id, title, topic (or topic_id), subtopic,
  (content.csv)          difficulty (1-5; 0-1 and 1-10 also read), format,
                         duration_minutes (or duration_min), learning_outcome, prerequisites
  assessment_scores.csv  student_id, content_id and/or topic_id, score, max_score,
  (assessments.csv)      attempt_number, timestamp, kind (quiz/assignment/...)
  engagement_logs.csv    student_id, content_id, event_type (view/start/complete/skip/
  (engagement.csv)       like and synonyms), timestamp, time_spent_seconds
  topic_mastery.csv      student_id, topic_id, mastery_level (0-1), last_updated
                         -> a reference table for evaluation only; never used as mastery
  topics.csv             topic_id, name, subject, prerequisites (comma separated topic ids)

--dry-run checks and counts everything and writes nothing. The data stays
on this computer. Prints what was loaded, every dropped row's reason and
the first rejected rows (file, row number, reason).
"""

import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "backend"))

import ingest  # noqa: E402
import learner_store as store  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--dir", help="a folder with the export's files (official names)")
    for name in ("students", "assessments", "engagement", "content", "topics", "topic-mastery"):
        parser.add_argument(f"--{name}")
    parser.add_argument("--source", default="dataset", help="label stored with every row")
    parser.add_argument("--dry-run", action="store_true", help="check and count only; nothing is written")
    parser.add_argument("--scale", choices=sorted(ingest.SCALES), help="the content file's difficulty scale "
                        "(read from the values when not given)")
    parser.add_argument("--replace-catalog", action="store_true",
                        help="the content file replaces the store's catalog instead of adding to it")
    parser.add_argument("--rejected", type=int, default=20, help="rejected rows to print (0: none)")
    parser.add_argument("--purge", metavar="SOURCE",
                        help="delete an imported dataset (its learners and every row loaded with this "
                             "source label), then VACUUM; 'app' (NEXORA's own learners) is refused")
    args = parser.parse_args(argv)

    if args.purge:
        report = {"purged_source": args.purge, "deleted": store.purge_source(args.purge)}
        print(json.dumps(report, indent=2))
        return report

    files = ingest.find_files(args.dir) if args.dir else {}
    for kind in ("students", "assessments", "engagement", "content", "topics", "topic_mastery"):
        if getattr(args, kind):
            files[kind] = getattr(args, kind)
    if not files:
        parser.error("no input files (give --dir or file options)")
    report = ingest.ingest(**files, source=args.source, dry_run=args.dry_run, scale=args.scale,
                           replace_catalog=args.replace_catalog)
    report["files"] = {kind: os.path.basename(path) for kind, path in files.items()}
    report["rejected"] = report["rejected"][:max(0, args.rejected)]
    print(json.dumps(report, indent=2))
    return report


if __name__ == "__main__":
    main()
