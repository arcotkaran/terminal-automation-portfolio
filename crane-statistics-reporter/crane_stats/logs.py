"""Find log files and extract the latest reading per crane and counter.

A counter line looks like this (an invented format, see docs/ARCHITECTURE.md):

    2026-01-15T08:30:00.250Z STAT crane=CRANE-01 counter=hoist_run_time value=123456

Every other line in the log is ignored.
"""

import io
import lzma
import re
import zipfile
import zlib
from collections import Counter as Tally
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

STAT_MARK = " STAT "
# Names are limited to plain characters, so a corrupted name counts as malformed
# and never reaches the reports. Excel files cannot hold control characters.
STAT_LINE = re.compile(
    r"([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{3})?)Z"
    r" STAT crane=([A-Za-z0-9_.-]+) counter=([A-Za-z0-9_.-]+) value=([0-9]+(?:\.[0-9]+)?)\s*"
)
# Everything a damaged, encrypted or unsupported archive can raise while being read.
# Damaged bzip2 data raises OSError, which scan_files catches as well.
ARCHIVE_ERRORS = (
    zipfile.BadZipFile, zlib.error, lzma.LZMAError, EOFError, RuntimeError, NotImplementedError,
    UnicodeDecodeError,  # damaged file name inside the archive
)


@dataclass(frozen=True)
class Reading:
    timestamp: datetime  # UTC, stored without tzinfo because Excel has no time zones
    value: float         # raw value, in the unit used by the log


@dataclass
class ScanResult:
    latest: dict = field(default_factory=dict)     # (crane, counter) -> Reading
    lines: int = 0
    readings: int = 0
    malformed: int = 0
    unlisted: Tally = field(default_factory=Tally)  # "crane X" / "counter Y" -> lines
    files_read: list = field(default_factory=list)
    files_failed: dict = field(default_factory=dict)  # file name -> reason

    def add(self, key, reading):
        """Keep the reading if it is the newest so far. On a tie the later one wins."""
        current = self.latest.get(key)
        if current is None or reading.timestamp >= current.timestamp:
            self.latest[key] = reading

    def merge(self, other):
        for key, reading in other.latest.items():
            self.add(key, reading)
        self.lines += other.lines
        self.readings += other.readings
        self.malformed += other.malformed
        self.unlisted.update(other.unlisted)


def parse_line(line):
    """Return (crane, counter, Reading), or None if the counter line is malformed."""
    match = STAT_LINE.fullmatch(line)
    if match is None:
        return None
    timestamp, crane, counter, value = match.groups()
    try:
        when = datetime.fromisoformat(timestamp)
    except ValueError:  # right shape, impossible date such as month 13
        return None
    return crane, counter, Reading(when, float(value))


def recent_files(folder, limit):
    """Return the `limit` most recently modified .log/.zip files, oldest first."""
    files = [p for p in Path(folder).iterdir() if p.is_file() and p.suffix.lower() in (".log", ".zip")]
    files.sort(key=lambda p: (p.stat().st_mtime, p.name))
    return files[-limit:]


def read_lines(path):
    """Yield text lines from a .log file, or from every .log inside a .zip file."""
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as archive:
            for name in archive.namelist():
                if name.lower().endswith(".log"):
                    with archive.open(name) as raw:
                        yield from io.TextIOWrapper(raw, encoding="utf-8-sig", errors="replace")
    else:
        with open(path, encoding="utf-8-sig", errors="replace") as f:
            yield from f


def scan_file(path, cranes, counters):
    """Scan one file. `cranes` and `counters` are the names to report on."""
    result = ScanResult()
    for line in read_lines(path):
        result.lines += 1
        if STAT_MARK not in line:
            continue
        parsed = parse_line(line)
        if parsed is None:
            result.malformed += 1
            continue
        crane, counter, reading = parsed
        if crane not in cranes:
            result.unlisted[f"crane {crane}"] += 1
        elif counter not in counters:
            result.unlisted[f"counter {counter}"] += 1
        else:
            result.readings += 1
            result.add((crane, counter), reading)
    return result


def scan_files(paths, cranes, counters):
    """Scan files and combine the results.

    A file that cannot be read to the end contributes nothing: half of a
    damaged archive is not trusted. It is listed in `files_failed`.
    """
    cranes, counters = set(cranes), set(counters)
    total = ScanResult()
    for path in paths:
        try:
            result = scan_file(path, cranes, counters)
        except (*ARCHIVE_ERRORS, OSError) as exc:
            total.files_failed[path.name] = f"{type(exc).__name__}: {exc}"
            continue
        total.merge(result)
        total.files_read.append(path.name)
    return total
