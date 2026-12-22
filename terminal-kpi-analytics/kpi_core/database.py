"""DuckDB schema, bulk writes, and publishing a finished dataset.

DuckDB is embedded (one file, no server) and columnar, which suits dashboards
that group, filter and aggregate whole columns.
"""
import logging
import os
import time
from contextlib import contextmanager

import duckdb
import pandas as pd

from kpi_core import config

logger = logging.getLogger(__name__)

SCHEMA = """
-- Evidence: every message as received, and every place it was seen.
CREATE TABLE source_messages (
    message_id TEXT PRIMARY KEY, message_type TEXT, event_ts TIMESTAMPTZ, event_ts_raw TEXT,
    move_id TEXT, job_id TEXT, unit_no TEXT, normalised TEXT, raw_xml TEXT, problem TEXT);
CREATE TABLE message_sources (
    observation_id TEXT PRIMARY KEY, message_id TEXT, file_sha256 TEXT, source_file TEXT,
    archive_member TEXT, entry_number BIGINT, log_ts TIMESTAMP);

-- Moves rebuilt from the evidence.
CREATE TABLE moves (
    move_id TEXT PRIMARY KEY, order_id TEXT, unit_no TEXT, teu DOUBLE, size_class TEXT,
    crane_id TEXT, crane_class TEXT, job_id TEXT, train_visit_id TEXT, train_direction TEXT,
    status TEXT, move_type TEXT, flow TEXT, source_location TEXT, target_location TEXT,
    requested_ts TIMESTAMP, assigned_ts TIMESTAMP, lifted_ts TIMESTAMP, landed_ts TIMESTAMP,
    completed_ts TIMESTAMP, cancelled_ts TIMESTAMP, log_ts TIMESTAMP,
    request_to_assigned_seconds DOUBLE, assigned_to_lifted_seconds DOUBLE,
    lifted_to_landed_seconds DOUBLE, landed_to_completed_seconds DOUBLE,
    request_to_completed_seconds DOUBLE, source_file TEXT);
CREATE TABLE move_events (
    event_id TEXT PRIMARY KEY, move_id TEXT, job_id TEXT, unit_no TEXT, crane_id TEXT,
    message_type TEXT, status TEXT, action TEXT, phase TEXT, event_ts TIMESTAMPTZ,
    location TEXT, link_basis TEXT, source_message_id TEXT);
CREATE TABLE event_sources (event_id TEXT, message_id TEXT, PRIMARY KEY (event_id, message_id));
CREATE TABLE move_jobs (
    move_id TEXT, job_id TEXT, first_seen TIMESTAMPTZ, last_seen TIMESTAMPTZ,
    PRIMARY KEY (move_id, job_id));
CREATE TABLE move_quality (
    move_id TEXT PRIMARY KEY, job_count INTEGER, assignment_count INTEGER,
    issue_count INTEGER, has_full_timing BOOLEAN);
CREATE TABLE move_link_basis (
    move_id TEXT, field TEXT, value TEXT, basis TEXT, evidence_ts TIMESTAMP,
    PRIMARY KEY (move_id, field));
CREATE TABLE integrity_issues (
    issue_id TEXT PRIMARY KEY, category TEXT, move_id TEXT, unit_no TEXT,
    source_message_id TEXT, detail TEXT);

-- Trains.
CREATE TABLE train_visits (
    train_visit_id TEXT PRIMARY KEY, service TEXT, track_id TEXT, eta TIMESTAMP,
    announced_ts TIMESTAMP, placed_ts TIMESTAMP, planned_departure_ts TIMESTAMP,
    arrival_ts TIMESTAMP, arrival_basis TEXT, departure_ts TIMESTAMP, departure_basis TEXT,
    car_count INTEGER, discharge_count INTEGER, load_count INTEGER, restow_count INTEGER,
    teu_discharged DOUBLE, teu_loaded DOUBLE);
CREATE TABLE train_cars (train_visit_id TEXT, car_id TEXT, PRIMARY KEY (train_visit_id, car_id));
CREATE TABLE car_slots (
    train_visit_id TEXT, track_id TEXT, car_id TEXT, sequence INTEGER, well_id TEXT,
    cell_id TEXT, track_mm DOUBLE, placed_ts TIMESTAMP,
    PRIMARY KEY (train_visit_id, car_id, well_id, cell_id));

-- Units, jobs and crane streams.
CREATE TABLE units (
    unit_no TEXT PRIMARY KEY, size_type TEXT, teu DOUBLE, size_class TEXT, weight_kg DOUBLE,
    height_mm DOUBLE, direction TEXT, load_state TEXT);
CREATE TABLE jobs (
    job_id TEXT PRIMARY KEY, crane_id TEXT, crane_class TEXT, step_count INTEGER,
    is_restow BOOLEAN, issued_ts TIMESTAMP);
CREATE TABLE job_steps (
    job_id TEXT, step_id TEXT, step_type TEXT, unit_no TEXT, location TEXT,
    PRIMARY KEY (job_id, step_id));
CREATE TABLE crane_phases (
    crane_id TEXT, crane_class TEXT, phase TEXT, job_id TEXT, event_ts TIMESTAMP,
    PRIMARY KEY (crane_id, event_ts, phase));
CREATE TABLE crane_modes (
    crane_id TEXT, crane_class TEXT, mode TEXT, available BOOLEAN, event_ts TIMESTAMP,
    PRIMARY KEY (crane_id, event_ts, mode));
CREATE TABLE blocked_moves (
    move_id TEXT, unit_no TEXT, blocking_unit_no TEXT, crane_id TEXT, event_ts TIMESTAMP,
    PRIMARY KEY (move_id, blocking_unit_no, event_ts));

-- Run bookkeeping.
CREATE TABLE parsed_files (
    sha256 TEXT PRIMARY KEY, path TEXT, size_bytes BIGINT, entries INTEGER, messages INTEGER);
CREATE TABLE parser_runs (
    started_at TIMESTAMP, finished_at TIMESTAMP, first_log_ts TIMESTAMP, last_log_ts TIMESTAMP,
    files_parsed INTEGER, files_skipped INTEGER, entries INTEGER, messages INTEGER);
"""


