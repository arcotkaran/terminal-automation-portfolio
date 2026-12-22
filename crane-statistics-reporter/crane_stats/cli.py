"""Command line: read logs, write Excel and PDF reports, optionally keep history."""

import argparse
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from .counters import DEFAULT_COUNTERS_FILE, load_counters
from .excel_report import write_excel
from .history import save_history
from .logs import recent_files, scan_files
from .pdf_report import write_pdf
from .summary import build_tables

EXCEL_NAME = "crane_statistics.xlsx"
PDF_NAME = "crane_statistics.pdf"


def _whole_number(minimum):
    def parse(text):
        value = int(text)
        if value < minimum:
            raise argparse.ArgumentTypeError(f"must be {minimum} or more")
        return value
    parse.__name__ = "whole number"
    return parse


def build_parser():
    parser = argparse.ArgumentParser(
        prog="crane_stats",
        description="Report the latest value of every crane counter found in a folder of logs.",
    )
    parser.add_argument("--logs", type=Path, required=True, help="folder with .log and .zip files")
    parser.add_argument("--output", type=Path, required=True, help="folder for the reports (created if needed)")
    parser.add_argument("--recent-files", type=_whole_number(1), default=20, metavar="N",
                        help="read only the N most recently modified files (default: %(default)s)")
    parser.add_argument("--max-missing", type=_whole_number(0), default=2, metavar="N",
                        help="a crane is complete with at most N counters missing (default: %(default)s)")
    parser.add_argument("--cranes", type=_whole_number(1), default=8, metavar="N",
                        help="fleet size: expect CRANE-01 to CRANE-N (default: %(default)s)")
    parser.add_argument("--counters", type=Path, default=DEFAULT_COUNTERS_FILE, metavar="CSV",
                        help="counter list with labels and units (default: the bundled counters.csv)")
    parser.add_argument("--db", type=Path, metavar="FILE", help="also keep history in this SQLite file")
    return parser


def _run_details(scan, args, generated):
    details = [
        ("Generated (UTC)", f"{generated:%Y-%m-%d %H:%M:%S}"),
        ("Files read", len(scan.files_read)),
        ("Files skipped as unreadable", len(scan.files_failed)),
        ("Lines read", scan.lines),
        ("Counter readings used", scan.readings),
        ("Malformed counter lines", scan.malformed),
        ("Counters allowed to be missing", args.max_missing),
    ]
    details += [(f"Skipped: {name}", reason) for name, reason in scan.files_failed.items()]
    details += [(f"Not in the list: {name}", f"{n} lines") for name, n in sorted(scan.unlisted.items())]
    return details


def main(argv=None):
    """Run the tool. Returns 0 on success and 1 if a report could not be produced."""
    parser = build_parser()
    args = parser.parse_args(argv)
    started = time.perf_counter()

    if not args.logs.is_dir():
        parser.error(f"log folder not found: {args.logs}")
    try:
        counters = load_counters(args.counters)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))

    cranes = [f"CRANE-{i:02d}" for i in range(1, args.cranes + 1)]
    scan = scan_files(recent_files(args.logs, args.recent_files), cranes, [c.name for c in counters])
    generated = datetime.now(timezone.utc)
    details = _run_details(scan, args, generated)
    for item, value in details:
        print(f"{item}: {value}")
    if not scan.latest:
        print("No counter readings found. No report written.", file=sys.stderr)
        return 1

    tables = build_tables(scan.latest, cranes, counters, args.max_missing)
    print(f"Complete cranes: {sum(t.complete for t in tables)} of {len(tables)}")

    failed = False
    args.output.mkdir(parents=True, exist_ok=True)
    excel_path, pdf_path = args.output / EXCEL_NAME, args.output / PDF_NAME
    for path, write in (
        (excel_path, lambda: write_excel(excel_path, tables, details)),
        (pdf_path, lambda: write_pdf(pdf_path, tables, args.max_missing, generated)),
    ):
        try:
            write()
            print(f"Wrote {path}")
        except PermissionError:
            print(f"Could not write {path}. Close it in other programs and run again.", file=sys.stderr)
            failed = True

    if args.db:
        try:
            args.db.parent.mkdir(parents=True, exist_ok=True)
            print(f"History: {save_history(args.db, scan.latest)} new rows in {args.db}")
        except (OSError, sqlite3.Error) as exc:
            print(f"Could not update history {args.db}: {exc}", file=sys.stderr)
            failed = True

    print(f"Done in {time.perf_counter() - started:.2f} s")
    return 1 if failed else 0
