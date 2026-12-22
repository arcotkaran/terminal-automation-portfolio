"""All SQLite access.

Errors are raised, not swallowed: an unreadable service log must not look like
"this machine was never serviced".
"""

import sqlite3
from contextlib import contextmanager
from datetime import date, datetime

import pandas as pd

from .config import SPREADER_ID_TAG, database_path, logger

TIMESTAMP_FORMAT = "%Y-%m-%d %H:%M:%S"

SCHEMA = """
CREATE TABLE IF NOT EXISTS crane_stats (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    crane_id TEXT NOT NULL,
    tag_name TEXT NOT NULL,
    tag_value REAL NOT NULL,
    UNIQUE (crane_id, tag_name, timestamp)
);
CREATE INDEX IF NOT EXISTS idx_stats_tag_value ON crane_stats (tag_name, tag_value);

CREATE TABLE IF NOT EXISTS service_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_id TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    task_id TEXT NOT NULL,
    service_date TEXT NOT NULL,
    serviced_at_value REAL,
    serviced_by TEXT,
    duration_hours REAL
);
CREATE INDEX IF NOT EXISTS idx_service_entity ON service_log (entity_type, entity_id, task_id);

CREATE TABLE IF NOT EXISTS maintenance_windows (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_id TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    from_datetime TEXT NOT NULL,
    to_datetime TEXT NOT NULL,
    service_type TEXT,
    task_description TEXT,
    notes TEXT
);

CREATE TABLE IF NOT EXISTS predictions (
    entity_id TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    task_id TEXT NOT NULL,
    current_value REAL,
    service_limit REAL,
    service_interval_days REAL,
    last_service_date TEXT,
    avg_daily_usage REAL,
    remaining_fraction REAL,
    days_remaining INTEGER,
    predicted_date TEXT,
    due_reason TEXT,
    PRIMARY KEY (entity_type, entity_id, task_id)
);

CREATE TABLE IF NOT EXISTS cache_info (
    name TEXT PRIMARY KEY,
    fingerprint TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    hashed_password TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin', 'viewer'))
);
"""

PREDICTION_COLUMNS = (
    "entity_id", "entity_type", "task_id", "current_value", "service_limit",
    "service_interval_days", "last_service_date", "avg_daily_usage",
    "remaining_fraction", "days_remaining", "predicted_date", "due_reason",
)


@contextmanager
def connect():
    """Open a connection, commit on success, roll back on error, always close."""
    conn = sqlite3.connect(database_path(), timeout=10)
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def init_db() -> None:
    database_path().parent.mkdir(parents=True, exist_ok=True)
    with connect() as conn:
        conn.executescript(SCHEMA)


def _text(moment: datetime | date) -> str:
    return moment.strftime(TIMESTAMP_FORMAT)


def _read(query: str, params=(), dates: tuple[str, ...] = ()) -> pd.DataFrame:
    with connect() as conn:
        df = pd.read_sql_query(query, conn, params=params)
    for column in dates:
        df[column] = pd.to_datetime(df[column], format="ISO8601")
    return df


# --- Telemetry -------------------------------------------------------------

def insert_stats(rows) -> int:
    """Insert (timestamp, crane_id, tag_name, value) rows; repeats are ignored."""
    values = [(_text(ts), crane, tag, float(value)) for ts, crane, tag, value in rows]
    with connect() as conn:
        before = conn.total_changes
        conn.executemany(
            "INSERT OR IGNORE INTO crane_stats (timestamp, crane_id, tag_name, tag_value) VALUES (?, ?, ?, ?)",
            values,
        )
        return conn.total_changes - before


def has_stats() -> bool:
    with connect() as conn:
        return conn.execute("SELECT 1 FROM crane_stats LIMIT 1").fetchone() is not None


def get_counter_readings(tag_name: str, crane_ids: list[str]) -> pd.DataFrame:
    """Raw counter readings of one tag for the given cranes, oldest first."""
    marks = ",".join("?" for _ in crane_ids)
    return _read(
        f"SELECT timestamp, crane_id, tag_value FROM crane_stats "
        f"WHERE tag_name = ? AND crane_id IN ({marks}) ORDER BY timestamp",
        [tag_name, *crane_ids],
        dates=("timestamp",),
    )


