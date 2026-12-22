from datetime import datetime, timedelta

import pytest

from crane_maintenance.config import SPREADER_ID_TAG

START = datetime(2030, 1, 1, 8)
HOUR = timedelta(hours=1)


def sightings(db, *cranes, spreader=101):
    db.insert_stats([(START + n * 24 * HOUR, crane, SPREADER_ID_TAG, spreader) for n, crane in enumerate(cranes)])


def test_repeated_readings_are_ignored(db):
    row = (START, "C01", "Hours", 5)
    assert db.insert_stats([row]) == 1
    assert db.insert_stats([row, (START + HOUR, "C01", "Hours", 6)]) == 1
    assert len(db.get_counter_readings("Hours", ["C01"])) == 2


def test_failed_write_is_rolled_back(db):
    with pytest.raises(ZeroDivisionError):
        with db.connect() as conn:
            conn.execute("INSERT INTO crane_stats (timestamp, crane_id, tag_name, tag_value) VALUES ('t','c','n',1)")
            1 / 0
    assert not db.has_stats()


def test_latest_service_wins(db):
    db.log_service("C01", "crane", "oil", START, 10, "a", 1)
    db.log_service("C01", "crane", "oil", START + 48 * HOUR, 30, "a", 1)
    db.log_service("C01", "crane", "oil", START + 24 * HOUR, 20, "a", 1)
    assert db.get_last_services()["crane", "C01", "oil"]["serviced_at_value"] == 30


def test_deleting_a_service_brings_back_the_previous_one(db):
    db.log_service("C01", "crane", "oil", START, 10, "a", 1)
    db.log_service("C01", "crane", "oil", START + HOUR, 20, "a", 1)
    newest = db.get_service_logs()["id"].iloc[0]
    assert db.delete_service_logs([newest]) == 1
    assert db.get_last_services()["crane", "C01", "oil"]["serviced_at_value"] == 10


# --- maintenance windows ------------------------------------------------------

@pytest.mark.parametrize("start, end, accepted", [
    (0, 4, False),    # same window
    (1, 2, False),    # inside
    (-1, 1, False),   # overlaps the start
    (3, 6, False),    # overlaps the end
    (4, 6, True),     # starts exactly when the other ends
    (-2, 0, True),    # ends exactly when the other starts
])
def test_overlapping_windows_are_refused(db, start, end, accepted):
    assert db.add_maintenance_window("C01", "crane", START, START + 4 * HOUR)
    assert db.add_maintenance_window("C01", "crane", START + start * HOUR, START + end * HOUR) is accepted
    assert len(db.get_maintenance_windows()) == 1 + accepted


def test_other_machines_may_overlap(db):
    assert db.add_maintenance_window("C01", "crane", START, START + HOUR)
    assert db.add_maintenance_window("C02", "crane", START, START + HOUR)


def test_window_must_end_after_it_starts(db):
    with pytest.raises(ValueError):
        db.add_maintenance_window("C01", "crane", START, START)


# --- spreader movement ----------------------------------------------------------

def test_location_history_is_newest_first(db):
    sightings(db, "C01", "C01", "C02", "C02", "C01", "C01")
    db.insert_stats([(START + 47 * HOUR, "C01", SPREADER_ID_TAG, 102)])  # C01 carries another one meanwhile
    history = db.get_spreader_location_history("101")
    assert history["crane_id"].tolist() == ["C01", "C02", "C01"]
    assert history["duration_days"].tolist() == [1, 1, 1]


def test_conflicting_reports_give_one_overlapping_stay_per_crane(db):
    sightings(db, "C01", "C02", "C01", "C02", "C01", "C02")
    history = db.get_spreader_location_history("101")
    assert history["crane_id"].tolist() == ["C02", "C01"]
    assert history["duration_days"].tolist() == [4, 4]


def test_storage_between_two_stays_on_one_crane_is_not_counted(db):
    """101 leaves C01, 102 takes its place, then 101 comes back."""
    for n, spreader in enumerate([101, 101, 102, 102, 101, 101]):
        db.insert_stats([(START + n * 24 * HOUR, "C01", SPREADER_ID_TAG, spreader)])
    assert db.get_spreader_location_history("101")["duration_days"].tolist() == [1, 1]


def test_a_single_sighting_on_a_new_crane_is_the_current_location(db):
    sightings(db, "C01", "C01", "C02")
    assert db.get_spreader_location_history("101").loc[0, "crane_id"] == "C02"


def test_unseen_spreader_has_no_history(db):
    assert db.get_spreader_location_history("999").empty


def test_conflict_uses_only_the_latest_report_of_each_crane(db):
    db.insert_stats([
        (START, "C01", SPREADER_ID_TAG, 101), (START, "C02", SPREADER_ID_TAG, 101),
        (START + HOUR, "C02", SPREADER_ID_TAG, 102),
    ])
    assert db.find_spreader_conflicts() == {}
    db.insert_stats([(START + 2 * HOUR, "C03", SPREADER_ID_TAG, 101)])
    assert db.find_spreader_conflicts() == {"101": ["C01", "C03"]}
    assert db.get_current_carriers() == {"101": ["C01", "C03"], "102": ["C02"]}
