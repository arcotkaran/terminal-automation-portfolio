"""Write a simulated terminal day as log files, faults included.

Two invented systems report on the same work: the *planner* (move ids, UTC
times, full positions) and the *controller* (job ids, EQ-nn crane names, local
times without offset, positions without tier). The parser has to put the two
views together.

Every deliberate fault is recorded as an expected integrity finding, so the
tests can compare what the parser reports with what was really injected.
"""
import gzip
import io
import json
import os
import random
import shutil
import zipfile
from datetime import timedelta

import pytz

from kpi_core import config
from synthetic.simulate import (CAR, CAR_GAP_MM, CAR_LENGTH_MM, CELL_CENTRE_MM, START, Simulation)

SITE_TZ = pytz.timezone(config.SITE_TIMEZONE)
ALIAS = {v: k for k, v in config.CRANE_ALIASES.items()}
S = lambda seconds: timedelta(seconds=seconds)

# Fault -> integrity categories it must produce for the affected move.
FAULTS = {
    "lost_order": ["incomplete_lifecycle"],         # the order never reached the log
    "clock_skew": ["out_of_order_lifecycle"],       # landing stamped before the lift
    "job_retry": ["repeated_assignment"],           # job failed, assigned again
    "unit_mismatch": ["conflicting_unit"],          # completion names another unit
    "duplicate_order": ["incomplete_lifecycle"],    # + two ambiguous links, see below
    "bad_clock": ["invalid_timestamp"],             # impossible time in a status copy
    "wrong_crane": ["crane_zone_rule"],             # rail crane in the yard stacks
}


# ---- XML ------------------------------------------------------------------------
def _render(node, prefix):
    tag, attrs, content = node
    attributes = "".join(f' {k}="{v}"' for k, v in attrs.items() if v is not None)
    if content is None:
        return f"<{prefix}{tag}{attributes}/>"
    inner = content if isinstance(content, str) else "".join(_render(c, prefix) for c in content)
    return f"<{prefix}{tag}{attributes}>{inner}</{prefix}{tag}>"


def _stamp(ts, source):
    if source == "planner":
        ts = SITE_TZ.localize(ts).astimezone(pytz.utc)
        return f"{ts:%Y-%m-%dT%H:%M:%S}.{ts.microsecond // 1000:03d}Z"
    return f"{ts:%Y-%m-%dT%H:%M:%S}.{ts.microsecond // 1000:03d}"


def _xml(name, ts, source, children, at=None):
    prefix, declaration = ("", "xmlns") if source == "planner" else ("c:", "xmlns:c")
    root = (name, {declaration: config.NAMESPACE, "at": at or _stamp(ts, source), "source": source}, None)
    action = [c for c in children if c[0] == "@action"]
    if action:
        root[1]["action"] = action[0][1]
    body = [c for c in children if c[0] != "@action"]
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + _render((name, root[1], body), prefix)


def _position(location, with_tier=True):
    if location[0] == CAR:
        return ("Position", dict(car=location[1], well="1", cell=location[2], tier="1"), None)
    area, bay, row, tier = location
    return ("Position", dict(area=area, bay=f"{bay:03d}", row=row, tier=tier if with_tier else None), None)


