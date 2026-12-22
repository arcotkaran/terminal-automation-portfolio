"""Compare two ways of finding counter lines, on synthetic logs.

  pattern list  build one search string per crane and counter, test each line
                against all of them, then parse the matches with a regex
  marker        test each line for one short marker, parse the matches with a
                regex, then look the names up in a set (what crane_stats does)

Both must give the same latest values, otherwise the script stops.
"""

import argparse
import statistics
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from crane_stats.counters import load_counters  # noqa: E402
from crane_stats.logs import ScanResult, parse_line, read_lines, scan_files  # noqa: E402
from tools.generate_logs import generate  # noqa: E402


def scan_with_pattern_list(paths, cranes, counters):
    patterns = [f"crane={crane} counter={counter} " for crane in cranes for counter in counters]
    result = ScanResult()
    for path in paths:
        for line in read_lines(path):
            if any(pattern in line for pattern in patterns):
                parsed = parse_line(line)
                if parsed:
                    result.add(parsed[:2], parsed[2])
    return result


def timed(function, *args, repeats):
    seconds = []
    for _ in range(repeats):
        start = time.perf_counter()
        result = function(*args)
        seconds.append(time.perf_counter() - start)
    return result, statistics.median(seconds)


def main():
    parser = argparse.ArgumentParser(description="Benchmark the log scan on synthetic data.")
    parser.add_argument("--noise", type=int, default=3, help="unrelated lines per counter line")
    parser.add_argument("--repeats", type=int, default=3, help="runs of the slow method; the fast one runs 5 times as often")
    args = parser.parse_args()

    names = [c.name for c in load_counters()]
    cranes = [f"CRANE-{i:02d}" for i in range(1, 9)]
    with tempfile.TemporaryDirectory() as folder:
        logs = generate(folder, noise=args.noise)
        paths = logs.files[:-1]  # leave out the damaged zip
        slow, slow_s = timed(scan_with_pattern_list, paths, cranes, names, repeats=args.repeats)
        fast, fast_s = timed(scan_files, paths, cranes, names, repeats=args.repeats * 5)  # short, so noisier
    if slow.latest != fast.latest:
        sys.exit("The two methods disagree.")

    print(f"{logs.lines:,} lines in {len(paths)} files, {len(cranes) * len(names)} patterns, "
          f"median of {args.repeats} and {args.repeats * 5} runs")
    print(f"pattern list  {slow_s:6.2f} s  {logs.lines / slow_s:>10,.0f} lines/s")
    print(f"marker        {fast_s:6.2f} s  {logs.lines / fast_s:>10,.0f} lines/s")
    print(f"ratio         {slow_s / fast_s:6.1f} x")


if __name__ == "__main__":
    main()
