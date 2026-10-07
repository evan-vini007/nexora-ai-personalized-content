"""
Load learner data into NEXORA's local learner store (data/learners.db).

    python tools/ingest_learning_data.py --students students.csv \\
        --assessments assessments.csv --engagement engagement.csv \\
        --content content.csv --topics topics.csv --source amypo

Any subset of files may be given. Columns (case-insensitive; common
aliases accepted, see backend/ingest.py):

  students     student_id, cohort, grade, enrolled_at, level, preferred_format,
               learning_style, minutes_per_day
  assessments  student_id, topic_id or content_id, score, max_score, attempt, timestamp
  engagement   student_id, content_id, event_type (view/start/complete/skip/like),
               time_spent_s, timestamp
  content      content_id, title, topic_id, subtopic, difficulty (0-1 or 1-5),
               format, duration_min, learning_outcome, prerequisites
  topics       topic_id, name, subject, prerequisites (comma separated topic ids)

The data stays on this computer. Prints what was loaded and every
dropped row's reason.
"""

import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "backend"))

import ingest  # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    for name in ("students", "assessments", "engagement", "content", "topics"):
        parser.add_argument(f"--{name}")
    parser.add_argument("--source", default="dataset", help="label stored with every row")
    args = parser.parse_args()
    report = ingest.ingest(students=args.students, assessments=args.assessments,
                           engagement=args.engagement, content=args.content, topics=args.topics,
                           source=args.source)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
