"""A small simulation of an invented terminal.

Produces plain Python objects (moves, trains, crane modes); emit.py turns them
into log messages. All rates, times and distances are made-up demo values. The
same seed always gives the same terminal day.
"""
import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from kpi_core import config

CAR = "RC"      # first element of a railcar location
START = datetime(2030, 3, 4, 6, 0)      # an arbitrary Monday in the future, site time

RAIL_CRANES = [c for c, k in config.CRANE_CLASSES.items() if k == "Rail"]
AREA_CRANES = {"YA": ["CRANE-04", "CRANE-05", "CRANE-06"], "YB": ["CRANE-07", "CRANE-08"]}
YARD_BAYS, ROWS, MAX_TIER = 50, "ABCDEF", 4
CAR_LENGTH_MM, CAR_GAP_MM = 20000, 900
CELL_CENTRE_MM = {"A20": 5000, "B20": 15000, "C40": 10000}
SIZE_TYPES = {20: ["22G1", "22R1"], 40: ["42G1", "45G1", "45R1"]}


@dataclass
class Unit:
    no: str
    feet: int
    size_type: str
    weight_kg: int
    direction: str
    load: str
    location: tuple = None          # ("YA", bay, row, tier) or ("RC", car, cell)
    origin: tuple = None            # where it stood when it was first reported
    appeared: datetime = START
    free_at: datetime = START       # when its previous move finished


@dataclass
class Move:
    id: str
    job: str
    unit: Unit
    kind: str                       # Productive / Housekeeping / Rehandle
    flow: str                       # rail / road / warehouse / yard
    crane: str
    source: tuple
    target: tuple
    requested: datetime
    assigned: datetime = None
    lifted: datetime = None
    landed: datetime = None
    completed: datetime = None
    outcome: str = "Completed"      # or Cancelled / Rejected
    ended: datetime = None
    blockers: list = field(default_factory=list)
    fault: str = None               # set by emit.py


@dataclass
class Train:
    id: str
    service: str
    track: str
    area: str
    eta: datetime
    announced: datetime
    placed: datetime
    planned_departure: datetime
    origin_mm: int
    cars: list
    removed: datetime = None
    units: list = field(default_factory=list)


