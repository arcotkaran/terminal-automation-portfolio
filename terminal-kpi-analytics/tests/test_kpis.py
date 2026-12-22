"""KPI definitions, each on the smallest input that exercises one rule."""
import numpy as np
import pandas as pd
import pytest

from kpi_core import config
from web import kpis

T0 = pd.Timestamp("2030-03-04 08:00:00")
TIMES = ["requested_ts", "assigned_ts", "lifted_ts", "landed_ts", "completed_ts", "log_ts"]


def after(minutes):
    return T0 + pd.Timedelta(minutes=minutes)


def move(move_id, **fields):
    row = dict(move_id=move_id, crane_id=None, crane_class=None, status="Completed", move_type="Productive",
               train_visit_id=None, train_direction=None, flow=None, source_location=None,
               target_location=None, request_to_completed_seconds=np.nan, **dict.fromkeys(TIMES, pd.NaT))
    return {**row, **fields}


def frame(*moves, slots=None):
    df = pd.DataFrame(list(moves))
    df[TIMES] = df[TIMES].apply(pd.to_datetime)
    return kpis.enrich_moves(df, slots)


# ---- Slots and travel ---------------------------------------------------------------
def test_bay_is_read_from_yard_positions_only():
    assert kpis.slot_bay("YA/014/C/2") == 14
    assert np.isnan(kpis.slot_bay("RC/WGN0101/1/A20/1"))
    assert np.isnan(kpis.slot_bay(None))


@pytest.fixture
def crane_day():
    return frame(
        move("1", crane_id="CRANE-04", source_location="YA/018/A/1", target_location="YA/026/B/1", lifted_ts=T0),
        # Starts at bay 23: 3 bays back empty from bay 26, then 6 laden to bay 17.
        move("2", crane_id="CRANE-04", source_location="YA/023/A/1", target_location="YA/017/B/1", lifted_ts=after(5)),
        # Another crane's position must not count as this crane's previous one.
        move("3", crane_id="CRANE-05", source_location="YA/031/A/1", target_location="YA/035/B/1",
             lifted_ts=after(1), status="Assigned"))


def test_laden_and_empty_travel_follow_each_crane(crane_day):
    df = crane_day.set_index("move_id")
    assert df["laden_slots"].tolist() == [8, 6, 4]
    assert df.loc["2", "reposition_slots"] == 3
    assert df.loc[["1", "3"], "reposition_slots"].isna().all()


def test_slot_summary_counts_completed_moves_and_adds_the_fleet(crane_day):
    summary = kpis.slot_summary(crane_day).set_index("crane_id")
    assert list(summary.index) == ["CRANE-04", "All cranes"]
    assert summary.loc["All cranes", "avg_laden_slots"] == 7


# ---- Shared KPIs --------------------------------------------------------------------
def test_gmph_is_completed_moves_over_the_window():
    df = frame(move("1", completed_ts=T0), move("2", completed_ts=after(30)),
               move("3", status="Assigned", assigned_ts=T0))
    assert kpis.gmph(df, T0, after(120)) == 1.0


def test_every_move_has_a_category():
    df = frame(move("1", train_visit_id="T1", train_direction="Discharged"),
               move("2", train_visit_id="T1", train_direction="Loaded"), move("3", flow="road"),
               move("4", flow="warehouse"), move("5", move_type="Rehandle"), move("6", flow="unheard of"))
    assert df["category"].tolist() == ["Train Discharge", "Train Load", "Truck", "Warehouse", "Yard", "Other"]


def test_mode_holds_until_a_different_one_is_reported():
    modes = pd.DataFrame([("C1", "Automatic", after(-30)), ("C1", "Automatic", after(10)),
                          ("C1", "Remote", after(20))], columns=["crane_id", "mode", "event_ts"])
    segments = kpis.mode_segments(modes, T0, after(60))
    assert [(r.mode, r.start_ts, r.end_ts) for r in segments.itertuples()] == [
        ("Automatic", T0, after(20)), ("Remote", after(20), after(60))]


# ---- Trains ---------------------------------------------------------------------------
def visit(**fields):
    return pd.DataFrame([{**dict(train_visit_id="T1", track_id="TK-1", eta=after(-60), arrival_ts=T0,
                                 arrival_basis="Railcars placed on track", planned_departure_ts=after(240),
                                 departure_ts=pd.NaT, departure_basis=None), **fields}])


def test_train_phases_come_from_the_linked_moves():
    moves = frame(
        move("1", train_visit_id="T1", train_direction="Discharged", requested_ts=after(10), lifted_ts=after(14),
             landed_ts=after(16), completed_ts=after(16)),
        move("2", train_visit_id="T1", train_direction="Loaded", requested_ts=after(20), lifted_ts=after(26),
             landed_ts=after(30), completed_ts=after(30)))
    t = kpis.train_timings(visit(departure_ts=after(40)), moves, log_end=after(60)).iloc[0]
    assert [t[p] for p in kpis.TRAIN_PHASES] == [10, 4, 2, 10, 4, 10]
    assert t["eta_delay_minutes"] == 60 and not t["still_worked"]