def get_spreader_periods(spreader_id: str) -> pd.DataFrame:
    """Stays of a spreader on a crane, oldest first.

    A stay is an unbroken run of reports by one crane: it ends when that crane
    reports a different spreader. Storage time is therefore never part of a
    stay. Stays on two cranes overlap when both report the spreader.
    """
    df = _read(
        """
        SELECT timestamp, crane_id, tag_value FROM crane_stats
        WHERE tag_name = ? AND crane_id IN (
            SELECT crane_id FROM crane_stats WHERE tag_name = ? AND tag_value = ?)
        ORDER BY timestamp
        """,
        (SPREADER_ID_TAG, SPREADER_ID_TAG, float(spreader_id)),
        dates=("timestamp",),
    )
    changed = df["tag_value"] != df.groupby("crane_id")["tag_value"].shift()
    df["run"] = changed.astype(int).groupby(df["crane_id"]).cumsum()
    return (
        df[df["tag_value"] == float(spreader_id)]
        .groupby(["crane_id", "run"], as_index=False)
        .agg(first_seen=("timestamp", "min"), last_seen=("timestamp", "max"))
        .drop(columns="run")
        .sort_values("first_seen", ignore_index=True)
    )


def get_spreader_location_history(spreader_id: str) -> pd.DataFrame:
    """Where a spreader has been, newest first. Gaps between stays are unknown or storage."""
    periods = get_spreader_periods(spreader_id).rename(columns={"first_seen": "from_date", "last_seen": "to_date"})
    periods["duration_days"] = (periods["to_date"] - periods["from_date"]).dt.total_seconds() / 86400
    return periods.sort_values(["to_date", "from_date"], ascending=False, ignore_index=True)


def get_current_carriers() -> dict[str, list[str]]:
    """Cranes whose latest report names each spreader. Two or more is a data conflict."""
    df = _read(
        """
        SELECT crane_id, tag_value FROM (
            SELECT crane_id, tag_value,
                   ROW_NUMBER() OVER (PARTITION BY crane_id ORDER BY timestamp DESC) AS rn
            FROM crane_stats WHERE tag_name = ?
        ) WHERE rn = 1 ORDER BY crane_id
        """,
        (SPREADER_ID_TAG,),
    )
    groups = df.groupby("tag_value")["crane_id"].apply(list)
    return {str(int(value)): cranes for value, cranes in groups.items()}


def find_spreader_conflicts() -> dict[str, list[str]]:
    return {spreader: cranes for spreader, cranes in get_current_carriers().items() if len(cranes) > 1}


# --- Service log -----------------------------------------------------------

def log_service(entity_id, entity_type, task_id, service_date, serviced_at_value, user, duration_hours) -> None:
    insert_service_logs([(entity_id, entity_type, task_id, service_date, serviced_at_value, user, duration_hours)])
    logger.info("Service logged: %s %s, task %s", entity_type, entity_id, task_id)


def insert_service_logs(rows) -> None:
    values = [(str(e), et, t, _text(d), v, by, h) for e, et, t, d, v, by, h in rows]
    with connect() as conn:
        conn.executemany(
            "INSERT INTO service_log (entity_id, entity_type, task_id, service_date, "
            "serviced_at_value, serviced_by, duration_hours) VALUES (?, ?, ?, ?, ?, ?, ?)",
            values,
        )


def get_service_logs() -> pd.DataFrame:
    return _read("SELECT * FROM service_log ORDER BY service_date DESC, id DESC", dates=("service_date",))


def get_last_services() -> dict[tuple[str, str, str], dict]:
    """Latest service per (entity_type, entity_id, task_id)."""
    df = _read(
        """
        SELECT entity_type, entity_id, task_id, service_date, serviced_at_value FROM (
            SELECT *, ROW_NUMBER() OVER (
                PARTITION BY entity_type, entity_id, task_id
                ORDER BY service_date DESC, serviced_at_value DESC) AS rn
            FROM service_log
        ) WHERE rn = 1
        """,
        dates=("service_date",),
    )
    return {
        (r.entity_type, r.entity_id, r.task_id): {
            "service_date": r.service_date.to_pydatetime(),
            "serviced_at_value": None if pd.isna(r.serviced_at_value) else float(r.serviced_at_value),
        }
        for r in df.itertuples()
    }


def delete_service_logs(ids) -> int:
    return _delete("service_log", ids)


# --- Maintenance windows ---------------------------------------------------