class Simulation:
    def __init__(self, seed=7, hours=24.0):
        self.rng = random.Random(seed)
        self.end = START + timedelta(hours=hours)
        self.moves, self.trains, self.units, self.modes = [], [], [], []
        self.stacks = {}                                # (area, bay, row) -> [Unit]
        self.crane_free = {c: START for c in config.CRANE_CLASSES}
        self.crane_bay = {c: self.rng.uniform(5, 45) for c in config.CRANE_CLASSES}
        self._ids = {"move": 100000, "job": 500000, "unit": 0}
        self._run()

    # ---- Helpers --------------------------------------------------------------
    def _next(self, name):
        self._ids[name] += 1
        return self._ids[name]

    def _minutes(self, low, high):
        return timedelta(seconds=round(self.rng.uniform(low, high) * 60, 3))

    def _unit(self, direction, feet=None):
        feet = feet or self.rng.choice([20, 40, 40])
        load = "Empty" if self.rng.random() < 0.25 else "Full"
        weight = self.rng.randrange(2200, 4000, 10) if load == "Empty" else self.rng.randrange(8000, 28000, 10)
        # "DEMO" is not a valid owner code (those end in U, J or Z), so no unit
        # number here can belong to a real container.
        unit = Unit(f"DEMO{self._next('unit') * 37 % 10**7:07d}", feet,
                    self.rng.choice(SIZE_TYPES[feet]), weight, direction, load)
        self.units.append(unit)
        return unit

    def _place(self, unit, slot):
        stack = self.stacks.setdefault(slot[:3], [])
        stack.append(unit)
        unit.location = (*slot[:3], len(stack))
        unit.origin = unit.origin or unit.location

    def _free_slot(self, area, near=None, spread=6):
        low, high = config.INTERCHANGE_BAY_RANGE.get(area, (1, YARD_BAYS))
        limit = MAX_TIER if area in config.STACK_AREAS else 2
        while True:
            bay = self.rng.randint(low, high) if near is None else round(self.rng.gauss(near, spread))
            slot = (area, min(max(bay, low), high), self.rng.choice(ROWS[:3] if area == "XA" else ROWS))
            if len(self.stacks.get(slot, [])) < limit:
                return slot
            spread += 1

    def bay_of(self, location, train=None):
        if location[0] != CAR:
            return location[1]
        offset = train.cars.index(location[1]) * (CAR_LENGTH_MM + CAR_GAP_MM) + CELL_CENTRE_MM[location[2]]
        return (train.origin_mm + offset - config.RAIL_BAY_ORIGIN_MM) / config.RAIL_BAY_PITCH_MM

    # ---- One move -----------------------------------------------------------------
    def _move(self, unit, target, kind, flow, cranes, requested, train=None, not_before=None):
        """Plan and execute one move on the crane that can start first."""
        requested = max(requested, unit.free_at + self._minutes(0.5, 2))
        crane = min(cranes, key=lambda c: (max(self.crane_free[c], requested),
                                           abs(self.crane_bay[c] - self.bay_of(unit.location, train))))
        source = unit.location
        move = Move(f"M{self._next('move')}", f"J{self._next('job')}", unit, kind, flow, crane,
                    source, None, requested)
        self.moves.append(move)
        start = max(self.crane_free[crane], requested, not_before or requested)
        move.assigned = start + self._minutes(0.1, 0.5)

        roll = self.rng.random()
        if train is None and kind == "Productive" and roll < 0.05:
            # Called off before a crane touched it; the unit stays where it is.
            move.outcome = "Rejected" if roll < 0.01 else "Cancelled"
            move.target = (*target[:3], 1)
            move.ended = requested + self._minutes(0.5, 6)
            if move.ended < move.assigned:
                move.assigned = None
            unit.free_at = move.ended
            return move

        travel = abs(self.crane_bay[crane] - self.bay_of(source, train))
        move.lifted = move.assigned + self._minutes(0.6, 1.2) + timedelta(seconds=round(travel * 2.5, 3))
        if source[0] != CAR:
            self.stacks[source[:3]].remove(unit)
        if target[0] == CAR:
            unit.location = move.target = target
        else:
            self._place(unit, target)
            move.target = unit.location
        carry = abs(self.bay_of(source, train) - self.bay_of(move.target, train))
        move.landed = move.lifted + self._minutes(0.8, 1.6) + timedelta(seconds=round(carry * 3.5, 3))
        move.completed = move.ended = move.landed + self._minutes(0.05, 0.2)
        unit.free_at = self.crane_free[crane] = move.completed
        self.crane_bay[crane] = self.bay_of(move.target, train)
        return move

    def _yard_move(self, unit, target, kind, flow, requested):
        """Move a stacked unit, first digging out whatever stands on top of it."""
        area = next(a for a in (unit.location[0], target[0]) if a in AREA_CRANES)
        cranes, not_before = AREA_CRANES[area], None
        blockers = []
        if unit.location[0] in config.STACK_AREAS:
            stack = self.stacks[unit.location[:3]]
            for blocker in reversed(stack[stack.index(unit) + 1:]):
                slot = self._free_slot(area, near=unit.location[1], spread=2)
                if slot == unit.location[:3]:
                    slot = self._free_slot(area)
                moved = self._move(blocker, slot, "Rehandle", "yard", cranes, requested)
                blockers.append((blocker, moved))
                not_before = moved.completed
        move = self._move(unit, target, kind, flow, cranes, requested, not_before=not_before)
        move.blockers = [b for b, _ in blockers]
        return move

    # ---- Work arriving at the terminal ----------------------------------------------
    def _stacked(self, area, now):
        """A random unit in the area that is not about to be moved already."""
        units = [u for (a, _, _), s in self.stacks.items() if a == area for u in s if u.free_at <= now]
        return self.rng.choice(units) if units else None

    def _yard_request(self, now):
        area = self.rng.choice(["YA", "YA", "YA", "YB", "YB"])
        roll = self.rng.random()
        if roll < 0.30:                                  # truck collects a unit
            unit, target, kind, flow = self._stacked(area, now), self._free_slot("XA"), "Productive", "road"
        elif roll < 0.58:                                # truck delivers a unit
            unit = self._unit("Export")
            self._place(unit, self._free_slot("XA"))
            unit.appeared = unit.free_at = now
            target, kind, flow = self._free_slot(area, near=unit.location[1]), "Productive", "road"
        elif roll < 0.72:
            unit, target, kind, flow = self._stacked(area, now), self._free_slot("XA"), "Productive", "warehouse"
        else:
            unit = self._stacked(area, now)
            near = unit.location[1] if unit else None
            target, kind, flow = self._free_slot(area, near=near, spread=9), "Housekeeping", "yard"
        if unit is None:
            return
        move = self._yard_move(unit, target, kind, flow, now)
        if move.outcome == "Completed" and move.target[0] == "XA":
            self.stacks[move.target[:3]].remove(unit)    # driven away
        elif move.outcome != "Completed" and unit.location[0] == "XA":
            self.stacks[unit.location[:3]].remove(unit)

    def _train(self, index, eta):
        rng = self.rng
        track, area = f"TK-{index % 2 + 1}", config.INTERCHANGE_AREAS[index % 2]
        placed = eta + self._minutes(-5, 25)
        # Railcars are drawn from a small pool, so they return on later trains.
        pool = [f"WGN{index % 2}{n:03d}" for n in range(1, 25)]
        train = Train(f"TRN-{101 + index}", f"SHUTTLE-{index % 3 + 1}", track, area, eta,
                      eta - timedelta(minutes=60), placed, eta + timedelta(hours=3), 24000,
                      rng.sample(pool, 14))
        self.trains.append(train)

        discharge = []
        for car in train.cars:
            for cell in (["C40"] if rng.random() < 0.6 else ["A20", "B20"]):
                if rng.random() < 0.85:
                    unit = self._unit("Import", 40 if cell == "C40" else 20)
                    unit.location = unit.origin = (CAR, car, cell)
                    unit.appeared = unit.free_at = placed
                    train.units.append(unit)
                    discharge.append(unit)
        exports = []
        for car in train.cars[:-1]:
            if rng.random() < 0.8:
                unit = self._unit("Export", 40)
                bay = self.bay_of((CAR, car, "C40"), train)
                self._place(unit, self._free_slot(area, near=bay, spread=3))
                unit.appeared = unit.free_at = placed
                train.units.append(unit)
                exports.append((unit, (CAR, car, "C40")))

        cranes = rng.sample(RAIL_CRANES, 2)
        ordered = placed + self._minutes(4, 15)
        for n, unit in enumerate(discharge):
            bay = self.bay_of(unit.location, train)
            # Most slots are planned opposite the railcar, the rest further away.
            slot = self._free_slot(area, near=bay, spread=0.4 if rng.random() < 0.7 else 8)
            self._move(unit, slot, "Productive", "rail", cranes, ordered + timedelta(seconds=20 * n), train)
        after = max((u.free_at for u in discharge), default=ordered)
        for n, (unit, target) in enumerate(exports):
            self._move(unit, target, "Productive", "rail", cranes,
                       after + self._minutes(3, 6) + timedelta(seconds=15 * n), train)
        train.removed = max(u.free_at for u in train.units) + self._minutes(8, 25)
        # Clear the interchange so that the next train finds room.
        for unit in discharge:
            if unit.location[0] == area and unit in self.stacks[unit.location[:3]]:
                yard = "YA" if area == "RA" else "YB"
                self._clearing.append((unit.free_at + self._minutes(10, 90), unit, yard))

    def _crane_modes(self):
        for crane in config.CRANE_CLASSES:
            now = START + self._minutes(0, 5)
            while now < self.end:
                roll = self.rng.random()
                mode = "Automatic" if roll < 0.9 else "Remote" if roll < 0.985 else "Manual"
                for _ in range(self.rng.randint(1, 3) if mode != "Automatic" else 1):
                    self.modes.append((now, crane, mode))
                    now += self._minutes(4, 6)

    def _run(self):
        self._clearing = []
        for area in config.STACK_AREAS:
            for _ in range(220):
                self._place(self._unit(self.rng.choice(["Import", "Export"])), self._free_slot(area))
        hours = (self.end - START).total_seconds() / 3600
        requests, now = [], START
        while now < self.end:
            busy = 1.5 if 7 <= now.hour < 18 else 0.7     # quieter nights
            now += timedelta(seconds=round(self.rng.expovariate(26 * busy / 3600), 3))
            requests.append((now, "yard", None))
        # The last train arrives shortly before the logs end, so there is always
        # one train still being worked.
        arrivals, eta, index = [], START + timedelta(hours=1), 0
        while eta < self.end - timedelta(hours=3.5):
            arrivals.append(eta)
            eta += timedelta(hours=4)
        arrivals.append(self.end - timedelta(minutes=50))
        requests += [(t, "train", n) for n, t in enumerate(arrivals)]
        requests.sort(key=lambda r: r[0])
        for now, what, index in requests:
            for item in sorted((c for c in self._clearing if c[0] <= now), key=lambda c: c[0]):
                self._clearing.remove(item)
                _, unit, yard = item
                if unit in self.stacks.get(unit.location[:3], []):
                    self._yard_move(unit, self._free_slot(yard, near=unit.location[1]), "Productive", "yard", item[0])
            self._train(index, now) if what == "train" else self._yard_request(now)
        self._crane_modes()