# ---- Log writer --------------------------------------------------------------------
class LogWriter:
    def __init__(self, simulation, seed):
        self.sim = simulation
        self.rng = random.Random(seed * 7919 + 1)
        self.entries = []           # (time written, text)
        self.expected = []          # integrity findings that must be reported

    def entry(self, ts, source, body):
        """Entries are written shortly after the event, a few much later."""
        delay = self.rng.uniform(5, 60) if self.rng.random() < 0.02 else self.rng.uniform(0.005, 0.4)
        self.entries.append((ts + S(round(delay, 3)), len(self.entries), source, body))

    def message(self, name, ts, source, *children, at=None, cut=None):
        if ts > self.sim.end:
            return
        body = _xml(name, ts, source, children, at)
        if cut:
            body = body[:int(len(body) * cut)]
        elif self.rng.random() < 0.05:
            body += "\n-- end of entry"     # text some loggers append
        self.entry(ts, source, body)

    # ---- Moves ----------------------------------------------------------------------
    def order(self, move, ts=None, move_id=None):
        self.message("MoveOrdered", ts or move.requested, "planner",
                     ("Move", dict(id=move_id or move.id, order=f"ORD-{(move_id or move.id)[1:]}",
                                   kind=move.kind, flow=move.flow), None),
                     ("Unit", dict(no=move.unit.no), None), _position(move.target))

    def state(self, move, state, ts, job=None, unit=None, copies=("planner", "controller"), at=None):
        for source in copies:
            children = [("Move", dict(id=move.id), None), ("State", {}, state),
                        ("Unit", dict(no=unit or move.unit.no), None)]
            if move.assigned:
                crane = move.crane if source == "planner" else ALIAS[move.crane]
                children.append(("Crane", dict(id=crane), None))
            if source == "controller" and job:
                children.append(("Job", dict(id=job), None))
            self.message("MoveStateChanged", ts, source, *children, at=at)

    def handled(self, move, action, ts, location, job, copies):
        for source in copies:
            children = [("@action", action), ("Unit", dict(no=move.unit.no), None),
                        _position(location, with_tier=source == "planner"),
                        ("Crane", dict(id=move.crane if source == "planner" else ALIAS[move.crane]), None)]
            if source == "controller":
                children.append(("Job", dict(id=job), None))
            self.message("UnitHandled", ts, source, *children)

    def job(self, move, ts, job):
        steps = [("Step", dict(id=f"{job}-{n}", type=kind),
                  [("Unit", dict(no=move.unit.no), None), _position(place, with_tier=False)])
                 for n, (kind, place) in enumerate((("lift", move.source), ("land", move.target)), 1)]
        self.message("JobIssued", ts, "controller", ("Job", dict(id=job), None),
                     ("Crane", dict(id=ALIAS[move.crane]), None), *steps)

    def phase(self, move, phase, ts, job):
        children = [("Crane", dict(id=ALIAS[move.crane]), None), ("Phase", {}, phase)]
        if phase != "Idle":
            children.append(("Job", dict(id=job), None))
        self.message("CranePhaseChanged", ts, "controller", *children)

    def move(self, move):
        fault, job, landed = move.fault, move.job, move.landed
        both, planner = ("planner", "controller"), ("planner",)
        if fault == "wrong_crane":
            move.crane = "CRANE-01"
        if fault != "lost_order":
            self.order(move)
        for blocker in move.blockers:
            self.message("UnitBlocked", move.requested + S(1), "planner", ("Move", dict(id=move.id), None),
                         ("Unit", dict(no=move.unit.no), None), ("Blocker", dict(no=blocker.no), None),
                         ("Crane", dict(id=move.crane), None))
        if move.assigned:
            self.job(move, move.assigned - S(2), job)
            self.state(move, "Assigned", move.assigned, job)
        if move.outcome != "Completed":
            self.state(move, move.outcome, move.ended, copies=planner)
            return
        self.phase(move, "TravelEmpty", move.assigned + S(1), job)
        if fault == "job_retry":
            job = "R" + job
            retry = move.assigned + S(15)
            self.job(move, retry - S(2), job)
            self.state(move, "Assigned", retry, job)
            self.phase(move, "TravelEmpty", retry + S(1), job)
        if fault == "bad_clock":
            self.state(move, "Assigned", move.assigned, copies=planner, at=f"{move.assigned:%Y-%m-%d}T25:61:00Z")
        if fault == "clock_skew":
            landed = move.lifted - S(30)
        if fault == "duplicate_order":
            # A second order for the same unit is open at the same time, and the
            # lift is reported without a job: nothing says which move it was.
            self.order(move, move.requested + S(5), move_id=f"{move.id}D")
            copies = planner
        else:
            copies = planner if self.rng.random() < 0.03 and not fault else both
        self.phase(move, "Lifting", move.lifted - S(12), job)
        self.handled(move, "lifted", move.lifted, move.source, job, copies)
        self.phase(move, "TravelLaden", move.lifted + S(2), job)
        self.phase(move, "Landing", move.landed - S(8), job)
        self.handled(move, "landed", landed, move.target, job, copies)
        self.state(move, "Completed", move.completed, job,
                   unit="DEMO9999999" if fault == "unit_mismatch" else None)
        self.phase(move, "Idle", move.completed + S(1), job)
        if fault == "duplicate_order":
            self.message("MoveStateChanged", move.completed + S(20), "planner",
                         ("Move", dict(id=f"{move.id}D"), None), ("State", {}, "Cancelled"),
                         ("Unit", dict(no=move.unit.no), None))
        for category in FAULTS.get(fault, ()):
            self.expected.append((category, move.id))
        if fault == "duplicate_order":
            self.expected += [("ambiguous_link", None)] * 2

    # ---- Everything else ---------------------------------------------------------------
    def train(self, train, stale):
        self.message("TrainAnnounced", max(train.announced, START), "planner",
                     ("Visit", dict(id=train.id, service=train.service, eta=_stamp(train.eta, "planner")), None),
                     *[("Car", dict(id=c), None) for c in train.cars])
        cars = [("Car", dict(id=car, seq=n, lengthMm=CAR_LENGTH_MM, gapMm=CAR_GAP_MM),
                 [("Cell", dict(well="1", id=cell, centreMm=mm), None) for cell, mm in CELL_CENTRE_MM.items()])
                for n, car in enumerate(train.cars, 1)]
        self.message("ConsistPlaced", train.placed, "planner", ("Track", dict(id=train.track, originMm=train.origin_mm), None),
                     ("Visit", dict(id=train.id, plannedDeparture=_stamp(train.planned_departure, "planner")), None), *cars)

        def removed(ts):
            self.message("ConsistRemoved", ts, "planner", ("Track", dict(id=train.track), None),
                         *[("Car", dict(id=c), None) for c in train.cars])
        if stale:
            # Clean-up of an old registration, sent just after the new one.
            removed(train.placed + S(45))
            self.expected.append(("stale_removal", None))
        removed(train.removed)

    def unit(self, unit):
        self.message("UnitReported", unit.appeared + S(self.rng.randrange(1, 20)), "planner",
                     ("Unit", dict(no=unit.no, sizeType=unit.size_type, weightKg=unit.weight_kg,
                                   heightMm=2896 if unit.size_type.startswith("45") else 2591,
                                   direction=unit.direction, load=unit.load), None),
                     _position(unit.origin))

    def loose_faults(self, count):
        """Faults that belong to no move: an unknown unit and a cut-off message."""
        hours = (self.sim.end - START).total_seconds() / 3600
        for n in range(count):
            ts = START + timedelta(hours=self.rng.uniform(0.1, 0.9) * hours)
            ts = ts.replace(microsecond=ts.microsecond // 1000 * 1000)
            self.message("UnitHandled", ts, "planner", ("@action", "lifted"),
                         ("Unit", dict(no=f"DEMO88{n:05d}"), None), _position(("YA", 10 + n, "A", 1)),
                         ("Crane", dict(id="CRANE-04"), None))
            self.message("CraneModeReported", ts + S(3), "controller", ("Crane", dict(id="EQ-21"), None),
                         ("Mode", {}, "Automatic"), ("Available", {}, "true"), cut=0.8)
            self.expected += [("unmatched_event", None), ("unparseable_message", None)]

    def write_all(self, faults):
        if faults:
            self._assign_faults(faults)
        for unit in self.sim.units:
            self.unit(unit)
        for n, train in enumerate(self.sim.trains):
            self.train(train, stale=bool(faults) and n == 0)
        for move in self.sim.moves:
            self.move(move)
        for ts, crane, mode in self.sim.modes:
            self.message("CraneModeReported", ts, "controller", ("Crane", dict(id=ALIAS[crane]), None),
                         ("Mode", {}, mode), ("Available", {}, "true"))
        if faults:
            self.loose_faults(faults)
        ts = START
        while ts < self.sim.end:                        # lines that carry no message
            self.entry(ts, "bus", "heartbeat ok")
            ts += timedelta(minutes=1)
        self.entries.sort()

    def _assign_faults(self, per_kind):
        """Give each fault kind `per_kind` finished yard moves, one per unit."""
        moves_of = {}
        for m in self.sim.moves:
            moves_of.setdefault(m.unit.no, []).append(m)
        pool = [m for m in self.sim.moves if m.outcome == "Completed" and m.flow != "rail"
                and m.completed < self.sim.end - timedelta(minutes=5) and len(moves_of[m.unit.no]) == 1]
        in_yard = [m for m in pool if m.kind == "Housekeeping"]
        for kind in FAULTS:
            for _ in range(per_kind):
                source = [m for m in (in_yard if kind == "wrong_crane" else pool) if m.fault is None]
                if not source:
                    raise ValueError("Not enough finished moves for the requested faults; use more hours")
                self.rng.choice(source).fault = kind


# ---- Files -----------------------------------------------------------------------------
def _line(ts, source, body):
    return f"[{ts:%Y-%m-%d %H:%M:%S}.{ts.microsecond // 1000:03d}] INFO  bus.{source} - {body}\n"


def _zip(members):
    """Zip with fixed member times, so equal input gives equal bytes."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in members:
            archive.writestr(zipfile.ZipInfo(name, (2030, 1, 1, 0, 0, 0)), content, zipfile.ZIP_DEFLATED)
    return buffer.getvalue()


def write_files(entries, out_dir, chunks=8):
    """Deliver the log in the shapes real rotation produces: plain, gzip, zip,
    one zip of zips holding the newest part, and one file delivered twice."""
    os.makedirs(out_dir, exist_ok=True)
    size = -(-len(entries) // chunks)
    parts = ["".join(_line(ts, source, body) for ts, _, source, body in entries[i:i + size]).encode("utf-8")
             for i in range(0, len(entries), size)]
    single, bundled = parts[:-3], parts[-3:]
    files = {}
    for n, part in enumerate(single, 1):
        name = f"events-{n:03d}.log"
        if n % 3 == 1:
            files[name + ".zip"] = _zip([(name, part)])
        elif n % 3 == 2:
            files[name + ".gz"] = gzip.compress(part, mtime=0)
        else:
            files[name] = part
    files["events-bundle.zip"] = _zip([("events-live.log", bundled[-1])] + [
        (f"events-live.log.{n}.zip", _zip([(f"events-live.log.{n}", part)]))
        for n, part in enumerate(reversed(bundled[:-1]), 1)])
    files["redelivered/events-001.log.zip"] = files["events-001.log.zip"]
    for name, content in files.items():
        path = os.path.join(out_dir, *name.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(content)
    return sorted(files)


def generate(out_dir, seed=7, hours=24.0, faults=2, chunks=8, clean=False):
    """Simulate, write the log files and return a manifest of what is in them."""
    if clean and os.path.isdir(out_dir):
        shutil.rmtree(out_dir)
    simulation = Simulation(seed, hours)
    writer = LogWriter(simulation, seed)
    writer.write_all(faults)
    files = write_files(writer.entries, out_dir, chunks)
    end = simulation.end
    ordered = [m for m in simulation.moves if m.requested <= end]
    return {
        "seed": seed, "hours": hours, "files": files, "entries": len(writer.entries),
        "moves_ordered": len(ordered),
        "moves_completed": sum(m.outcome == "Completed" and m.completed <= end for m in ordered),
        "moves_cancelled": sum(m.outcome == "Cancelled" and m.ended <= end for m in ordered),
        "rehandles": sum(m.kind == "Rehandle" for m in ordered),
        "trains": len(simulation.trains),
        "expected_issues": sorted(writer.expected, key=lambda e: (e[0], e[1] or "")),
    }


def save_manifest(manifest, path):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2)
