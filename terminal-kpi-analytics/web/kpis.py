"""Every KPI, filter and derived move field, defined once.

Pages and the exported report import from here, so the same name always means
the same number.
"""
import re

import numpy as np
import pandas as pd

from kpi_core import config
from kpi_core.evidence import FINISHED

CATEGORIES = ["Train Discharge", "Train Load", "Truck", "Yard", "Warehouse", "Other"]

# Yard slot AREA/BAY/ROW/TIER, e.g. YA/014/C/2 (bay 14).
_SLOT_RE = re.compile(r"^[A-Z]{2}/(\d{1,3})/")
# Railcar slot RC/CAR/WELL/CELL/TIER, e.g. RC/WGN0101/1/A20/1.
_RAILCAR_RE = re.compile(r"^RC/([^/]+)/([^/]+)/([^/]+)/")


# ---- Filters ----------------------------------------------------------------
def time_bounds(time_range):
    if time_range and time_range.get("start") and time_range.get("end"):
        return pd.to_datetime(time_range["start"]), pd.to_datetime(time_range["end"])
    return None, None


def filter_moves(moves, time_range, crane_class, move_types):
    """The global filter strip: time window, crane class, move types."""
    df = moves
    start, end = time_bounds(time_range)
    if start is not None:
        df = df[df["reference_ts"].between(start, end)]
    if crane_class and crane_class != "All":
        df = df[df["crane_class"] == crane_class]
    if move_types:
        df = df[df["move_type"].fillna("Unknown").isin(move_types)]
    return df.copy()


# ---- Derived move fields ------------------------------------------------------
def categorise(moves):
    """Operational category per move (vectorised)."""
    lds = moves["train_direction"]
    flow, kind = moves["flow"], moves["move_type"]
    on_train = moves["train_visit_id"].notna()
    conditions = [
        on_train & (lds == "Discharged"),
        on_train & (lds == "Loaded"),
        flow == "warehouse",
        flow == "road",
        (flow == "yard") | kind.isin(["Housekeeping", "Rehandle"]),
    ]
    choices = ["Train Discharge", "Train Load", "Warehouse", "Truck", "Yard"]
    return pd.Series(np.select(conditions, choices, default="Other"), index=moves.index)


def slot_bay(location):
    """Horizontal slot (bay) number of a yard/transfer/interchange position,
    or NaN for positions without one (e.g. railcar positions)."""
    if not isinstance(location, str):
        return np.nan
    match = _SLOT_RE.match(location)
    return float(match.group(1)) if match else np.nan


def railcar_bay_lookup(car_slots):
    """{(train_visit_id, railcar, well, position): bay-equivalent position}.

    Railcar slots are measured in mm along the track; dividing by the bay
    pitch puts them on the same axis as the interchange bay numbers."""
    if car_slots is None or car_slots.empty:
        return {}
    bays = (car_slots["track_mm"] - config.RAIL_BAY_ORIGIN_MM) / config.RAIL_BAY_PITCH_MM
    keys = zip(car_slots["train_visit_id"], car_slots["car_id"],
               car_slots["well_id"].astype(str), car_slots["cell_id"])
    return dict(zip(keys, bays))


def _position_bay(location, visit_id, railcar_bays):
    bay = slot_bay(location)
    if not np.isnan(bay) or not isinstance(location, str):
        return bay
    match = _RAILCAR_RE.match(location)
    if not match:
        return np.nan
    return railcar_bays.get((visit_id, *match.groups()), np.nan)


