import pandas as pd
import pytest

from crane_maintenance import health
from crane_maintenance.fleet import Entity, Fleet, load_fleet
from crane_maintenance.planner import group_services


def tasks(*rows) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=["kind", "remaining_fraction", "days_remaining"])


def test_all_services_overdue_is_not_healthy():
    """A score of 0 means everything is late, not that data is missing."""
    result = health.summarise(tasks(("service", 0.0, -5), ("inspection", 0.9, 80)))
    assert result.status == health.ACTION_REQUIRED
    assert result.overall == pytest.approx(0.45)
    assert result.overdue == 1


def test_one_overdue_task_prevents_a_healthy_status():
    rows = [("service", 1.0, 100)] * 9 + [("service", 0.0, -1)]
    assert health.summarise(tasks(*rows)).status == health.WARNING


def test_missing_group_is_left_out_of_the_average():
    result = health.summarise(tasks(("service", 0.8, 50)))
    assert (result.inspection, result.overall, result.status) == (None, 0.8, health.HEALTHY)


def test_no_tasks_means_no_data():
    assert health.summarise(tasks()).status == health.NO_DATA


def due(*days, name="CRANE-01") -> pd.DataFrame:
    return pd.DataFrame({"entity_name": name, "days_remaining": days,
                         "predicted_date": [pd.Timestamp("2030-01-01") + pd.Timedelta(days=d) for d in days]})


def test_group_never_exceeds_the_window():
    """Tasks 10 days apart must not chain into one 40-day 'visit'."""
    groups = group_services(due(1, 11, 21, 31, 41), window_days=14)
    assert [g["days_remaining"].tolist() for _, g in groups] == [[1, 11], [21, 31]]


def test_overdue_and_single_tasks_are_not_grouped():
    assert group_services(due(-3, 2, 60), window_days=14) == []


def test_machines_are_grouped_separately():
    both = pd.concat([due(1, 2), due(1, 2, name="CRANE-02")])
    assert [name for name, _ in group_services(both, 14)] == ["CRANE-01", "CRANE-02"]


def test_shared_spreader_id_is_rejected():
    with pytest.raises(ValueError, match="share system_id 101"):
        Fleet([Entity("SPR-01", "spreader", "101"), Entity("SPR-02", "spreader", "101")])


def test_shipped_fleet_map_loads():
    fleet = load_fleet()
    assert fleet.cranes and fleet.spreaders
    assert fleet.name_of("spreader", 101) == "SPR-01"
    assert fleet.name_of("crane", "unknown") == "unknown"
