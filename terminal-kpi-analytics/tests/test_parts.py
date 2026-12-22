"""Archive reading, bulk writes and train geometry."""
import io
import zipfile
from datetime import datetime

import duckdb
import pytest

from kpi_core import config, database, log_reader, messages, trains


def zipped(name, content):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(name, content)
    return buffer.getvalue()


def test_nested_archives_yield_every_log():
    outer = io.BytesIO()
    with zipfile.ZipFile(outer, "w") as archive:
        archive.writestr("events.log", "live entry")
        archive.writestr("events.log.1.zip", zipped("events.log.1", "rolled entry"))
    found = {name: content for name, content in log_reader.iter_members(outer.getvalue(), "bundle.zip")}
    text = {k: v if isinstance(v, str) else v.decode() for k, v in found.items()}
    assert text == {"bundle.zip/events.log": "live entry",
                    "bundle.zip/events.log.1.zip/events.log.1": "rolled entry"}


def test_bulk_insert_keeps_the_last_of_repeated_keys():
    with duckdb.connect() as conn:
        conn.execute("CREATE TABLE t (k TEXT PRIMARY KEY, v INTEGER)")
        rows = [dict(k="a", v=1), dict(k="b", v=2), dict(k="a", v=3)]
        assert database.insert_rows(conn, "t", rows, key=("k",)) == 2
        assert conn.execute("SELECT k, v FROM t ORDER BY k").fetchall() == [("a", 3), ("b", 2)]


def test_railcar_slots_follow_sequence_lengths_and_gaps():
    parsed = messages.parse(f'''<ConsistPlaced xmlns="{config.NAMESPACE}" at="2030-03-04T07:00:00Z">
      <Track id="TK-1" originMm="1000"/><Visit id="T1"/>
      <Car id="SECOND" seq="2" lengthMm="9000" gapMm="50"><Cell well="1" id="A20" centreMm="300"/></Car>
      <Car id="FIRST" seq="1" lengthMm="8000" gapMm="50"><Cell well="1" id="A20" centreMm="400"/></Car>
    </ConsistPlaced>''')
    assert {s["car_id"]: s["track_mm"] for s in parsed["slots"]} == {
        "FIRST": 1000 + 400, "SECOND": 1000 + 8000 + 50 + 300}


def _visit(name, placed, cars):
    return {name: dict(train_visit_id=name, placed_ts=placed, announced_ts=None, removed_ts=None, cars=set(cars))}


def test_reused_railcar_belongs_to_the_train_of_that_day():
    register = trains.CarRegister({**_visit("T1", datetime(2030, 3, 4), ["W1"]),
                                   **_visit("T2", datetime(2030, 3, 5), ["W1"])})
    assert register.visit_at("W1", datetime(2030, 3, 4, 12)) == "T1"
    assert register.visit_at("W1", datetime(2030, 3, 5, 12)) == "T2"
    assert register.visit_at("OTHER", datetime(2030, 3, 5)) is None


@pytest.mark.parametrize("hour, departed", [(9, False), (11, True)])
def test_removal_counts_as_departure_only_after_the_last_move(hour, departed):
    visits = _visit("T1", datetime(2030, 3, 4, 8), ["W1"])
    move = dict(train_visit_id="T1", requested_ts=None, assigned_ts=None, lifted_ts=None, landed_ts=None,
                completed_ts=datetime(2030, 3, 4, 10))
    removal = dict(at=messages.parse_utc(f"2030-03-04T{hour:02d}:00:00"), cars=["W1"])
    ignored = trains.resolve_departures(visits, [removal], [move], trains.CarRegister(visits))
    assert (visits["T1"]["removed_ts"] is not None) == departed
    assert bool(ignored) != departed
