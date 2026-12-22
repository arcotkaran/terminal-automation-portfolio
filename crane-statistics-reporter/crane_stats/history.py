"""Optional SQLite history of counter readings."""

import sqlite3
from contextlib import closing

SCHEMA = """
CREATE TABLE IF NOT EXISTS readings (
    crane     TEXT NOT NULL,
    counter   TEXT NOT NULL,
    read_at   TEXT NOT NULL,  -- UTC, ISO 8601 with milliseconds
    raw_value REAL NOT NULL,  -- unit used by the log
    PRIMARY KEY (crane, counter, read_at)
)
"""


def save_history(path, latest):
    """Store the latest readings and return how many rows were added.

    A reading is stored only if its value differs from the stored reading just
    before it in time, so unchanged counters and repeated runs add no rows.
    """
    added = 0
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(SCHEMA)
        for (crane, counter), reading in sorted(latest.items(), key=lambda item: item[0]):
            read_at = reading.timestamp.isoformat(timespec="milliseconds")
            previous = db.execute(
                "SELECT raw_value FROM readings WHERE crane = ? AND counter = ? AND read_at <= ?"
                " ORDER BY read_at DESC LIMIT 1",
                (crane, counter, read_at),
            ).fetchone()
            if previous is None or previous[0] != reading.value:
                added += db.execute(
                    "INSERT OR IGNORE INTO readings VALUES (?, ?, ?, ?)",
                    (crane, counter, read_at, reading.value),
                ).rowcount
    return added
