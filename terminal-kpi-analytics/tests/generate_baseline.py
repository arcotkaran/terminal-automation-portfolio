"""Rewrite the regression baseline after an intended change of results.

    python -m tests.generate_baseline
"""
import json
import os
import tempfile

from kpi_core import pipeline
from synthetic.emit import generate
from tests.conftest import FAULTS, HOURS, SEED
from tests.snapshot import snapshot

BASELINE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "baseline", "snapshot.json")


def main():
    with tempfile.TemporaryDirectory() as root:
        logs, db = os.path.join(root, "logs"), os.path.join(root, "day.duckdb")
        generate(logs, seed=SEED, hours=HOURS, faults=FAULTS)
        pipeline.run(logs, db)
        result = snapshot(db)
    os.makedirs(os.path.dirname(BASELINE), exist_ok=True)
    with open(BASELINE, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(result, fh, indent=1, sort_keys=True)
        fh.write("\n")
    print(f"Wrote {BASELINE}")


if __name__ == "__main__":
    main()
