"""Generate synthetic crane logs with known faults.

Everything here is invented: the line format, the crane names and the values.
The same seed always gives the same log content.

The generator records every reading it writes, so tests can compare the tool's
output with the truth without using the tool's own parser.

Built-in faults (with 6 cranes or more):
  CRANE-03         never reports one counter
  CRANE-05         stops reporting one counter after the first two hours
  CRANE-06         never reports eight counters
  the last crane   is silent
  plus malformed lines, readings written late, an unlisted counter, and one
  zip file that is cut short
"""

import argparse
import os
import random
import sys
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from crane_stats.counters import load_counters  # noqa: E402

START = datetime(2026, 1, 15, 0, 0, 0)
STEP = timedelta(minutes=10)
EVENTS = ["job accepted", "job finished", "spreader locked", "spreader unlocked", "operator logged on", "heartbeat"]
LIFT_CLASSES = ("lifts_light", "lifts_medium", "lifts_heavy")

# Roughly the most a counter grows in 10 minutes, by raw unit, then exceptions by name.
UNIT_RATE = {"s": 540, "count": 6, "m": 900, "kg": 90_000, "Wh": 60_000}
COUNTER_RATE = {
    "lifts_light": 2, "lifts_medium": 2, "lifts_heavy": 2, "boxes_20ft": 3, "boxes_40ft": 3,
    "spreader_resizes": 1, "emergency_stops": 0.01, "power_ons": 0.05,
}


@dataclass
class Generated:
    """What was written, in file order (oldest first)."""
    files: list = field(default_factory=list)       # paths, including the damaged zip
    readings: dict = field(default_factory=dict)    # file name -> [(crane, counter, timestamp, value)]
    malformed: dict = field(default_factory=dict)   # file name -> number of malformed lines
    lines: int = 0

    def expected_latest(self, recent_files):
        """The correct answer for the newest `recent_files` files."""
        latest = {}
        for path in self.files[-recent_files:]:
            for crane, counter, when, value in self.readings[path.name]:
                key = (crane, counter)
                if key not in latest or when >= latest[key][0]:
                    latest[key] = (when, value)
        return latest


def _stamp(when):
    return when.isoformat(timespec="milliseconds") + "Z"


def _stat(when, crane, counter, value):
    return f"{_stamp(when)} STAT crane={crane} counter={counter} value={value}"


def _grow(rng, totals, crane, counters):
    """Advance every counter of one crane by 10 minutes."""
    for counter in counters:
        rate = COUNTER_RATE.get(counter.name, UNIT_RATE[counter.raw_unit])
        totals[crane, counter.name] += int(rng.random() * rate + rng.random())
    totals[crane, "lifts_total"] = sum(totals[crane, name] for name in LIFT_CLASSES)


def _malformed(rng, when, crane, counter, value):
    good = _stat(when, crane, counter, value)
    return rng.choice([
        good.split(" value=")[0],                        # cut off before the value
        good.split("value=")[0] + "value=",              # empty value
        good.split("value=")[0] + "value=#ERR",          # not a number
        good[:5] + "13" + good[7:],                     # impossible month
        good.replace(f"crane={crane} ", ""),             # field missing
    ])


def generate(folder, seed=7, cranes=8, hours=24, noise=3):
    """Write `hours` hourly log files plus one damaged zip. Returns what was written.

    `noise` is the number of unrelated lines per counter line.
    """
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    counters = load_counters()
    names = [f"CRANE-{i:02d}" for i in range(1, cranes + 1)]
    totals = {
        (crane, c.name): int(rng.randint(1_000, 5_000) * COUNTER_RATE.get(c.name, UNIT_RATE[c.raw_unit]))
        for crane in names for c in counters
    }
    for crane in names:
        _grow(rng, totals, crane, counters)

    silent = {names[-1]} if cranes >= 6 else set()
    never = {("CRANE-03", counters[4].name)} | {("CRANE-06", c.name) for c in counters[10:18]}
    stops_early = ("CRANE-05", counters[20].name)
    if cranes < 6:
        never, stops_early = set(), None

    out = Generated()
    last_content = ""
    for hour in range(hours):
        stem = f"fleet-{START + timedelta(hours=hour):%Y%m%d-%H}00"
        readings, lines, bad = [], [], 0
        for step in range(6):
            when = START + timedelta(hours=hour) + step * STEP
            for crane in names:
                before = {counter.name: totals[crane, counter.name] for counter in counters}
                _grow(rng, totals, crane, counters)
                for counter in counters:
                    key = (crane, counter.name)
                    for _ in range(noise):
                        lines.append(f"{_stamp(when)} EVENT crane={rng.choice(names)} text=\"{rng.choice(EVENTS)}\"")
                    if crane in silent or key in never or (key == stops_early and hour >= 2):
                        continue
                    when += timedelta(milliseconds=rng.randint(1, 40))
                    if rng.random() < 0.005:
                        lines.append(_malformed(rng, when, crane, counter.name, totals[key]))
                        bad += 1
                        continue
                    lines.append(_stat(when, crane, counter.name, totals[key]))
                    readings.append((crane, counter.name, when, totals[key]))
                    if rng.random() < 0.01:  # an older reading that reaches the log late
                        late = when - timedelta(minutes=5)
                        lines.append(_stat(late, crane, counter.name, before[counter.name]))
                        readings.append((crane, counter.name, late, before[counter.name]))
            lines.append(_stat(when, names[0], "test_counter", step))  # not in counters.csv
        content = "\n".join(lines) + "\n"
        out.lines += len(lines)

        if hour < hours - 4:  # older logs are archived, two .log files per zip
            path = folder / f"{stem}.zip"
            middle = len(lines) // 2
            with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.writestr(f"{stem}-a.log", "\n".join(lines[:middle]) + "\n")
                archive.writestr(f"{stem}-b.log", "\n".join(lines[middle:]) + "\n")
                archive.writestr("readme.txt", "Synthetic data.\n")
        else:
            path = folder / f"{stem}.log"
            path.write_text(content, encoding="utf-8", newline="\n")
        out.files.append(path)
        out.readings[path.name] = readings
        out.malformed[path.name] = bad
        last_content = content

    damaged = folder / "fleet-damaged.zip"
    with zipfile.ZipFile(damaged, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("fleet-damaged.log", last_content)
    damaged.write_bytes(damaged.read_bytes()[: damaged.stat().st_size // 2])
    out.files.append(damaged)
    out.readings[damaged.name] = []
    out.malformed[damaged.name] = 0

    # The tool picks files by modification time, so give each file its own.
    for index, path in enumerate(out.files):
        modified = 1_768_435_200 + index * 3600
        os.utime(path, (modified, modified))
    return out


def main():
    parser = argparse.ArgumentParser(description="Generate synthetic crane logs.")
    parser.add_argument("--output", type=Path, default=Path("demo/logs"))
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--cranes", type=int, default=8)
    parser.add_argument("--hours", type=int, default=24)
    parser.add_argument("--noise", type=int, default=3, help="unrelated lines per counter line")
    args = parser.parse_args()
    out = generate(args.output, args.seed, args.cranes, args.hours, args.noise)
    print(f"Wrote {len(out.files)} files with {out.lines:,} lines to {args.output} (seed {args.seed})")


if __name__ == "__main__":
    main()