def add_slot_movement(moves, car_slots=None):
    """Horizontal slot movement per move, in bays.

    laden_slots      |target bay - source bay| while carrying the container.
    reposition_slots |source bay - previous target bay| travelled empty by the
                     same crane since its previous move ended.
    total_slots      laden + reposition when both are known.
    Railcar positions are placed on the bay axis from the train's track
    geometry (car_slots). Positions with no known bay stay NaN and are
    excluded from averages rather than counted as zero.
    laden_m / reposition_m give the travel of rail cranes in metres."""
    df = moves
    lookup = railcar_bay_lookup(car_slots)
    visits = df["train_visit_id"] if "train_visit_id" in df else pd.Series(None, index=df.index)
    df["source_bay"] = [_position_bay(loc, v, lookup) for loc, v in zip(df["source_location"], visits)]
    df["target_bay"] = [_position_bay(loc, v, lookup) for loc, v in zip(df["target_location"], visits)]
    df["laden_slots"] = (df["target_bay"] - df["source_bay"]).abs()

    # A crane only moves for containers it has lifted, so assigned-but-not-
    # lifted moves are not part of its travel sequence.
    df["reposition_slots"] = np.nan
    order_ts = df["lifted_ts"]
    worked = df[df["crane_id"].notna() & order_ts.notna()]
    for _, group in worked.assign(_ts=order_ts).sort_values("_ts").groupby("crane_id"):
        previous_target = group["target_bay"].shift(1)
        df.loc[group.index, "reposition_slots"] = (group["source_bay"] - previous_target).abs()
    df["total_slots"] = df["laden_slots"] + df["reposition_slots"]
    rail = df["crane_class"].eq("Rail")
    metres = config.RAIL_BAY_PITCH_MM / 1000.0
    df["laden_m"] = (df["laden_slots"] * metres).where(rail)
    df["reposition_m"] = (df["reposition_slots"] * metres).where(rail)
    return df


def enrich_moves(df, car_slots=None):
    """Derived columns every page relies on, computed once at load."""
    ref = pd.Series(pd.NaT, index=df.index, dtype="datetime64[ns]")
    for col in ["completed_ts", "assigned_ts", "requested_ts", "log_ts"]:
        if col in df.columns:
            ref = ref.fillna(pd.to_datetime(df[col], errors="coerce"))
    df["reference_ts"] = ref
    df["is_completed"] = df["status"].fillna("").str.upper().eq("COMPLETED")
    df["duration_minutes"] = df["request_to_completed_seconds"] / 60.0
    df["hour"] = pd.to_datetime(df["completed_ts"], errors="coerce").dt.floor("h")
    df["category"] = categorise(df)
    df["wait_minutes"] = (df["lifted_ts"] - df["requested_ts"]).dt.total_seconds() / 60
    df["handling_minutes"] = (df["landed_ts"] - df["lifted_ts"]).dt.total_seconds() / 60
    for col in ("wait_minutes", "handling_minutes"):
        df.loc[df[col] < 0, col] = np.nan  # out-of-order lifecycles are flagged on Integrity
    return add_slot_movement(df, car_slots)


# ---- Headline KPIs --------------------------------------------------------------
def completed(moves):
    return moves[moves["is_completed"]]


def avg_duration_minutes(moves):
    """Mean request -> completion time of completed moves."""
    return completed(moves)["duration_minutes"].mean()


def gmph(moves, start=None, end=None):
    """Gross moves per hour: completed moves / hours in the window."""
    done = completed(moves)
    if done.empty:
        return np.nan
    if start is None or end is None:
        start, end = done["completed_ts"].min(), done["completed_ts"].max()
    hours = max((end - start).total_seconds() / 3600.0, 1 / 60)
    return len(done) / hours


def mode_segments(modes, start, end):
    """One row per stretch of time a crane spent in one mode, cut to the
    window. A mode holds until the crane reports a different one."""
    df = modes.sort_values("event_ts")
    df = df[df["mode"] != df.groupby("crane_id")["mode"].shift()].copy()
    df["end_ts"] = df.groupby("crane_id")["event_ts"].shift(-1).fillna(end)
    df["start_ts"] = df["event_ts"].clip(lower=start)
    df["end_ts"] = df["end_ts"].clip(upper=end)
    return df[df["end_ts"] > df["start_ts"]]


