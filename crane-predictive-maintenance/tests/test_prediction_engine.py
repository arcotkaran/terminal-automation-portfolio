from datetime import datetime, timedelta

import pandas as pd
import pytest

from crane_maintenance import prediction_engine as engine
from crane_maintenance.config import SPREADER_ID_TAG

NOW = datetime(2030, 1, 31)
DAY0 = datetime(2030, 1, 1)
NO_HISTORY = pd.DataFrame(columns=["timestamp", "usage"])


def day(n: float) -> datetime:
    return DAY0 + timedelta(days=n)


def steady(per_day: float, days: int = 30, start: float = 0.0) -> pd.DataFrame:
    return pd.DataFrame({"timestamp": [day(n) for n in range(days + 1)],
                         "usage": [start + per_day * n for n in range(days + 1)]})


def serviced(on: datetime, value: float | None = 0.0) -> dict:
    return {"service_date": on, "serviced_at_value": value}


# --- forecast --------------------------------------------------------------

def test_usage_forecast_is_exact_for_steady_usage(make_task):
    task = make_task(tag_name="Hours", service_limit=500)
    result = engine.forecast(task, steady(10), serviced(DAY0), NOW)
    # 300 used at day 30, 200 left at 10 per day: 20 days after the last reading.
    assert result["current_value"] == 300
    assert result["avg_daily_usage"] == 10
    assert result["predicted_date"] == day(50)
    assert result["days_remaining"] == 20
    assert result["remaining_fraction"] == pytest.approx(0.4)
    assert result["due_reason"] == engine.REASON_USAGE


def test_time_forecast(make_task):
    result = engine.forecast(make_task(service_interval_days=90), NO_HISTORY, serviced(DAY0, None), NOW)
    assert result["predicted_date"] == day(90)
    assert result["days_remaining"] == 60
    assert result["due_reason"] == engine.REASON_TIME


@pytest.mark.parametrize("interval, reason, due", [
    (365, engine.REASON_USAGE, day(50)),
    (40, engine.REASON_TIME, day(40)),
])
def test_earlier_of_usage_and_time_wins(make_task, interval, reason, due):
    task = make_task(tag_name="Hours", service_limit=500, service_interval_days=interval)
    result = engine.forecast(task, steady(10), serviced(DAY0), NOW)
    assert (result["due_reason"], result["predicted_date"]) == (reason, due)


def test_overdue_usage_gives_a_past_date(make_task):
    task = make_task(tag_name="Hours", service_limit=200)
    result = engine.forecast(task, steady(10), serviced(DAY0), NOW)
    assert result["predicted_date"] == day(20)
    assert result["days_remaining"] == -10
    assert result["remaining_fraction"] == 0


def test_idle_machine_over_its_limit_is_still_due(make_task):
    """With zero usage per day there is no rate, but the service is late anyway."""
    task = make_task(tag_name="Hours", service_limit=100)
    result = engine.forecast(task, steady(0, start=150), serviced(DAY0), NOW)
    assert result["predicted_date"] == day(30)
    assert result["days_remaining"] == 0


def test_idle_machine_under_its_limit_has_no_forecast(make_task):
    task = make_task(tag_name="Hours", service_limit=100)
    assert engine.forecast(task, steady(0, start=50), serviced(DAY0), NOW)["predicted_date"] is None


def test_missing_service_record_is_flagged_not_hidden(make_task):
    result = engine.forecast(make_task(service_interval_days=365), NO_HISTORY, None, NOW)
    assert result["days_remaining"] < 0
    assert result["due_reason"] == engine.REASON_NO_RECORD
    assert result["last_service_date"] is None


def test_what_if_limit_replaces_the_catalogue_limit(make_task):
    task = make_task(tag_name="Hours", service_limit=500)
    result = engine.forecast(task, steady(10), serviced(DAY0), NOW, custom_limit=800)
    assert result["predicted_date"] == day(80)


def test_missing_counter_value_is_read_from_history(make_task):
    """A record without a counter value must not count as serviced at zero."""
    task = make_task(tag_name="Hours", service_limit=500)
    result = engine.forecast(task, steady(10), serviced(day(20), None), NOW)
    assert result["current_value"] == 100


