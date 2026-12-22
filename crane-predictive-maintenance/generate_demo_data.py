"""Create the demo database and an example plan file. Everything is synthetic.

    python generate_demo_data.py [--seed 7] [--days 365] [--as-of YYYY-MM-DD] [--force]

The same seed, days and as-of date always give the same data (only the admin
password differs, unless DEMO_ADMIN_PASSWORD is set).
"""

import argparse
import csv
import os
import random
import sys
from datetime import datetime, timedelta

import pandas as pd

from crane_maintenance import auth, database
from crane_maintenance.config import SPREADER_ID_TAG, database_path
from crane_maintenance.fleet import Fleet, load_fleet
from crane_maintenance.prediction_engine import (
    average_daily_usage, get_usage_history, is_usage_based, load_service_catalogue, usage_at,
)

# Made-up average usage per day and starting range for each counter.
COUNTERS = {
    "Crane Hours": (14.0, (2000, 9000)),
    "Hoist Hours": (5.0, (800, 3000)),
    "Trolley Hours": (3.5, (500, 2200)),
    "Gantry Hours": (3.0, (500, 2000)),
    "Twistlock Cycles": (220.0, (20000, 90000)),
}
TECHNICIANS = ("Tech A", "Tech B", "Tech C")


def generate_readings(fleet: Fleet, end: datetime, days: int, rng: random.Random) -> list[tuple]:
    """Roughly daily counter readings, with gaps, spreader swaps and two planted faults."""
    cranes = [c.system_id for c in fleet.cranes]
    spreaders = [s.system_id for s in fleet.spreaders]
    rng.shuffle(spreaders)
    carried = dict(zip(cranes, spreaders))
    spare = spreaders[len(cranes):]
    workload = {c: rng.uniform(0.6, 1.4) for c in cranes}
    counters = {(c, tag): rng.uniform(*start) for c in cranes for tag, (_, start) in COUNTERS.items()}
    reset_crane, reset_day = rng.choice(cranes), int(days * 0.6)
    clash_a, clash_b = rng.sample(cranes, 2)

    rows = []
    for day in range(days + 1):
        if day and day % 30 == 0:  # monthly: one crane swaps with a spare, two swap with each other
            crane, slot = rng.choice(cranes), rng.randrange(len(spare))
            carried[crane], spare[slot] = spare[slot], carried[crane]
            a, b = rng.sample(cranes, 2)
            carried[a], carried[b] = carried[b], carried[a]
        for crane in cranes:
            load = workload[crane] * max(0.0, rng.gauss(1, 0.25))
            for tag, (per_day, _) in COUNTERS.items():
                counters[crane, tag] += per_day * load * rng.uniform(0.9, 1.1)
            if crane == reset_crane and day == reset_day:  # fault 1: a controller swap clears a counter
                counters[crane, "Gantry Hours"] = 0.0
            if rng.random() < 0.1 and day not in (0, days):  # missed reading
                continue
            when = end - timedelta(days=days - day, minutes=rng.randint(0, 600))
            spreader = carried[crane]
            if day == days and crane == clash_b:  # fault 2: two cranes report the same spreader
                spreader = carried[clash_a]
            rows += [(when, crane, tag, round(counters[crane, tag], 1)) for tag in COUNTERS]
            rows.append((when, crane, SPREADER_ID_TAG, float(spreader)))
    return rows


def generate_service_logs(fleet: Fleet, catalogue: pd.DataFrame, end: datetime, rng: random.Random) -> list[tuple]:
    """Past services that leave a mix of fresh, nearly due, overdue and never-recorded tasks."""
    rows = []
    for entity in fleet:
        for task_id, task in catalogue[catalogue["entity_type"] == entity.entity_type].iterrows():
            if rng.random() < 0.02:
                continue  # never recorded
            state = rng.choices(("fresh", "nearly due", "overdue"), (72, 22, 6))[0]
            low, high = {"fresh": (0.02, 0.6), "nearly due": (0.6, 0.98), "overdue": (1.02, 1.2)}[state]

            history, rate = None, 0.0
            cycle = task["service_interval_days"]  # days between services
            if is_usage_based(task):
                history = get_usage_history(entity.entity_type, entity.system_id, task["tag_name"])
                rate = average_daily_usage(history)
                if rate > 0:
                    by_usage = task["service_limit"] / rate
                    cycle = by_usage if pd.isna(cycle) else min(cycle, by_usage)
            if pd.isna(cycle):
                continue

            done = end - timedelta(days=cycle * rng.uniform(low, high))
            for _ in range(rng.randint(2, 4)):
                value = None
                if rate > 0:
                    value = usage_at(history, done)
                    if value is None:  # before the first reading: extrapolate back
                        first = history.iloc[0]
                        gap = (first["timestamp"] - done).total_seconds() / 86400
                        value = max(0.0, first["usage"] - rate * gap)
                    value = round(value, 1)
                hours = round(task["duration_hours"] * rng.uniform(0.8, 1.3), 1)
                rows.append((entity.system_id, entity.entity_type, task_id, done, value,
                             rng.choice(TECHNICIANS), hours))
                done -= timedelta(days=cycle * rng.uniform(0.85, 1.05))
    return rows


