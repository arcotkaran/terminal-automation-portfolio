from datetime import datetime

import pytest

from crane_stats.counters import Counter, load_counters
from crane_stats.logs import Reading
from crane_stats.summary import build_tables

NOW = datetime(2026, 1, 15, 8)
COUNTERS = [Counter(f"c{i}", f"Label {i}", "count", "count", 1, 0) for i in range(5)]


def table(found, max_missing):
    latest = {("CRANE-01", f"c{i}"): Reading(NOW, 1.0) for i in range(found)}
    return build_tables(latest, ["CRANE-01"], COUNTERS, max_missing)[0]


@pytest.mark.parametrize("name, raw, expected", [
    ("hoist_run_time", 5_400, 1.5),      # s -> h
    ("travel_distance", 12_345, 12.3),   # m -> km
    ("load_moved", 1_234_567, 1_235),    # kg -> t
    ("energy_used", 987_654, 988),       # Wh -> kWh
    ("lifts_total", 42, 42),             # counts stay as they are
])
def test_unit_conversion(name, raw, expected):
    counter = {c.name: c for c in load_counters()}[name]
    assert counter.convert(raw) == expected


def test_counts_are_whole_numbers():
    assert isinstance(COUNTERS[0].convert(3.0), int)


@pytest.mark.parametrize("found, max_missing, complete", [
    (5, 0, True), (4, 0, False), (3, 2, True), (2, 2, False),
])
def test_completeness_threshold(found, max_missing, complete):
    result = table(found, max_missing)
    assert result.complete is complete
    assert (result.found, result.missing) == (found, 5 - found)


def test_silent_crane_is_listed_and_never_complete():
    result = table(found=0, max_missing=99)
    assert result.status == "Incomplete"
    assert result.last_reading is None


def test_zero_is_a_value_not_a_gap():
    latest = {("CRANE-01", "c0"): Reading(NOW, 0.0)}
    row = build_tables(latest, ["CRANE-01"], COUNTERS, 0)[0].rows[0]
    assert row.value == 0 and row.timestamp == NOW


@pytest.mark.parametrize("rows", [
    "",
    "a,A,s,h,3600,1\na,B,s,h,3600,1\n",
    "a,A,s,h,0,1\n",
    "a,A,s,h,nan,1\n",
    "a,A,s,h\n",
    ",A,s,h,1,1\n",
])
def test_bad_counter_file_is_rejected(tmp_path, rows):
    path = tmp_path / "counters.csv"
    path.write_text("counter,label,raw_unit,unit,divide_by,decimals\n" + rows)
    with pytest.raises(ValueError):
        load_counters(path)
