"""Counter definitions: which counters to report, their labels and units."""

import csv
from dataclasses import dataclass
from pathlib import Path

DEFAULT_COUNTERS_FILE = Path(__file__).with_name("counters.csv")


@dataclass(frozen=True)
class Counter:
    name: str       # name used in the log
    label: str      # name shown in the reports
    raw_unit: str   # unit in the log
    unit: str       # unit in the reports
    divide_by: float
    decimals: int

    def convert(self, raw):
        """Convert a raw log value to the report unit."""
        value = round(raw / self.divide_by, self.decimals)
        return int(value) if self.decimals == 0 else value


def load_counters(path=DEFAULT_COUNTERS_FILE):
    """Read the counter list. File order is report order.

    Raises ValueError on a duplicate or invalid row, so a typo in the file
    stops the run instead of quietly dropping a counter from the report.
    """
    counters = []
    seen = set()
    with open(path, newline="", encoding="utf-8-sig") as f:
        for row_number, row in enumerate(csv.DictReader(f), start=2):
            try:
                counter = Counter(
                    name=row["counter"].strip(),
                    label=row["label"].strip(),
                    raw_unit=row["raw_unit"].strip(),
                    unit=row["unit"].strip(),
                    divide_by=float(row["divide_by"]),
                    decimals=int(row["decimals"]),
                )
            except (KeyError, AttributeError, TypeError, ValueError) as exc:
                raise ValueError(f"{path}, row {row_number}: invalid counter row ({exc})") from exc
            if not counter.name or not counter.divide_by > 0 or counter.decimals < 0:
                raise ValueError(f"{path}, row {row_number}: invalid counter row")
            if counter.name in seen:
                raise ValueError(f"{path}, row {row_number}: duplicate counter '{counter.name}'")
            seen.add(counter.name)
            counters.append(counter)
    if not counters:
        raise ValueError(f"{path}: no counters defined")
    return counters