def add_maintenance_window(entity_id, entity_type, from_dt, to_dt,
                           service_type=None, task_description=None, notes=None) -> bool:
    """Add a window. Returns False if it overlaps an existing one for that machine.

    Check and insert share one write transaction, so two people booking at the
    same time cannot both succeed.
    """
    if to_dt <= from_dt:
        raise ValueError("A maintenance window must end after it starts")
    start, end = _text(from_dt), _text(to_dt)
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        overlap = conn.execute(
            "SELECT 1 FROM maintenance_windows WHERE entity_type = ? AND entity_id = ? "
            "AND ? < to_datetime AND from_datetime < ? LIMIT 1",
            (entity_type, str(entity_id), start, end),
        ).fetchone()
        if overlap:
            return False
        conn.execute(
            "INSERT INTO maintenance_windows (entity_id, entity_type, from_datetime, to_datetime, "
            "service_type, task_description, notes) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (str(entity_id), entity_type, start, end, service_type, task_description, notes),
        )
    return True


def get_maintenance_windows() -> pd.DataFrame:
    return _read("SELECT * FROM maintenance_windows ORDER BY from_datetime DESC",
                 dates=("from_datetime", "to_datetime"))


def delete_maintenance_windows(ids) -> int:
    return _delete("maintenance_windows", ids)


def _delete(table: str, ids) -> int:
    """table is always one of the constants above, never user input."""
    with connect() as conn:
        return sum(conn.execute(f"DELETE FROM {table} WHERE id = ?", (int(i),)).rowcount for i in ids)


# --- Prediction cache ------------------------------------------------------

def get_input_state() -> str:
    """Changes whenever readings or service records are added or removed."""
    with connect() as conn:
        parts = [
            conn.execute(f"SELECT COUNT(*), COALESCE(MAX(id), 0) FROM {table}").fetchone()
            for table in ("crane_stats", "service_log")
        ]
    return repr(parts)


def get_cached_predictions(fingerprint: str) -> pd.DataFrame | None:
    """Cached predictions, or None if they were computed from different inputs."""
    with connect() as conn:
        row = conn.execute("SELECT fingerprint FROM cache_info WHERE name = 'predictions'").fetchone()
    if row is None or row[0] != fingerprint:
        return None
    return _read("SELECT * FROM predictions", dates=("last_service_date", "predicted_date"))


def store_predictions(predictions: list[dict], fingerprint: str) -> None:
    """Replace the cache and its fingerprint in one transaction."""
    def cell(value):
        return _text(value) if isinstance(value, datetime) else value

    marks = ",".join("?" for _ in PREDICTION_COLUMNS)
    with connect() as conn:
        conn.execute("DELETE FROM predictions")
        conn.executemany(
            f"INSERT INTO predictions ({','.join(PREDICTION_COLUMNS)}) VALUES ({marks})",
            [[cell(p[c]) for c in PREDICTION_COLUMNS] for p in predictions],
        )
        conn.execute("INSERT OR REPLACE INTO cache_info (name, fingerprint) VALUES ('predictions', ?)",
                     (fingerprint,))


# --- Users -----------------------------------------------------------------

def add_user(username: str, hashed_password: str, role: str) -> bool:
    """Returns False if the username is taken."""
    try:
        with connect() as conn:
            conn.execute("INSERT INTO users (username, hashed_password, role) VALUES (?, ?, ?)",
                         (username, hashed_password, role))
        return True
    except sqlite3.IntegrityError:
        if get_user(username):
            return False
        raise


def get_user(username: str) -> dict | None:
    with connect() as conn:
        row = conn.execute("SELECT id, username, hashed_password, role FROM users WHERE username = ?",
                           (username,)).fetchone()
    return dict(zip(("id", "username", "hashed_password", "role"), row)) if row else None


def get_users() -> pd.DataFrame:
    return _read("SELECT id, username, role FROM users ORDER BY username")


def delete_users(ids) -> int:
    """Delete users, refusing to remove the last admin."""
    with connect() as conn:
        deleted = sum(conn.execute("DELETE FROM users WHERE id = ?", (int(i),)).rowcount for i in ids)
        if not conn.execute("SELECT 1 FROM users WHERE role = 'admin'").fetchone():
            raise ValueError("At least one admin must remain")  # rolls back
    return deleted