def slot_summary(moves, by="crane_id"):
    """Average horizontal slot movement of completed moves, per crane (or any
    column) plus an 'All cranes' row. Counts show how many moves had bays."""
    done = completed(moves)
    done = done[done[by].notna()] if by else done

    def _summ(frame):
        return pd.Series({
            "moves": len(frame),
            "moves_with_slots": int(frame["laden_slots"].notna().sum()),
            "avg_laden_slots": frame["laden_slots"].mean(),
            "avg_reposition_slots": frame["reposition_slots"].mean(),
            "avg_total_slots": frame["total_slots"].mean(),
            "total_slots": frame["laden_slots"].sum() + frame["reposition_slots"].sum(),
            "avg_laden_m": frame["laden_m"].mean(),
            "avg_reposition_m": frame["reposition_m"].mean(),
        })

    rows = [_summ(g).rename(k) for k, g in done.groupby(by)] if by else []
    overall = _summ(done).rename("All cranes")
    table = pd.DataFrame(rows + [overall])
    table.index.name = by or "scope"
    return table.reset_index()


# ---- Rail planning -----------------------------------------------------------------
def _rail_interchange_moves(moves):
    """Train moves between a railcar slot and an interchange bay."""
    tm = moves[moves["train_visit_id"].notna()
               & moves["train_direction"].isin(["Discharged", "Loaded"])].copy()
    discharge = tm["train_direction"].eq("Discharged")
    tm["railcar_location"] = tm["source_location"].where(discharge, tm["target_location"])
    tm["interchange_location"] = tm["target_location"].where(discharge, tm["source_location"])
    tm["railcar_bay"] = tm["source_bay"].where(discharge, tm["target_bay"])
    tm["interchange_bay"] = tm["target_bay"].where(discharge, tm["source_bay"])
    on_interchange = tm["interchange_location"].fillna("").str[:2].isin(config.INTERCHANGE_AREAS)
    return tm[on_interchange & tm["railcar_bay"].notna() & tm["interchange_bay"].notna()]


def rail_placement(moves):
    """Planning quality of each train move's interchange slot.

    offset_bays      how far the planned interchange bay is from directly opposite
                     the railcar slot, along the rail.
    unavoidable_bays distance from the railcar slot to the nearest bay that
                     exists in that interchange area (INTERCHANGE_BAY_RANGE):
                     slots rarely line up exactly with a bay, and railcars
                     beyond the end of the stacks cannot be served opposite.
    excess_bays      offset beyond that: gantry travel the plan added.
    well_placed      excess within PLACEMENT_TOLERANCE_BAYS.
    Uses the plan, so it covers moves not yet executed."""
    pm = _rail_interchange_moves(moves)
    metres = config.RAIL_BAY_PITCH_MM / 1000.0
    pm["offset_bays"] = (pm["interchange_bay"] - pm["railcar_bay"]).abs()
    pm["area"] = pm["interchange_location"].str[:2]
    pm["nearest_bay"] = [_nearest_bay(b, a) for b, a in zip(pm["railcar_bay"], pm["area"])]
    pm["unavoidable_bays"] = (pm["railcar_bay"] - pm["nearest_bay"]).abs()
    pm["excess_bays"] = (pm["offset_bays"] - pm["unavoidable_bays"]).clip(lower=0)
    pm["excess_m"] = pm["excess_bays"] * metres
    pm["offset_m"] = pm["offset_bays"] * metres
    pm["railcar_m"] = pm["railcar_bay"] * metres
    pm["interchange_m"] = pm["interchange_bay"] * metres
    pm["well_placed"] = pm["excess_bays"] <= config.PLACEMENT_TOLERANCE_BAYS
    return pm


def _nearest_bay(railcar_bay, area):
    lo, hi = config.INTERCHANGE_BAY_RANGE.get(area, (-np.inf, np.inf))
    return float(np.clip(round(railcar_bay), lo, hi))


