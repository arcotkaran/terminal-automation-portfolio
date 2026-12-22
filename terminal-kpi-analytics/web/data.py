"""Cached access to the published dataset.

The tables behind the pages are read together, once. A parse can replace the
file at any time, and reading table by table would then combine new trains with
old moves. clear_caches() is called when the newer dataset should be shown.
"""
import os
import threading
from functools import lru_cache

import pandas as pd

from kpi_core import config
from kpi_core.database import read_connection
from web import kpis


PAGE_TABLES = ("moves", "move_quality", "car_slots", "train_visits", "crane_modes", "units",
               "blocked_moves", "integrity_issues")
_lock = threading.Lock()
_snapshot = None        # (modification time of the file, {table name: DataFrame})


def _loaded():
    global _snapshot
    with _lock:
        if _snapshot is None:
            if not os.path.exists(config.DB_FILE):
                return None, {}
            modified = os.path.getmtime(config.DB_FILE)
            with read_connection() as conn:
                _snapshot = modified, {n: conn.execute(f'SELECT * FROM "{n}"').df() for n in PAGE_TABLES}
        return _snapshot


def loaded_mtime():
    """Modification time of the dataset the pages are showing."""
    return _loaded()[0]


@lru_cache(maxsize=None)
def table(name):
    """A whole table, or an empty frame when there is no dataset yet. Tables
    that no page combines with others are read on first use."""
    modified, tables = _loaded()
    if modified is None:
        return pd.DataFrame()
    if name in tables:
        return tables[name]
    with read_connection() as conn:
        return conn.execute(f'SELECT * FROM "{name}"').df()


@lru_cache(maxsize=1)
def table_names():
    if loaded_mtime() is None:
        return []
    with read_connection() as conn:
        return [r[0] for r in conn.execute("SELECT table_name FROM information_schema.tables "
                                           "WHERE table_schema = 'main' ORDER BY table_name").fetchall()]


@lru_cache(maxsize=1)
def load_moves():
    """Moves with the derived columns every page relies on."""
    moves = table("moves")
    if moves.empty:
        return moves
    return kpis.enrich_moves(moves.merge(table("move_quality"), on="move_id", how="left"), load_car_slots())


def load_car_slots():
    return table("car_slots")


def load_train_visits():
    return table("train_visits")


def load_crane_modes():
    return table("crane_modes")


def load_units():
    return table("units")


def load_blocked_moves():
    return table("blocked_moves")


@lru_cache(maxsize=1)
def data_window():
    """(first, last) reference time over all moves, or (None, None)."""
    moves = load_moves()
    times = moves["reference_ts"].dropna() if not moves.empty else moves
    if len(times) == 0:
        return None, None
    return times.min().to_pydatetime(), times.max().to_pydatetime()


def clear_caches():
    global _snapshot
    with _lock:
        _snapshot = None
    for cached in (table, table_names, load_moves, data_window):
        cached.cache_clear()


# ---- Evidence, read on demand ---------------------------------------------------
def unit_history(unit_no):
    with read_connection() as conn:
        return conn.execute("""
            SELECT event_ts, move_id, job_id, crane_id, message_type, status, action, phase,
                   location, link_basis, source_message_id
            FROM move_events WHERE unit_no = ? ORDER BY event_ts, event_id""", [unit_no]).df()


def source_message(message_id):
    """(raw xml, problem, [(file, member, entry, log time)]) or None."""
    with read_connection() as conn:
        message = conn.execute("SELECT raw_xml, problem FROM source_messages WHERE message_id = ?",
                               [message_id]).fetchone()
        if message is None:
            return None
        places = conn.execute("""
            SELECT source_file, archive_member, entry_number, log_ts FROM message_sources
            WHERE message_id = ? ORDER BY source_file, entry_number""", [message_id]).fetchall()
    return message[0], message[1], places
