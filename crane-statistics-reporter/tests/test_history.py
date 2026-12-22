import sqlite3
from contextlib import closing
from datetime import datetime

from crane_stats.history import save_history
from crane_stats.logs import Reading

KEY = ("CRANE-01", "lifts_total")


def at(hour, value):
    return {KEY: Reading(datetime(2026, 1, 15, hour), float(value))}


def stored(path):
    with closing(sqlite3.connect(path)) as db:
        return [v for (v,) in db.execute("SELECT raw_value FROM readings ORDER BY read_at")]


def test_only_changes_are_stored(tmp_path):
    path = tmp_path / "h.db"
    assert [save_history(path, at(*r)) for r in [(8, 10), (8, 10), (9, 10), (10, 12)]] == [1, 0, 0, 1]
    assert stored(path) == [10, 12]


def test_older_logs_can_be_loaded_later(tmp_path):
    path = tmp_path / "h.db"
    save_history(path, at(10, 12))
    save_history(path, at(8, 10))
    assert stored(path) == [10, 12]
    assert save_history(path, at(8, 10)) == 0
