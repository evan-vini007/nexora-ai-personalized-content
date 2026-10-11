# ============================================================
# NEXORA - INTERACTION HISTORY
# ============================================================
#
# Every completed question is saved once, by the server, together with
# everything the pipeline returned (answer, claims, verification,
# corrections, code/maths checks, reliability). Reopening an interaction
# shows exactly what was produced then; nothing is regenerated.
#
# Storage: one SQLite file (config.HISTORY_PATH). The full result is
# kept as JSON; the columns next to it are what the history list and
# search need, so listing never parses the large JSON.
#
# Every interaction belongs to one learner (owner, see identity.py): it is
# listed, opened, updated and deleted only by that learner.

import json
import os
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone

import config
import identity

_lock = threading.Lock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS interactions (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    question TEXT NOT NULL,
    level TEXT,
    style TEXT,
    interests TEXT,
    intent TEXT,
    model TEXT,
    reliability_score INTEGER,
    verification_confidence INTEGER,
    risk_level TEXT,
    claims_total INTEGER,
    contradicted INTEGER,
    result TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS interactions_created ON interactions (created_at DESC);
"""

LIST_COLUMNS = (
    "id", "created_at", "question", "level", "style", "interests", "intent",
    "model", "reliability_score", "verification_confidence", "risk_level",
    "claims_total", "contradicted",
)

MAX_LIST = 500


@contextmanager
def _connect():
    """A connection that commits on success and is always closed."""

    path = config.HISTORY_PATH
    os.makedirs(os.path.dirname(path), exist_ok=True)
    connection = sqlite3.connect(path, timeout=10)
    connection.row_factory = sqlite3.Row
    try:
        connection.executescript(SCHEMA)
        identity.ensure_owner_column(connection, path, ("interactions",))
        yield connection
        connection.commit()
    finally:
        connection.close()


def _summary_row(row):
    item = {key: row[key] for key in LIST_COLUMNS}
    item["interests"] = json.loads(item["interests"] or "[]")
    return item


def _summary(result):
    """The list/search columns of an interaction (its selected level)."""

    reliability = result.get("reliability") or {}
    preferences = result.get("preferences") or {}
    claims = (result.get("claims") or {}).get("claims", [])

    return {
        "question": str(result.get("topic", "")).strip(),
        "level": preferences.get("level"),
        "style": preferences.get("style"),
        "interests": json.dumps(preferences.get("interests") or []),
        "intent": (result.get("understanding") or {}).get("intent"),
        "model": (result.get("generator") or {}).get("model")
                 or (result.get("generator") or {}).get("backend"),
        "reliability_score": reliability.get("reliability_score"),
        "verification_confidence": reliability.get("verification_confidence"),
        "risk_level": reliability.get("risk_level"),
        "claims_total": len(claims),
        "contradicted": sum(1 for c in claims if c.get("status") == "CONTRADICTED"),
    }


def save(result):
    """
    Stores one interaction (the body returned to the client) and returns
    {"id", "created_at"}.
    """

    record = {
        "id": uuid.uuid4().hex,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "owner": identity.current(),
        **_summary(result),
    }

    stored = {**result, "interaction_id": record["id"], "created_at": record["created_at"]}

    with _lock, _connect() as connection:
        connection.execute(
            f"INSERT INTO interactions ({', '.join(record)}, result) "
            f"VALUES ({', '.join('?' for _ in record)}, ?)",
            (*record.values(), json.dumps(stored, ensure_ascii=False)),
        )

    return {"id": record["id"], "created_at": record["created_at"]}


def update(interaction_id, result):
    """
    Replaces the stored result of an existing interaction (more learning
    levels finished). Its id and creation time stay the same.
    Returns False if the interaction no longer exists (it was deleted
    meanwhile; it is not recreated).
    """

    summary = _summary(result)

    with _lock, _connect() as connection:
        row = connection.execute(
            "SELECT created_at FROM interactions WHERE id = ? AND owner = ?", (interaction_id, identity.current())
        ).fetchone()
        if row is None:
            return False
        stored = {**result, "interaction_id": interaction_id, "created_at": row["created_at"]}
        connection.execute(
            f"UPDATE interactions SET {', '.join(f'{k} = ?' for k in summary)}, result = ? WHERE id = ? AND owner = ?",
            (*summary.values(), json.dumps(stored, ensure_ascii=False), interaction_id, identity.current()),
        )
    return True


def list_interactions(query="", limit=MAX_LIST):
    """Newest first; query matches the question text (case-insensitive)."""

    limit = max(1, min(int(limit), MAX_LIST))
    sql = f"SELECT {', '.join(LIST_COLUMNS)} FROM interactions WHERE owner = ?"
    params = [identity.current()]

    words = query.split()
    if words:
        sql += " AND " + " AND ".join("question LIKE ? ESCAPE '\\'" for _ in words)
        params += [
            "%" + w.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            for w in words
        ]

    sql += " ORDER BY created_at DESC, rowid DESC LIMIT ?"
    params.append(limit)

    with _lock, _connect() as connection:
        rows = connection.execute(sql, params).fetchall()
        total = connection.execute("SELECT COUNT(*) FROM interactions WHERE owner = ?",
                                   (identity.current(),)).fetchone()[0]

    return {"items": [_summary_row(r) for r in rows], "total": total}


def get(interaction_id):
    """The full saved result, or None (also when it belongs to another learner)."""

    with _lock, _connect() as connection:
        row = connection.execute(
            "SELECT result FROM interactions WHERE id = ? AND owner = ?", (interaction_id, identity.current())
        ).fetchone()

    return json.loads(row["result"]) if row else None


def delete(interaction_id):
    with _lock, _connect() as connection:
        return connection.execute(
            "DELETE FROM interactions WHERE id = ? AND owner = ?", (interaction_id, identity.current())
        ).rowcount > 0


def clear():
    with _lock, _connect() as connection:
        return connection.execute("DELETE FROM interactions WHERE owner = ?", (identity.current(),)).rowcount