def create_schema(conn):
    conn.execute(SCHEMA)


def insert_rows(conn, table, rows, key=None):
    """Write a list of dicts with one set-based INSERT ... SELECT.

    DuckDB runs executemany one row at a time, which is slow for an analytical
    store. Registering a DataFrame and selecting from it lets the engine load
    whole columns (docs/METRICS.md has the measured difference).

    `key` names the columns that identify a row: repeats keep the last one,
    because one statement must not touch the same primary key twice."""
    if not rows:
        return 0
    frame = pd.DataFrame(rows)
    if key:
        frame = frame.drop_duplicates(subset=list(key), keep="last")
    columns = ", ".join(f'"{c}"' for c in frame.columns)
    conn.register("_incoming", frame)
    try:
        conn.execute(f"INSERT INTO {table} ({columns}) SELECT {columns} FROM _incoming")
    finally:
        conn.unregister("_incoming")
    return len(frame)


@contextmanager
def read_connection():
    """Short-lived read-only connection to the published dataset."""
    conn = duckdb.connect(config.DB_FILE, read_only=True)
    try:
        yield conn
    finally:
        conn.close()


# ---- Build beside the live file, then swap ----------------------------------------
def _remove(path):
    try:
        os.remove(path)
    except FileNotFoundError:
        pass


def prepare_staging(target):
    """Path of a fresh `<target>.building` file. The live file is not touched."""
    os.makedirs(os.path.dirname(target), exist_ok=True)
    staging = target + ".building"
    discard_staging(staging)
    return staging


def discard_staging(staging):
    _remove(staging)
    _remove(staging + ".wal")


def publish_staging(staging, target, timeout_seconds=120):
    """Atomically replace the live dataset with the finished one.

    Windows refuses to replace a file that a reader has open. Readers hold it
    only for the length of one query, so the swap is retried until it is free."""
    with duckdb.connect(staging) as conn:
        conn.execute("CHECKPOINT")
    _remove(staging + ".wal")
    deadline = time.monotonic() + timeout_seconds
    while True:
        try:
            os.replace(staging, target)
            _remove(target + ".wal")
            logger.info("Published dataset %s", target)
            return
        except PermissionError:
            if time.monotonic() > deadline:
                raise RuntimeError(f"{target} stayed open in another program for {timeout_seconds} s. "
                                   f"Close it and parse again.") from None
            time.sleep(0.25)
