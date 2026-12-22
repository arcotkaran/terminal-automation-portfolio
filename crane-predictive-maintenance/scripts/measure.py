"""Print the numbers quoted in docs/METRICS.md. Uses synthetic data only.

    python scripts/measure.py
"""

import os
import statistics
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

os.environ["LOG_LEVEL"] = "WARNING"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd  # noqa: E402

import generate_demo_data  # noqa: E402
from crane_maintenance import database, planner, prediction_engine as engine  # noqa: E402
from crane_maintenance.fleet import load_fleet  # noqa: E402

AS_OF = datetime(2030, 1, 1)
SEED = 7


def timings(fleet, catalogue) -> None:
    def median_ms(action, runs: int = 5) -> float:
        times = []
        for _ in range(runs):
            start = time.perf_counter()
            action()
            times.append((time.perf_counter() - start) * 1000)
        return statistics.median(times)

    full = median_ms(lambda: engine.predict_all(fleet, catalogue, AS_OF))
    engine.get_predictions(fleet, catalogue, AS_OF)
    cached = median_ms(lambda: engine.get_predictions(fleet, catalogue, AS_OF))
    print(f"Full forecast run (median of 5):    {full:.0f} ms")
    print(f"Cached page load (median of 5):     {cached:.0f} ms")


def mean_of_interval_rates(history: pd.DataFrame) -> float:
    """The estimator used before: average the daily rate of each interval."""
    days = history["timestamp"].diff().dt.total_seconds() / 86400
    return float((history["usage"].diff() / days)[days > 0].mean())


def backtest(fleet, catalogue) -> None:
    """Forecast from the first half of each crane counter, then check against the second half.

    The target is the usage reached 60 days after the cut. The error is the
    difference between the forecast day and the day the target was reached.
    """
    estimators = {"total usage / total time": engine.average_daily_usage,
                  "mean of interval rates": mean_of_interval_rates}
    tags = sorted(set(catalogue["tag_name"]) - {""})
    print("Backtest, 60 days ahead, median error in days:")
    for label, share in (("all readings", 1.0), ("a random 30% of readings", 0.3)):
        errors = {name: [] for name in estimators}
        for crane in fleet.cranes:
            for tag in tags:
                history = engine.get_crane_usage(crane.system_id, tag)
                known = history["timestamp"] <= history["timestamp"].iloc[0] + timedelta(days=182)
                past, future = history[known], history[~known]
                start = past.iloc[-1]
                target = future[future["timestamp"] >= start["timestamp"] + timedelta(days=60)].iloc[0]
                actual = (target["timestamp"] - start["timestamp"]).total_seconds() / 86400
                sample = past.sample(frac=share, random_state=SEED).sort_values("timestamp", ignore_index=True)
                for name, estimate in estimators.items():
                    forecast = (target["usage"] - start["usage"]) / estimate(sample)
                    errors[name].append(abs(forecast - actual))
        for name, values in errors.items():
            print(f"  {label}, {name}: {statistics.median(values):.1f} (worst {max(values):.1f}, n={len(values)})")


def main() -> None:
    with tempfile.TemporaryDirectory() as folder:
        os.environ["CRANE_DB_PATH"] = str(Path(folder) / "measure.db")
        counts = generate_demo_data.generate(SEED, 365, AS_OF)
        fleet, catalogue = load_fleet(), engine.load_service_catalogue()
        print("Synthetic data:", ", ".join(f"{n} {what}" for what, n in counts.items()))
        print(f"Fleet and catalogue: {len(fleet.cranes)} cranes, {len(fleet.spreaders)} spreaders, {len(catalogue)} tasks")
        predictions = engine.get_predictions(fleet, catalogue, AS_OF)
        print(f"Forecasts: {len(predictions)}, overdue: {(predictions['days_remaining'] < 0).sum()}, "
              f"combined visits (14 days): {len(planner.group_services(predictions, 14))}")
        print(f"Spreader conflicts found: {len(database.find_spreader_conflicts())} (1 planted)")
        timings(fleet, catalogue)
        backtest(fleet, catalogue)


if __name__ == "__main__":
    main()
