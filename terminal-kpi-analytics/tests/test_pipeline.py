"""End-to-end tests: synthetic logs in, published dataset out."""
import json
import shutil
import threading
import time
from collections import Counter

import duckdb
import pytest

from kpi_core import database, evidence, pipeline
from synthetic.emit import generate
from tests.generate_baseline import BASELINE
from tests.snapshot import DELIVERY, differences, snapshot


def query(db, sql):
    with duckdb.connect(str(db), read_only=True) as conn:
        return conn.execute(sql).fetchall()


def test_dataset_matches_the_baseline(day):
    with open(BASELINE, encoding="utf-8") as fh:
        changed = differences(json.load(fh), snapshot(day.db))
    assert not changed, "\n".join(changed)


def test_every_injected_fault_is_reported_and_nothing_else(day):
    expected = Counter((c, m) for c, m in day.manifest["expected_issues"])
    named = {c for c, m in expected if m}       # other findings carry no move id in the manifest
    found = Counter((c, m if c in named else None)
                    for c, m in query(day.db, "SELECT category, move_id FROM integrity_issues"))
    assert found == expected


def test_counts_match_the_simulation(day):
    counts = dict(query(day.db, "SELECT status, count(*) FROM moves GROUP BY 1"))
    assert counts["Completed"] == day.manifest["moves_completed"]
    assert day.stats["train_visits"] == day.manifest["trains"]


def test_batches_give_the_same_dataset_as_one_run(day, tmp_path):
    """Adding logs later and parsing again equals parsing all of them at once."""
    files = sorted(p for p in day.logs.rglob("*") if p.is_file())
    logs, db = tmp_path / "logs", tmp_path / "out.duckdb"
    for batch in (files[1::2], files[0::2]):
        for path in batch:
            target = logs / path.relative_to(day.logs)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
        pipeline.run(str(logs), str(db))
    assert differences(snapshot(day.db), snapshot(db)) == []


def test_delivery_order_and_split_do_not_change_the_result(day, tmp_path):
    """The same entries cut into other files, read in reverse order."""
    logs, db = tmp_path / "logs", tmp_path / "out.duckdb"
    generate(str(tmp_path / "raw"), seed=day.manifest["seed"], hours=day.manifest["hours"], faults=2, chunks=5)
    logs.mkdir()
    for n, path in enumerate(sorted((p for p in (tmp_path / "raw").rglob("*") if p.is_file()), reverse=True)):
        shutil.copy2(path, logs / f"{n:02d}-{path.name}")
    pipeline.run(str(logs), str(db))
    assert differences(snapshot(day.db, DELIVERY), snapshot(db, DELIVERY)) == []


def test_every_time_on_a_move_traces_back_to_a_stored_message(day):
    """KPI -> move -> event -> message -> file, with no gap anywhere."""
    orphans = query(day.db, """
        SELECT count(*) FROM move_events e
        LEFT JOIN source_messages m ON m.message_id = e.source_message_id
        LEFT JOIN message_sources s ON s.message_id = m.message_id
        WHERE m.message_id IS NULL OR s.source_file IS NULL""")[0][0]
    unexplained = query(day.db, """
        SELECT count(*) FROM moves m WHERE completed_ts IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM move_events e WHERE e.move_id = m.move_id AND e.status = 'Completed'
            AND (e.event_ts AT TIME ZONE 'Europe/Berlin') = m.completed_ts)""")[0][0]
    assert (orphans, unexplained) == (0, 0)


def test_failed_run_leaves_the_live_dataset_alone(day, tmp_path, monkeypatch):
    db = tmp_path / "live.duckdb"
    shutil.copy2(day.db, db)
    before = db.read_bytes()

    def broken(conn):
        raise RuntimeError("simulated failure")
    monkeypatch.setattr(evidence, "reconstruct", broken)
    with pytest.raises(RuntimeError, match="simulated failure"):
        pipeline.run(str(day.logs), str(db))
    assert db.read_bytes() == before
    assert [p.name for p in tmp_path.iterdir()] == ["live.duckdb"]


def test_publishing_waits_for_an_open_reader(tmp_path):
    live, staging = str(tmp_path / "live.duckdb"), str(tmp_path / "live.duckdb.building")
    for path, value in ((live, 1), (staging, 2)):
        with duckdb.connect(path) as conn:
            conn.execute(f"CREATE TABLE t AS SELECT {value} AS v")
    reader = duckdb.connect(live, read_only=True)
    closer = threading.Thread(target=lambda: (time.sleep(0.6), reader.close()))
    closer.start()
    database.publish_staging(staging, live, timeout_seconds=20)
    closer.join()
    assert query(live, "SELECT v FROM t") == [(2,)]


def test_no_logs_is_an_error_not_an_empty_dataset(tmp_path):
    (tmp_path / "logs").mkdir()
    with pytest.raises(FileNotFoundError):
        pipeline.run(str(tmp_path / "logs"), str(tmp_path / "x.duckdb"))
    assert not (tmp_path / "x.duckdb").exists()


def test_generator_is_deterministic(tmp_path):
    for name in ("a", "b"):
        generate(str(tmp_path / name), seed=3, hours=3, faults=0)
    files = lambda name: {p.relative_to(tmp_path / name): p.read_bytes()
                          for p in (tmp_path / name).rglob("*") if p.is_file()}
    assert files("a") == files("b")
