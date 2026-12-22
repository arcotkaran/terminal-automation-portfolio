"""Train visits: which moves belong to a train, and when it arrived and left."""
from bisect import bisect_right
from collections import defaultdict
from datetime import datetime

from kpi_core import messages
from kpi_core.evidence import FINISHED

LINK_BASIS = "last recorded position of the unit before the move was ordered"
ARRIVAL_PLACED = "Railcars placed on track"
ARRIVAL_ETA = "Timetable ETA (not observed)"
DEPARTURE_REMOVED = "Railcars removed from track"
DEPARTURE_LAST_MOVE = "Last move completed (no removal seen)"
DEPARTURE_OPEN = "Still being worked at end of logs"


def build_visits(announcements, placements):
    """{visit id: visit}. A visit can be known from its timetable announcement,
    from its railcars being placed on a track, or both."""
    visits = {}

    def visit(visit_id):
        return visits.setdefault(visit_id, dict(
            train_visit_id=visit_id, service=None, track_id=None, eta=None, announced_ts=None,
            placed_ts=None, planned_departure_ts=None, removed_ts=None, cars=set(), slots=[]))

    by_time = lambda m: m["at"]
    for m in sorted((m for m in announcements if m["at"] and m["visit_id"]), key=by_time):
        v = visit(m["visit_id"])
        v["announced_ts"] = v["announced_ts"] or messages.to_local(m["at"])
        v["service"], v["eta"] = m["service"] or v["service"], m["eta"] or v["eta"]
        v["cars"].update(m["cars"])
    for m in sorted((m for m in placements if m["at"] and m["visit_id"]), key=by_time):
        v = visit(m["visit_id"])
        v["placed_ts"] = v["placed_ts"] or messages.to_local(m["at"])
        v["track_id"] = m["track_id"] or v["track_id"]
        v["planned_departure_ts"] = m["planned_departure_ts"] or v["planned_departure_ts"]
        v["cars"].update(m["cars"])
        v["slots"] = m["slots"]     # a re-placed train stands where it was put last
    return visits


class CarRegister:
    """Which visit a railcar belonged to at a given time.

    Railcars come back on later trains, so a plain car -> visit lookup would
    credit yesterday's moves to today's train."""

    def __init__(self, visits):
        self._starts = defaultdict(list)
        for visit_id, v in visits.items():
            start = v["placed_ts"] or v["announced_ts"]
            for car in v["cars"]:
                self._starts[car].append((start, visit_id))
        for entries in self._starts.values():
            entries.sort()

    def visit_at(self, car_id, ts):
        entries = self._starts.get(car_id)
        if not entries or ts is None:
            return None
        index = bisect_right(entries, (ts, "\uffff")) - 1
        return entries[max(index, 0)][1]


def infer_car_sources(moves, position_messages, register):
    """Fill in where a not-yet-lifted unit stands, when that is a railcar.

    A discharge is ordered while the unit is still on the train, and the order
    names only the target. The unit's last recorded position before the order
    (a report, a lift or a landing) is evidence of the source. Returns move_link_basis rows, so every
    inferred value can be told apart from an observed one."""
    history = defaultdict(list)
    for m in position_messages:
        if m["at"] and m["location"] and m["unit_no"]:
            history[m["unit_no"]].append((messages.to_local(m["at"]), m["location"]))
    for entries in history.values():
        entries.sort()
    rows = []
    for move in moves:
        if move["source_location"] or not move["requested_ts"]:
            continue
        entries = history.get(move["unit_no"], [])
        index = bisect_right(entries, (move["requested_ts"], "\uffff")) - 1
        if index < 0:
            continue
        ts, location = entries[index]
        if register.visit_at(messages.car_of(location), move["requested_ts"]):
            move["source_location"] = location
            rows.append(dict(move_id=move["move_id"], field="source_location", value=location,
                             basis=LINK_BASIS, evidence_ts=ts))
    return rows


def _move_time(move):
    return move["requested_ts"] or move["assigned_ts"] or move["lifted_ts"] or move["log_ts"]


def link_moves(moves, visits, register):
    """Set train_visit_id and train_direction on every move that touches a railcar."""
    for move in moves:
        source, target = (messages.car_of(move[k]) for k in ("source_location", "target_location"))
        visit_id = register.visit_at(source or target, _move_time(move)) if source or target else None
        move["train_visit_id"], move["train_direction"] = visit_id, None
        if visit_id:
            cars = visits[visit_id]["cars"]
            on_train = {"source": source in cars, "target": target in cars}
            if all(on_train.values()):
                move["train_direction"] = "Restow"
            elif on_train["source"] and not target:
                move["train_direction"] = "Discharged"
            elif on_train["target"] and not source:
                move["train_direction"] = "Loaded"
            else:
                move["train_direction"] = "Unclear"


def resolve_departures(visits, removals, moves, register):
    """Match railcar removals to visits. Returns the removals that were ignored.

    A removal is a departure only if it comes after the last recorded activity
    of the train's moves. Earlier ones are clean-up of an old registration."""
    last_activity = {}
    for move in moves:
        visit_id = move.get("train_visit_id")
        if visit_id:
            stamps = [move[k] for k in ("requested_ts", "assigned_ts", "lifted_ts", "landed_ts", "completed_ts")]
            latest = max((s for s in stamps if s), default=None)
            if latest:
                last_activity[visit_id] = max(latest, last_activity.get(visit_id, datetime.min))
    ignored = []
    for removal in sorted((r for r in removals if r["at"]), key=lambda r: r["at"]):
        ts = messages.to_local(removal["at"])
        visit_id = next((v for v in (register.visit_at(c, ts) for c in removal["cars"]) if v), None)
        if visit_id is None:
            continue
        visit = visits[visit_id]
        if ts < last_activity.get(visit_id, visit["placed_ts"] or ts):
            ignored.append((visit_id, ts))
        elif visit["removed_ts"] is None:
            visit["removed_ts"] = ts
    return ignored


def visit_row(visit, moves):
    """One row of train_visits. The basis columns say what each time rests on."""
    groups = {d: [m for m in moves if m["train_direction"] == d] for d in ("Discharged", "Loaded", "Restow")}
    if visit["placed_ts"]:
        arrival, arrival_basis = visit["placed_ts"], ARRIVAL_PLACED
    elif visit["eta"]:
        arrival, arrival_basis = visit["eta"], ARRIVAL_ETA
    else:
        arrival = arrival_basis = None
    if visit["removed_ts"]:
        departure, departure_basis = visit["removed_ts"], DEPARTURE_REMOVED
    elif any(m["status"] not in FINISHED for m in moves):
        departure, departure_basis = None, DEPARTURE_OPEN
    else:
        departure = max((m["completed_ts"] for m in moves if m["completed_ts"]), default=None)
        departure_basis = DEPARTURE_LAST_MOVE if departure else None
    teu = lambda group: round(sum(m["teu"] or 0.0 for m in group), 2)
    row = {k: visit[k] for k in ("train_visit_id", "service", "track_id", "eta", "announced_ts",
                                 "placed_ts", "planned_departure_ts")}
    row.update(arrival_ts=arrival, arrival_basis=arrival_basis, departure_ts=departure,
               departure_basis=departure_basis, car_count=len(visit["cars"]),
               discharge_count=len(groups["Discharged"]), load_count=len(groups["Loaded"]),
               restow_count=len(groups["Restow"]), teu_discharged=teu(groups["Discharged"]),
               teu_loaded=teu(groups["Loaded"]))
    return row