@pytest.mark.parametrize("due, expected", [
    (datetime(2030, 2, 1, 1), 1),     # tomorrow, although less than 24 hours away
    (datetime(2030, 1, 31, 1), 0),    # earlier today
    (datetime(2030, 1, 30, 23), -1),  # yesterday
])
def test_days_remaining_counts_calendar_days(make_task, due, expected):
    now = datetime(2030, 1, 31, 17)
    result = engine.forecast(make_task(service_interval_days=30), NO_HISTORY, serviced(due - timedelta(days=30)), now)
    assert result["days_remaining"] == expected


def test_tiny_usage_rate_does_not_overflow(make_task):
    task = make_task(tag_name="Hours", service_limit=1e9)
    result = engine.forecast(task, steady(1e-9), serviced(DAY0), NOW)
    assert result["days_remaining"] > 36000


# --- usage rate and history -------------------------------------------------

def test_average_is_not_skewed_by_uneven_sampling():
    """Averaging the rate of each interval would give 55 here instead of 10.9."""
    history = pd.DataFrame({"timestamp": [day(0), day(10), day(10.1)], "usage": [0.0, 100.0, 110.0]})
    assert engine.average_daily_usage(history) == pytest.approx(110 / 10.1)


@pytest.mark.parametrize("history", [NO_HISTORY, steady(10, days=0)])
def test_average_needs_two_readings(history):
    assert engine.average_daily_usage(history) == 0.0


def test_crane_usage_survives_a_counter_reset(db):
    values = [100, 110, 120, 5, 15]
    db.insert_stats([(day(n), "C01", "Hours", v) for n, v in enumerate(values)])
    usage = engine.get_crane_usage("C01", "Hours")
    assert usage["usage"].tolist() == [100, 110, 120, 125, 135]
    assert engine.average_daily_usage(usage) == pytest.approx(35 / 4)


def test_spreader_usage_ignores_the_gap_between_crane_counters(db):
    """Crane C01 counts in the hundreds and C02 in the tens of thousands."""
    rows = []
    for n in range(4):
        rows += [(day(n), "C01", "Cycles", 100 + 10 * n), (day(n), "C02", "Cycles", 50_000 + 20 * n)]
        rows.append((day(n), "C01" if n < 2 else "C02", SPREADER_ID_TAG, 101))
    db.insert_stats(rows)
    usage = engine.get_spreader_usage("101", "Cycles")
    assert usage["usage"].tolist() == [0, 10, 10, 30]  # 10 on C01, then 20 on C02


def test_spreader_usage_excludes_the_work_of_its_replacement(db):
    rows = [(day(n), "C01", "Cycles", 10 * n) for n in range(6)]
    rows += [(day(n), "C01", SPREADER_ID_TAG, s) for n, s in enumerate([101, 101, 102, 102, 101, 101])]
    db.insert_stats(rows)
    assert engine.get_spreader_usage("101", "Cycles")["usage"].iloc[-1] == 20


def test_spreader_usage_keeps_counting_during_a_conflict(db):
    """Both cranes report 101 from day 2 on; C02 works harder, so its increase counts."""
    rows = []
    for n in range(7):
        rows += [(day(n), "C01", "Cycles", 10 * n), (day(n), "C01", SPREADER_ID_TAG, 101)]
        rows += [(day(n + 0.1), "C02", "Cycles", 5000 + 30 * n),
                 (day(n + 0.1), "C02", SPREADER_ID_TAG, 101 if n >= 2 else 102)]
    db.insert_stats(rows)
    usage = engine.get_spreader_usage("101", "Cycles")["usage"]
    # C01 alone until day 2.1 (21), then C02's increase over 4 days (120).
    assert usage.iloc[-1] == pytest.approx(141)
    assert (usage.diff().dropna() >= 0).all()


def test_stored_spreader_is_not_overdue_by_usage(db, make_task):
    """Off the cranes since day 30, with half its allowance left, it must not age in storage."""
    task = make_task(entity_type="spreader", tag_name="Cycles", service_limit=600)
    later = day(200)
    result = engine.forecast(task, steady(10), serviced(DAY0), later, stored=True)
    assert result["days_remaining"] == 30  # 300 left at 10 per day, from today
    assert engine.forecast(task, steady(10), serviced(DAY0), later)["days_remaining"] == -140  # still at work