def _ideal_sequence_bays(railcar_bays, area):
    """Least gantry travel for a set of discharges: each container grounded
    at the nearest real bay to its railcar slot, and the crane sweeping along
    the train once (in whichever direction is shorter). For loads the path is
    the same distance in reverse."""
    positions = sorted(railcar_bays)
    nearest = {p: _nearest_bay(p, area) for p in positions}
    laden = sum(abs(p - nearest[p]) for p in positions)

    def sweep(order):
        return sum(abs(order[i + 1] - nearest[order[i]]) for i in range(len(order) - 1))

    return laden + min(sweep(positions), sweep(positions[::-1]))


def rail_gantry_efficiency(moves):
    """Per rail crane and train visit: actual gantry travel of executed train moves
    against the least travel for the same containers.

    actual   laden travel + empty travel between consecutive moves (in the
             order the crane lifted them).
    ideal    _ideal_sequence_bays over the same containers.
    efficiency = 100 * ideal / actual (100 = no avoidable travel)."""
    pm = rail_placement(moves)
    lifted = pm[pm["crane_id"].notna() & pm["lifted_ts"].notna()]
    metres = config.RAIL_BAY_PITCH_MM / 1000.0
    rows = []
    for (crane, visit), group in lifted.sort_values("lifted_ts").groupby(["crane_id", "train_visit_id"]):
        # Empty travel only between moves of this crane on this train.
        order = group.reset_index(drop=True)
        start = order["railcar_bay"].where(order["train_direction"].eq("Discharged"), order["interchange_bay"])
        end = order["interchange_bay"].where(order["train_direction"].eq("Discharged"), order["railcar_bay"])
        laden = order["offset_bays"].sum()
        empty = np.abs(start.iloc[1:].to_numpy() - end.iloc[:-1].to_numpy()).sum()
        actual = laden + empty
        ideal = _ideal_sequence_bays(order["railcar_bay"].tolist(), order["area"].mode().iloc[0])
        rows.append({
            "crane_id": crane, "train_visit_id": visit, "moves": len(order),
            "laden_m": laden * metres, "empty_m": empty * metres,
            "actual_m": actual * metres, "ideal_m": ideal * metres,
            "avoidable_m": max(actual - ideal, 0) * metres,
            "efficiency": 100.0 if actual <= 0 else min(100.0, 100.0 * ideal / actual),
        })
    return pd.DataFrame(rows, columns=["crane_id", "train_visit_id", "moves", "laden_m", "empty_m",
                                       "actual_m", "ideal_m", "avoidable_m", "efficiency"])


def rail_planning_summary(moves):
    """Headline rail planning numbers for the selected moves."""
    pm = rail_placement(moves)
    eff = rail_gantry_efficiency(moves)
    actual = eff["actual_m"].sum()
    return {
        "planned_moves": len(pm),
        "placement_score": pm["well_placed"].mean() * 100 if len(pm) else np.nan,
        "avg_excess_m": pm["excess_m"].mean(),
        "total_excess_m": pm["excess_m"].sum(),
        "executed_moves": int(eff["moves"].sum()),
        "gantry_efficiency": (100.0 * eff["ideal_m"].sum() / actual) if actual > 0 else np.nan,
        "avg_gantry_m_per_move": actual / eff["moves"].sum() if len(eff) and eff["moves"].sum() else np.nan,
        "avoidable_m": eff["avoidable_m"].sum(),
    }


# ---- Train timings ---------------------------------------------------------------
TRAIN_PHASES = ["Wait for work", "Wait for crane", "Discharge", "Between discharge and load",
                "Load", "Wait to depart"]


def _span(start, end):
    if pd.notna(start) and pd.notna(end) and end >= start:
        return (end - start).total_seconds() / 60.0
    return np.nan


