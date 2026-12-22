import io
from datetime import datetime

import pandas as pd
import pytest

from crane_maintenance import plan_import

HEADER = "Equipment,Equipment Type,Start,End,Service Type,Task,Notes\n"
NO_WINDOWS = pd.DataFrame(columns=["entity_id", "entity_type", "from_datetime", "to_datetime"])


def validate(rows: str, fleet, existing=NO_WINDOWS):
    return plan_import.validate_plan(plan_import.read_plan(io.StringIO(HEADER + rows)), fleet, existing)


def test_valid_row_is_translated_to_system_ids(fleet):
    result = validate("SPR-01, Spreader ,12/03/2030 09:00,12/03/2030 12:00,Planned,Greasing,\n", fleet)
    assert result.valid == [{
        "name": "SPR-01", "entity_id": "101", "entity_type": "spreader",
        "from_dt": datetime(2030, 3, 12, 9), "to_dt": datetime(2030, 3, 12, 12),
        "service_type": "Planned", "task_description": "Greasing", "notes": None,
    }]


@pytest.mark.parametrize("row, problem", [
    (",Crane,12/03/2030 09:00,12/03/2030 12:00,,,", "Missing value: Equipment"),
    ("CRANE-01,Crane,,12/03/2030 12:00,,,", "Missing value: Start"),
    ("CRANE-99,Crane,12/03/2030 09:00,12/03/2030 12:00,,,", "not in the fleet map"),
    ("SPR-01,Crane,12/03/2030 09:00,12/03/2030 12:00,,,", "is a spreader"),
    ("CRANE-01,Crane,soon,12/03/2030 12:00,,,", "Dates must look like"),
    ("CRANE-01,Crane,03/13/2030 09:00,03/14/2030 09:00,,,", "Dates must look like"),
    ("CRANE-01,Crane,12/03/2030 12:00,12/03/2030 09:00,,,", "End must be after Start"),
    ("CRANE-01,Crane,12/03/2030 12:00,12/03/2030 12:00,,,", "End must be after Start"),
])
def test_bad_rows_are_reported(fleet, row, problem):
    result = validate(row + "\n", fleet)
    assert not result.valid
    assert problem in result.errors[0]["Problem"]
    assert result.errors[0]["Line"] == 2


def test_rows_are_checked_against_each_other(fleet):
    result = validate(
        "CRANE-01,Crane,12/03/2030 09:00,12/03/2030 12:00,,first,\n"
        "CRANE-01,Crane,12/03/2030 09:00,12/03/2030 12:00,,same again,\n"
        "CRANE-01,Crane,12/03/2030 10:30,12/03/2030 14:00,,overlap,\n"
        "CRANE-02,Crane,12/03/2030 10:30,12/03/2030 14:00,,other crane,\n", fleet)
    assert [r["task_description"] for r in result.valid] == ["first", "other crane"]
    assert [r["Task"] for r in result.duplicates] == ["same again"]
    assert "Overlaps" in result.errors[0]["Problem"]


def test_rows_are_checked_against_stored_windows(fleet, db):
    db.add_maintenance_window("C01", "crane", datetime(2030, 3, 12, 9), datetime(2030, 3, 12, 12))
    result = validate(
        "CRANE-01,Crane,2030-03-12 09:00,2030-03-12 12:00,,,\n"
        "CRANE-01,Crane,12/03/2030 11:00,12/03/2030 13:00,,,\n", fleet, db.get_maintenance_windows())
    assert (len(result.valid), len(result.duplicates), len(result.errors)) == (0, 1, 1)


def test_missing_columns_are_rejected():
    with pytest.raises(ValueError, match="Start, End"):
        plan_import.read_plan(io.StringIO("Equipment,Equipment Type\nCRANE-01,Crane\n"))


def test_empty_and_oversized_files_are_rejected(monkeypatch):
    with pytest.raises(ValueError):
        plan_import.read_plan(io.StringIO(""))
    monkeypatch.setattr(plan_import, "MAX_ROWS", 1)
    with pytest.raises(ValueError, match="more than 1 rows"):
        plan_import.read_plan(io.StringIO(HEADER + "a,b,c,d,,,\n" * 2))
