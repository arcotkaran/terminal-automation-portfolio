"""Create synthetic event logs:  python generate_logs.py [--hours 24] [--seed 7]"""
import argparse
import os
from collections import Counter

from kpi_core import config
from synthetic import emit


def main():
    cli = argparse.ArgumentParser(description="Generate synthetic terminal event logs")
    cli.add_argument("--out", default=config.RAW_LOGS_DIR, help="output folder")
    cli.add_argument("--hours", type=float, default=24.0, help="length of the simulated period")
    cli.add_argument("--seed", type=int, default=7, help="same seed, same logs")
    cli.add_argument("--faults", type=int, default=2, help="how many of each deliberate fault (0 = none)")
    cli.add_argument("--chunks", type=int, default=8, help="how many log files to split into (at least 4)")
    args = cli.parse_args()
    if args.hours < 6 or args.chunks < 4:
        cli.error("use at least 6 hours and 4 chunks")
    if os.path.isdir(args.out) and os.listdir(args.out):
        cli.error(f"{args.out} is not empty; empty it first or choose another --out folder")

    manifest = emit.generate(args.out, args.seed, args.hours, args.faults, args.chunks)
    emit.save_manifest(manifest, os.path.join(args.out, "manifest.json"))
    size = sum(os.path.getsize(os.path.join(args.out, f)) for f in manifest["files"])
    print(f"{len(manifest['files'])} files, {size / 1e6:.1f} MB, {manifest['entries']:,} log entries in {args.out}")
    print(f"{manifest['moves_ordered']:,} moves ({manifest['moves_completed']:,} completed, "
          f"{manifest['moves_cancelled']} cancelled, {manifest['rehandles']} rehandles), "
          f"{manifest['trains']} trains")
    print("Deliberate faults, as expected integrity findings:")
    for category, count in sorted(Counter(c for c, _ in manifest["expected_issues"]).items()):
        print(f"  {category:24} {count}")


if __name__ == "__main__":
    main()