def train_timings(visits, moves, log_end=None):
    """Per-visit timings built from the visit's own linked moves. Pass all of
    them: with moves missing, a phase would seem to start late or end early.

    Milestones (all observed unless the basis column says otherwise):
      arrival            railcars placed on track (else ETA, see arrival_basis)
      first request      first discharge move requested
      first lift         first discharge container lifted
      last discharge     last discharge move completed
      first load lift    first load container lifted
      last load          last load move completed
      departure          railcars removed (else last completion once all done)

    A phase is finished when none of its moves is still open, or when the train
    has left. A cancelled move does not keep it open. Open phases (work still in progress at the end of the logs) run to
    `log_end` and are marked open so they are never mistaken for finished."""
    rows = []
    for _, v in visits.iterrows():
        vid = v["train_visit_id"]
        vm = moves[moves["train_visit_id"] == vid]
        disc = vm[vm["train_direction"] == "Discharged"]
        load = vm[vm["train_direction"] == "Loaded"]
        arrival = v.get("arrival_ts")
        departure = v.get("departure_ts")
        work = pd.concat([disc, load])

        first_request = work["requested_ts"].min()
        first_lift = work["lifted_ts"].min()
        d_first_lift = disc["lifted_ts"].min()
        d_done = pd.notna(departure) or disc["status"].isin(FINISHED).all()
        d_last = disc["completed_ts"].max() if d_done else log_end
        l_first_lift = load["lifted_ts"].min()
        l_done = pd.notna(departure) or load["status"].isin(FINISHED).all()
        l_last = load["completed_ts"].max() if l_done else log_end
        work_end = l_last if pd.notna(l_last) else d_last
        still_worked = not d_done or not l_done

        phases = {
            "Wait for work": _span(arrival, first_request),
            "Wait for crane": _span(first_request, first_lift),
            "Discharge": _span(d_first_lift, d_last) if len(disc) else np.nan,
            "Between discharge and load": (_span(d_last, l_first_lift)
                                           if len(disc) and len(load) and d_done else np.nan),
            "Load": _span(l_first_lift, l_last) if len(load) else np.nan,
            "Wait to depart": _span(work_end, departure),
        }
        rows.append({
            "train_visit_id": vid,
            "track_id": v.get("track_id"),
            "eta": v.get("eta"),
            "arrival": arrival,
            "arrival_basis": v.get("arrival_basis"),
            "planned_departure": v.get("planned_departure_ts"),
            "departure": departure,
            "departure_basis": v.get("departure_basis"),
            "first_request": first_request,
            "first_lift": first_lift,
            "discharge_start": d_first_lift, "discharge_end": d_last,
            "load_start": l_first_lift, "load_end": l_last, "work_end": work_end,
            "discharge_moves": len(disc),
            "discharge_completed": int(disc["is_completed"].sum()),
            "load_moves": len(load),
            "load_completed": int(load["is_completed"].sum()),
            "discharge_open": not d_done,
            "load_open": not l_done,
            "still_worked": still_worked,
            "eta_delay_minutes": _span(v.get("eta"), arrival) if v.get("arrival_basis") == "Railcars placed on track" else np.nan,
            "dwell_minutes": _span(arrival, departure if pd.notna(departure) else (log_end if still_worked else None)),
            "avg_discharge_wait_minutes": disc["wait_minutes"].mean(),
            "avg_load_wait_minutes": load["wait_minutes"].mean(),
            "avg_discharge_handling_minutes": disc["handling_minutes"].mean(),
            "avg_load_handling_minutes": load["handling_minutes"].mean(),
            **phases,
        })
    return pd.DataFrame(rows)


def train_move_waits(moves):
    """Per-container train timings: how long each container waited for a
    crane after its move was requested, and how long the handling took."""
    tm = moves[moves["train_visit_id"].notna()
               & moves["train_direction"].isin(["Discharged", "Loaded"])].copy()
    return tm


def fmt_minutes(value):
    if value is None or pd.isna(value):
        return "—"
    total = int(round(value))
    hours, minutes = divmod(total, 60)
    return f"{hours}h {minutes:02d}m" if hours else f"{minutes} min"
