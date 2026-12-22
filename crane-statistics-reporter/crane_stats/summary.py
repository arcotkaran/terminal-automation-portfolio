"""Turn the latest readings into one table per crane, with a completeness status."""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class Row:
    label: str
    unit: str
    value: float | int | None       # None means no reading was found
    timestamp: datetime | None


@dataclass(frozen=True)
class CraneTable:
    crane: str
    rows: list
    complete: bool

    @property
    def missing(self):
        return sum(row.value is None for row in self.rows)

    @property
    def found(self):
        return len(self.rows) - self.missing

    @property
    def status(self):
        return "Complete" if self.complete else "Incomplete"

    @property
    def last_reading(self):
        return max((row.timestamp for row in self.rows if row.timestamp), default=None)


def build_tables(latest, cranes, counters, max_missing):
    """Build one table per expected crane, including cranes with no readings.

    A crane is complete when at most `max_missing` counters are missing. A
    crane with no readings at all is never complete, whatever the threshold.
    """
    tables = []
    for crane in cranes:
        rows = []
        for counter in counters:
            reading = latest.get((crane, counter.name))
            if reading is None:
                rows.append(Row(counter.label, counter.unit, None, None))
            else:
                rows.append(Row(counter.label, counter.unit, counter.convert(reading.value), reading.timestamp))
        missing = sum(row.value is None for row in rows)
        tables.append(CraneTable(crane, rows, complete=missing <= max_missing and missing < len(rows)))
    return tables
