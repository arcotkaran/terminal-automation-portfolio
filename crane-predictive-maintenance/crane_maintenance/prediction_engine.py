"""Service forecasting: linear extrapolation of usage, plus calendar intervals.

This is arithmetic, not machine learning. For each machine and task:

  usage date = last reading + (limit - usage since service) / average daily usage
               (counted from today for a spreader that is in storage)
  time date  = last service + calendar interval
  due date   = whichever comes first
"""

import hashlib
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from . import config, database
from .config import ASSUMED_LAST_SERVICE_DAYS, FLEET_MAP_FILE, SERVICE_CATALOGUE_FILE, logger
from .fleet import CRANE, SPREADER, Fleet

CATALOGUE_COLUMNS = (
    "task_id", "entity_type", "category", "component", "action_required", "kind",
    "service_interval_days", "tag_name", "service_limit", "unit", "duration_hours",
)
NUMERIC_COLUMNS = ("service_interval_days", "service_limit", "duration_hours")

REASON_USAGE = "Usage"
REASON_TIME = "Time"
REASON_NO_RECORD = "No record"


# --- Catalogue -------------------------------------------------------------

def load_service_catalogue(path: Path = SERVICE_CATALOGUE_FILE) -> pd.DataFrame:
    """Load and check the task list. Raises ValueError on a bad catalogue."""
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    missing = [c for c in CATALOGUE_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"Service catalogue is missing columns: {', '.join(missing)}")

    for column in NUMERIC_COLUMNS:
        df[column] = pd.to_numeric(df[column].replace("", None))  # raises on text
        if (df[column] <= 0).any():
            raise ValueError(f"Service catalogue: {column} must be positive")

    has_usage_rule = (df["tag_name"] != "") & df["service_limit"].notna()
    problems = {
        "duplicate task_id": df["task_id"].duplicated(),
        "unknown entity_type": ~df["entity_type"].isin([CRANE, SPREADER]),
        "unknown kind": ~df["kind"].isin(["service", "inspection"]),
        "no interval and no usage limit": ~has_usage_rule & df["service_interval_days"].isna(),
    }
    for problem, rows in problems.items():
        if rows.any():
            raise ValueError(f"Service catalogue: {problem}: {', '.join(df.loc[rows, 'task_id'])}")
    return df.set_index("task_id")


def is_usage_based(task: pd.Series) -> bool:
    return bool(task["tag_name"]) and pd.notna(task["service_limit"])


# --- Usage history ---------------------------------------------------------

def _increments(values: pd.Series) -> pd.Series:
    """Usage added at each reading. A falling counter means it restarted from zero."""
    diff = values.diff()
    return diff.where(diff >= 0, values).where(diff.notna(), 0.0)


def get_crane_usage(crane_id: str, tag_name: str) -> pd.DataFrame:
    """Running usage total for a crane, corrected for counter resets.

    Without a reset this equals the raw counter.
    """
    df = database.get_counter_readings(tag_name, [crane_id])
    if not df.empty:
        df["usage"] = df["tag_value"].iloc[0] + _increments(df["tag_value"]).cumsum()
    return df.reindex(columns=["timestamp", "usage"])


def get_spreader_usage(spreader_id: str, tag_name: str) -> pd.DataFrame:
    """Running usage total for a spreader as it moves between cranes.

    Counters belong to cranes, and every crane's counter stands at a different
    value. So only the increase during each stay is added up; the jump from one
    crane's counter to the next is never counted. When two cranes report the
    spreader at the same time, the larger increase counts: that may bring a
    service forward, but never hides one.
    """
    stays = []
    periods = database.get_spreader_periods(spreader_id)
    readings = database.get_counter_readings(tag_name, periods["crane_id"].unique().tolist())
    for period in periods.itertuples():
        part = readings[
            (readings["crane_id"] == period.crane_id)
            & readings["timestamp"].between(period.first_seen, period.last_seen)
        ]
        if not part.empty:
            stays.append((part["timestamp"].astype("int64"), _increments(part["tag_value"]).cumsum()))
    if not stays:
        return pd.DataFrame(columns=["timestamp", "usage"])

    times = np.unique(np.concatenate([when for when, _ in stays]))
    # np.interp is flat outside a stay, so a stay adds nothing before or after itself.
    steps = np.max([np.diff(np.interp(times, when, used), prepend=0.0) for when, used in stays], axis=0)
    return pd.DataFrame({"timestamp": pd.to_datetime(times), "usage": steps.cumsum()})


def get_usage_history(entity_type: str, entity_id: str, tag_name: str) -> pd.DataFrame:
    getter = get_crane_usage if entity_type == CRANE else get_spreader_usage
    return getter(entity_id, tag_name)


def average_daily_usage(history: pd.DataFrame) -> float:
    """Total usage divided by total elapsed days."""
    if len(history) < 2:
        return 0.0
    days = (history["timestamp"].iloc[-1] - history["timestamp"].iloc[0]).total_seconds() / 86400
    if days <= 0:
        return 0.0
    return float(history["usage"].iloc[-1] - history["usage"].iloc[0]) / days


def usage_at(history: pd.DataFrame, moment: datetime) -> float | None:
    """Usage total at the last reading up to a moment, or None if there is none."""
    past = history[history["timestamp"] <= moment]
    return None if past.empty else float(past["usage"].iloc[-1])


