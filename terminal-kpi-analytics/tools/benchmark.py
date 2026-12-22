"""Measure the numbers quoted in docs/METRICS.md, on synthetic logs only.

    python -m tools.benchmark

Takes about two minutes. Everything is written to a temp folder.
"""
import logging
import os
import platform
import statistics
import tempfile
import time
from collections import Counter

import duckdb

from kpi_core import config, database, pipeline
from synthetic.emit import generate

RUNS = 3


def machine():
    cpu = platform.processor() or platform.machine()
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
            cpu = winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
    except (ImportError, OSError):
        pass
    return (f"{cpu}, {os.cpu_count()} logical processors, {platform.system()} {platform.release()}, "
            f"Python {platform.python_version()}, DuckDB {duckdb.__version__}")


def parse_throughput(root, hours):
    logs, db = os.path.join(root, f"logs{hours}"), os.path.join(root, f"{hours}.duckdb")
    generate(logs, seed=7, hours=hours, faults=2, chunks=max(8, hours // 3))
    times = []
    for _ in range(RUNS):       # the whole call: reading, building, commit, checkpoint and file swap
        started = time.perf_counter()
        stats = pipeline.run(logs, db)
        times.append(time.perf_counter() - started)
    seconds = statistics.median(times)
    print(f"{hours:>4} h of logs | {stats['text_bytes'] / 1e6:6.1f} MB text ({stats['bytes_read'] / 1e6:.1f} MB on disk) | "
          f"{stats['messages']:>7,} messages | {stats['moves']:>6,} moves | median {seconds:5.1f} s | "
          f"{stats['messages'] / seconds:,.0f} messages/s | {stats['text_bytes'] / 1e6 / seconds:.1f} MB/s")
    return db


def bulk_write(db, rows=5000):
    """The same rows written with insert_rows and with executemany."""
    with duckdb.connect(db, read_only=True) as conn:
        frame = conn.execute(f"SELECT * FROM source_messages LIMIT {rows}").df()
    records = frame.astype(object).where(frame.notna(), None).to_dict("records")
    marks = ", ".join("?" * len(frame.columns))

    def timed(write):
        with duckdb.connect() as conn:
            database.create_schema(conn)
            started = time.perf_counter()
            conn.execute("BEGIN TRANSACTION")
            write(conn)
            conn.execute("COMMIT")
            return time.perf_counter() - started
    bulk = statistics.median(timed(lambda c: database.insert_rows(c, "source_messages", records)) for _ in range(RUNS))
    slow = statistics.median(timed(lambda c: c.executemany(
        f"INSERT INTO source_messages VALUES ({marks})", [tuple(r.values()) for r in records])) for _ in range(RUNS))
    print(f"write {len(records):,} rows: insert_rows {bulk:.3f} s, executemany {slow:.2f} s, {slow / bulk:.0f}x")


def fault_detection(root, seeds=range(1, 9)):
    """Injected faults against reported findings, over several simulated days."""
    injected = missed = false = 0
    for seed in seeds:
        logs, db = os.path.join(root, f"f{seed}"), os.path.join(root, f"f{seed}.duckdb")
        manifest = generate(logs, seed=seed, hours=14, faults=3)
        pipeline.run(logs, db)
        expected = Counter(category for category, _ in manifest["expected_issues"])
        with duckdb.connect(db, read_only=True) as conn:
            found = Counter(c for c, in conn.execute("SELECT category FROM integrity_issues").fetchall())
        injected += expected.total()
        missed += (expected - found).total()
        false += (found - expected).total()
    print(f"fault detection over {len(seeds)} seeds: {injected} expected findings, {missed} missed, {false} unexpected")


def report_export(db):
    config.DB_FILE = db
    from web import data, report
    data.load_moves()
    started = time.perf_counter()
    text = report.build_report()
    print(f"report export: {time.perf_counter() - started:.1f} s, {len(text.encode()) / 1e6:.1f} MB")


def main():
    logging.disable(logging.INFO)
    print(machine())
    with tempfile.TemporaryDirectory() as root:
        day = parse_throughput(root, 24)
        parse_throughput(root, 96)
        bulk_write(day)
        fault_detection(root)
        report_export(day)


if __name__ == "__main__":
    main()