def test_unfinished_discharge_runs_to_the_end_of_the_logs():
    moves = frame(
        move("1", train_visit_id="T1", train_direction="Discharged", requested_ts=after(10), lifted_ts=after(12),
             completed_ts=after(15)),
        move("2", train_visit_id="T1", train_direction="Discharged", requested_ts=after(10), status="Assigned"))
    t = kpis.train_timings(visit(), moves, log_end=after(30)).iloc[0]
    assert t["still_worked"] and t["discharge_open"]
    assert (t["Discharge"], t["dwell_minutes"]) == (18, 30)


def discharged(move_id, lifted, completed, **fields):
    return move(move_id, **{**dict(train_visit_id="T1", train_direction="Discharged", requested_ts=after(10),
                                   lifted_ts=after(lifted), completed_ts=after(completed)), **fields})


@pytest.mark.parametrize("status", ["Cancelled", "Rejected"])
@pytest.mark.parametrize("departed", [True, False])
def test_cancelled_move_does_not_keep_a_phase_open(status, departed):
    moves = frame(discharged("1", 12, 15), discharged("2", 14, 20),
                  move("3", train_visit_id="T1", train_direction="Discharged", requested_ts=after(10), status=status))
    visits = visit(departure_ts=after(40)) if departed else visit()
    t = kpis.train_timings(visits, moves, log_end=after(500)).iloc[0]
    assert not t["discharge_open"] and not t["still_worked"]
    assert (t["Discharge"], t["discharge_completed"], t["discharge_moves"]) == (8, 2, 3)


def test_departed_train_has_no_open_phase():
    """The end of a move was never logged, but the railcars were removed."""
    moves = frame(discharged("1", 12, 15), discharged("2", 14, 20),
                  discharged("3", 16, 0, completed_ts=pd.NaT, status="Assigned"))
    t = kpis.train_timings(visit(departure_ts=after(40)), moves, log_end=after(500)).iloc[0]
    assert not t["discharge_open"]
    assert (t["Discharge"], t["Wait to depart"]) == (8, 20)


def test_all_loads_cancelled_leaves_the_wait_to_depart_after_discharge():
    moves = frame(discharged("1", 12, 15),
                  move("2", train_visit_id="T1", train_direction="Loaded", requested_ts=after(16), status="Cancelled"))
    t = kpis.train_timings(visit(departure_ts=after(40)), moves, log_end=after(500)).iloc[0]
    assert np.isnan(t["Load"]) and t["Wait to depart"] == 25


# ---- Rail planning -----------------------------------------------------------------------
METRES = config.RAIL_BAY_PITCH_MM / 1000


def discharge(move_id, car, bay, minutes=None):
    return move(move_id, train_visit_id="T1", train_direction="Discharged", crane_id="CRANE-01", crane_class="Rail",
                source_location=f"RC/{car}/1/A20/1", target_location=f"RA/{bay:03d}/B/1",
                lifted_ts=pd.NaT if minutes is None else after(minutes))


@pytest.fixture
def slots(monkeypatch):
    """Railcars standing exactly at bays 10, 20, 30, and 1 (before the rows start)."""
    monkeypatch.setattr(config, "INTERCHANGE_BAY_RANGE", {"RA": (4, 40)})
    return pd.DataFrame([dict(train_visit_id="T1", car_id=f"W{bay}", well_id="1", cell_id="A20",
                              track_mm=config.RAIL_BAY_ORIGIN_MM + bay * config.RAIL_BAY_PITCH_MM)
                         for bay in (10, 20, 30, 1)])


def test_railcars_share_the_bay_axis_and_rail_travel_is_in_metres(slots):
    row = frame(discharge("1", "W10", 13), slots=slots).iloc[0]
    assert (row["source_bay"], row["laden_slots"]) == (10, 3)
    assert row["laden_m"] == pytest.approx(3 * METRES)


def test_only_avoidable_offset_counts_against_the_plan(slots):
    df = frame(discharge("1", "W10", 10), discharge("2", "W20", 24), discharge("3", "W1", 5), slots=slots)
    placed = kpis.rail_placement(df).set_index("move_id")
    # W1 stands before the first bay (4), so 3 bays are unavoidable and 1 is not.
    assert placed["excess_bays"].tolist() == pytest.approx([0, 4, 1])
    assert placed["well_placed"].tolist() == [True, False, True]
    assert kpis.rail_planning_summary(df)["placement_score"] == pytest.approx(200 / 3)


def test_zig_zag_sequence_lowers_gantry_efficiency(slots):
    df = frame(discharge("1", "W10", 10, 0), discharge("2", "W30", 30, 5), discharge("3", "W20", 20, 10), slots=slots)
    result = kpis.rail_gantry_efficiency(df).iloc[0]
    assert result["laden_m"] == pytest.approx(0)
    assert result["empty_m"] == pytest.approx(30 * METRES)      # 10 to 30, then back to 20
    assert result["ideal_m"] == pytest.approx(20 * METRES)      # one sweep 10, 20, 30
    assert result["efficiency"] == pytest.approx(100 * 20 / 30)
