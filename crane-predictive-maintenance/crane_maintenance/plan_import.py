"""Validation of maintenance plans uploaded as CSV."""

from dataclasses import dataclass, field
from datetime import datetime

import pandas as pd

from .fleet import Fleet

REQUIRED_COLUMNS = ("Equipment", "Equipment Type", "Start", "End")
OPTIONAL_COLUMNS = ("Service Type", "Task", "Notes")
DATE_FORMATS = ("%d/%m/%Y %H:%M", "%d/%m/%Y %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S")
MAX_ROWS = 5000


@dataclass
class PlanValidation:
    valid: list[dict] = field(default_factory=list)
    duplicates: list[dict] = field(default_factory=list)
    errors: list[dict] = field(default_factory=list)


def read_plan(file) -> pd.DataFrame:
    """Read a plan as text, so nothing is converted before it is checked."""
    df = pd.read_csv(file, dtype=str, keep_default_na=False, encoding="utf-8-sig", nrows=MAX_ROWS + 1)
    if len(df) > MAX_ROWS:
        raise ValueError(f"The plan has more than {MAX_ROWS} rows")
    df.columns = [str(c).strip() for c in df.columns]
    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"Missing required columns: {', '.join(missing)}")
    return df


def parse_datetime(text: str) -> datetime | None:
    """Day-first or ISO only. Never guesses: 01/13/2025 is an error, not 13 January."""
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def validate_plan(df: pd.DataFrame, fleet: Fleet, existing: pd.DataFrame) -> PlanValidation:
    """Sort plan rows into valid, duplicate and error.

    A row is checked against the windows already stored and against the valid
    rows above it in the same file.
    """
    result = PlanValidation()
    booked: dict[tuple[str, str], list[tuple[datetime, datetime]]] = {}
    for w in existing.itertuples():
        booked.setdefault((w.entity_type, w.entity_id), []).append((w.from_datetime, w.to_datetime))

    for number, row in enumerate(df.to_dict("records"), start=2):  # line 1 is the header
        row = {key: str(value).strip() for key, value in row.items()}
        shown = {"Line": number, **row}

        blank = [c for c in REQUIRED_COLUMNS if not row[c]]
        if blank:
            result.errors.append({**shown, "Problem": f"Missing value: {', '.join(blank)}"})
            continue

        problems = []
        entity = fleet.get(row["Equipment"])
        if entity is None:
            problems.append(f"'{row['Equipment']}' is not in the fleet map")
        elif row["Equipment Type"].lower() != entity.entity_type:
            problems.append(f"{entity.name} is a {entity.entity_type}, not '{row['Equipment Type']}'")

        start, end = parse_datetime(row["Start"]), parse_datetime(row["End"])
        if start is None or end is None:
            problems.append("Dates must look like DD/MM/YYYY HH:MM")
        elif end <= start:
            problems.append("End must be after Start")

        if problems:
            result.errors.append({**shown, "Problem": "; ".join(problems)})
            continue

        windows = booked.setdefault((entity.entity_type, entity.system_id), [])
        if (start, end) in windows:
            result.duplicates.append(shown)
        elif any(start < other_end and other_start < end for other_start, other_end in windows):
            result.errors.append({**shown, "Problem": "Overlaps another window for this machine"})
        else:
            windows.append((start, end))
            result.valid.append({
                "name": entity.name,
                "entity_id": entity.system_id,
                "entity_type": entity.entity_type,
                "from_dt": start,
                "to_dt": end,
                "service_type": row.get("Service Type") or None,
                "task_description": row.get("Task") or None,
                "notes": row.get("Notes") or None,
            })
    return result