def generate_windows(fleet: Fleet, end: datetime, rng: random.Random, count: int = 16) -> int:
    added = 0
    for _ in range(count):
        entity = rng.choice(list(fleet))
        start = end + timedelta(days=rng.randint(-45, 45), hours=rng.choice((6, 7, 13)))
        kind = rng.choice(("Planned", "Repair", "Inspection"))
        added += database.add_maintenance_window(
            entity.system_id, entity.entity_type, start, start + timedelta(hours=rng.choice((3, 4, 8))),
            kind, f"{kind} visit", "Synthetic demo entry")
    return added


def write_example_plan(path, end: datetime) -> None:
    """A plan with good rows and one example of each kind of rejected row."""
    def at(day: int, hour: int) -> str:
        return f"{end + timedelta(days=day):%d/%m/%Y} {hour:02d}:00"

    rows = [
        ("CRANE-01", "Crane", at(60, 8), at(60, 12), "Planned", "Hoist visit", "Valid"),
        ("SPR-02", "Spreader", at(61, 8), at(61, 10), "Planned", "Twistlock visit", "Valid"),
        ("CRANE-01", "Crane", at(60, 8), at(60, 12), "Planned", "Hoist visit", "Duplicate of line 2"),
        ("CRANE-01", "Crane", at(60, 9), at(60, 13), "Repair", "Brake visit", "Overlaps line 2"),
        ("CRANE-99", "Crane", at(62, 8), at(62, 12), "Planned", "", "Unknown machine"),
        ("SPR-03", "Crane", at(62, 8), at(62, 12), "Planned", "", "Wrong type"),
        ("CRANE-04", "Crane", at(63, 12), at(63, 9), "Planned", "", "Ends before it starts"),
        ("CRANE-05", "Crane", "next Tuesday", at(63, 8), "Planned", "", "Unreadable date"),
        ("CRANE-06", "Crane", at(64, 8), "", "Planned", "", "Missing end"),
    ]
    with open(path, "w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(("Equipment", "Equipment Type", "Start", "End", "Service Type", "Task", "Notes"))
        writer.writerows(rows)


def generate(seed: int, days: int, end: datetime) -> dict[str, int]:
    """Fill an empty database. Returns row counts."""
    rng = random.Random(seed)
    fleet, catalogue = load_fleet(), load_service_catalogue()
    database.init_db()
    readings = database.insert_stats(generate_readings(fleet, end, days, rng))
    logs = generate_service_logs(fleet, catalogue, end, rng)
    database.insert_service_logs(logs)
    return {"readings": readings, "service records": len(logs),
            "maintenance windows": generate_windows(fleet, end, rng)}


def main() -> int:
    parser = argparse.ArgumentParser(description="Create the synthetic demo database.")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--days", type=int, default=365, help="days of history (at least 30)")
    parser.add_argument("--as-of", type=lambda s: datetime.strptime(s, "%Y-%m-%d"),
                        help="date of the last reading (default: today)")
    parser.add_argument("--force", action="store_true", help="replace an existing demo database")
    args = parser.parse_args()
    if args.days < 30:
        parser.error("--days must be at least 30")

    if chosen := os.environ.get("DEMO_ADMIN_PASSWORD"):
        try:
            auth.check_password_rules(chosen)
        except ValueError as error:
            print(f"DEMO_ADMIN_PASSWORD cannot be used: {error}. Nothing was changed.")
            return 1

    path = database_path()
    if path.exists():
        if not args.force:
            print(f"{path} already exists. Use --force to replace it.")
            return 1
        path.unlink()

    end = (args.as_of or datetime.now()).replace(hour=0, minute=0, second=0, microsecond=0)
    counts = generate(args.seed, args.days, end)
    username, password = auth.create_demo_admin()
    plan = path.parent / "example_plan.csv"
    write_example_plan(plan, end)

    print("Synthetic demo data created: " + ", ".join(f"{n} {what}" for what, n in counts.items()))
    print(f"Example plan for the import page: {plan}")
    print(f"Admin username: {username}")
    print(f"Admin password (shown once): {password}" if password else "Admin password: from DEMO_ADMIN_PASSWORD")
    print("Start the dashboard with: streamlit run app.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