def is_stored(entity_type: str, entity_id: str, carriers: dict[str, list[str]]) -> bool:
    """True for a spreader that no crane currently reports."""
    return entity_type == SPREADER and entity_id not in carriers


# --- Forecast --------------------------------------------------------------

def forecast(task: pd.Series, history: pd.DataFrame, last_service: dict | None,
             now: datetime, custom_limit: float | None = None, stored: bool = False) -> dict:
    """Forecast one task on one machine. Pure function: no database, no clock.

    stored means the machine is known to be idle, so no usage has been added
    since its last reading. Its usage date assumes it goes back to work today.
    """
    interval = None if pd.isna(task["service_interval_days"]) else float(task["service_interval_days"])
    limit = float(task["service_limit"]) if is_usage_based(task) else None
    if limit is not None and custom_limit is not None:
        limit = float(custom_limit)

    used, rate = 0.0, 0.0
    usage_date = time_date = None
    fractions = []  # share of each allowance still left

    if limit is not None and not history.empty:
        serviced_at = 0.0
        if last_service:
            serviced_at = last_service["serviced_at_value"]
            if serviced_at is None:
                serviced_at = usage_at(history, last_service["service_date"]) or 0.0
        used = max(0.0, float(history["usage"].iloc[-1]) - serviced_at)
        rate = average_daily_usage(history)
        last_reading = history["timestamp"].iloc[-1].to_pydatetime()
        if used >= limit and rate == 0:
            usage_date = last_reading  # over the limit, even though it is idle now
        elif rate > 0:
            start = last_reading
            if used < limit:
                # Usage counts from the service if that is newer than the last reading.
                start = max(start, now if stored else start, last_service["service_date"] if last_service else start)
            # Cap at 100 years: a barely used machine must not overflow the date.
            days = min(max((limit - used) / rate, -36500), 36500)
            usage_date = start + timedelta(days=days)
        fractions.append(1 - used / limit if limit > 0 else 0.0)

    if interval is not None:
        baseline = last_service["service_date"] if last_service else now - timedelta(days=ASSUMED_LAST_SERVICE_DAYS)
        time_date = baseline + timedelta(days=interval)
        fractions.append((time_date - now) / timedelta(days=interval))

    if usage_date and (time_date is None or usage_date < time_date):
        due, reason = usage_date, REASON_USAGE
    elif time_date:
        due, reason = time_date, REASON_TIME if last_service else REASON_NO_RECORD
    else:
        due, reason = None, None

    return {
        "current_value": used,
        "service_limit": limit,
        "service_interval_days": interval,
        "last_service_date": last_service["service_date"] if last_service else None,
        "avg_daily_usage": rate,
        "remaining_fraction": min(1.0, max(0.0, min(fractions))) if fractions else None,
        "days_remaining": (due.date() - now.date()).days if due else None,  # 0 = due today
        "predicted_date": due,
        "due_reason": reason,
    }


def predict_all(fleet: Fleet, catalogue: pd.DataFrame, now: datetime | None = None) -> list[dict]:
    """Forecast every task on every machine. Tasks with no possible date are left out."""
    now = now or datetime.now()
    last_services = database.get_last_services()
    carriers = database.get_current_carriers()
    no_history = pd.DataFrame(columns=["timestamp", "usage"])
    results = []
    for entity in fleet:
        stored = is_stored(entity.entity_type, entity.system_id, carriers)
        histories: dict[str, pd.DataFrame] = {}  # many tasks share one counter
        for task_id, task in catalogue[catalogue["entity_type"] == entity.entity_type].iterrows():
            history = no_history
            if is_usage_based(task):
                tag = task["tag_name"]
                if tag not in histories:
                    histories[tag] = get_usage_history(entity.entity_type, entity.system_id, tag)
                history = histories[tag]
            key = (entity.entity_type, entity.system_id, task_id)
            result = forecast(task, history, last_services.get(key), now, stored=stored)
            if result["predicted_date"] is not None:
                results.append({"entity_id": entity.system_id, "entity_type": entity.entity_type,
                                "task_id": task_id, **result})
    return results


# --- Cache -----------------------------------------------------------------

def _fingerprint(now: datetime) -> str:
    """Identifies the inputs of a forecast run: the day, the data, both config files and the
    code that turns readings into forecasts."""
    sources = (SERVICE_CATALOGUE_FILE, FLEET_MAP_FILE, *map(Path, (__file__, database.__file__, config.__file__)))
    files = hashlib.sha256(b"".join(source.read_bytes() for source in sources)).hexdigest()
    return f"{now:%Y-%m-%d}|{database.get_input_state()}|{files}"


def get_predictions(fleet: Fleet, catalogue: pd.DataFrame, now: datetime | None = None) -> pd.DataFrame:
    """Predictions from the cache, recomputed when any input has changed."""
    now = now or datetime.now()
    fingerprint = _fingerprint(now)
    df = database.get_cached_predictions(fingerprint)
    if df is None:
        logger.info("Inputs changed, recomputing predictions")
        results = predict_all(fleet, catalogue, now)
        database.store_predictions(results, fingerprint)
        df = pd.DataFrame(results, columns=database.PREDICTION_COLUMNS)
        for column in ("last_service_date", "predicted_date"):
            df[column] = pd.to_datetime(df[column])
    df["entity_name"] = [fleet.name_of(t, i) for t, i in zip(df["entity_type"], df["entity_id"])]
    return df.join(catalogue[["action_required", "kind", "unit", "duration_hours"]], on="task_id")