def test_stored_spreader_over_its_limit_stays_overdue(make_task):
    task = make_task(entity_type="spreader", tag_name="Cycles", service_limit=200)
    assert engine.forecast(task, steady(10), serviced(DAY0), day(200), stored=True)["days_remaining"] < 0


def test_usage_forecast_starts_at_a_service_newer_than_the_last_reading(make_task):
    task = make_task(tag_name="Hours", service_limit=100)
    result = engine.forecast(task, steady(10), serviced(day(35), 300), day(36))
    assert result["predicted_date"] == day(45)


def test_whole_fleet_run_recognises_stored_spreaders(db, fleet, make_task):
    rows = [(day(n), "C01", "Cycles", 10 * n) for n in range(31)]
    rows += [(day(n), "C01", SPREADER_ID_TAG, 101 if n < 10 else 102) for n in range(31)]
    db.insert_stats(rows)
    catalogue = pd.DataFrame({"locks": make_task(entity_type="spreader", tag_name="Cycles", service_limit=150)}).T
    result, = engine.predict_all(fleet, catalogue, NOW)
    assert result["current_value"] == 90
    assert result["days_remaining"] == 6  # 60 left at 10 per day


def test_unknown_machines_have_empty_history(db):
    assert engine.get_crane_usage("C99", "Hours").empty
    assert engine.get_spreader_usage("999", "Hours").empty


# --- whole fleet and cache ---------------------------------------------------

@pytest.fixture
def catalogue(make_task):
    return pd.DataFrame({
        "oil": make_task(tag_name="Hours", service_limit=500),
        "check": make_task(service_interval_days=90, kind="inspection"),
        "locks": make_task(entity_type="spreader", service_interval_days=30),
    }).T


def test_tasks_only_apply_to_their_machine_type(db, fleet, catalogue):
    found = {(p["entity_id"], p["task_id"]) for p in engine.predict_all(fleet, catalogue, NOW)}
    # "oil" is missing: without readings there is no usage forecast.
    assert found == {("C01", "check"), ("C02", "check"), ("101", "locks")}


def test_cache_is_reused_until_an_input_changes(db, fleet, catalogue, monkeypatch):
    runs = []
    original = engine.predict_all
    monkeypatch.setattr(engine, "predict_all", lambda *args: runs.append(1) or original(*args))

    def days_left(now=NOW):
        df = engine.get_predictions(fleet, catalogue, now)
        return df.set_index(["entity_name", "task_id"])["days_remaining"]["CRANE-01", "check"]

    assert days_left() < 0
    days_left()
    assert len(runs) == 1  # second call came from the cache

    db.log_service("C01", "crane", "check", NOW, None, "tester", 1)
    assert days_left() == 90
    assert len(runs) == 2

    assert days_left(NOW + timedelta(days=1)) == 89  # a new day also counts as a change
    assert len(runs) == 3


def test_cached_and_fresh_results_are_the_same(db, fleet, catalogue):
    db.log_service("C01", "crane", "check", DAY0, None, "tester", 1)
    fresh = engine.get_predictions(fleet, catalogue, NOW)
    cached = engine.get_predictions(fleet, catalogue, NOW)
    columns = ["entity_name", "task_id", "days_remaining", "due_reason", "remaining_fraction"]
    pd.testing.assert_frame_equal(fresh[columns], cached[columns])


# --- catalogue ---------------------------------------------------------------

def test_shipped_catalogue_is_valid():
    catalogue = engine.load_service_catalogue()
    assert set(catalogue["entity_type"]) == {"crane", "spreader"}


@pytest.mark.parametrize("row, message", [
    ("a,crane,c,c,x,service,,,,,1", "no interval"),
    ("a,crane,c,c,x,service,30,,,,1\na,crane,c,c,x,service,30,,,,1", "duplicate"),
    ("a,truck,c,c,x,service,30,,,,1", "entity_type"),
    ("a,crane,c,c,x,service,-5,,,,1", "positive"),
])
def test_bad_catalogue_is_rejected(tmp_path, row, message):
    path = tmp_path / "catalogue.csv"
    path.write_text(",".join(engine.CATALOGUE_COLUMNS) + "\n" + row, encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        engine.load_service_catalogue(path)
