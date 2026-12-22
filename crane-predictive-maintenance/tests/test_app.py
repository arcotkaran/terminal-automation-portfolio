"""Runs the real app, page by page, on generated demo data."""

import secrets
import shutil
from datetime import datetime
from pathlib import Path

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

import generate_demo_data
from app import PAGES
from crane_maintenance import auth, database, plan_import, prediction_engine
from crane_maintenance.fleet import load_fleet

APP = str(Path(__file__).parent.parent / "app.py")
PASSWORD = secrets.token_urlsafe(12)


@pytest.fixture(scope="session")
def demo_file(tmp_path_factory):
    """Demo data is slow to generate, so build it once and copy it for each test."""
    path = tmp_path_factory.mktemp("demo") / "demo.db"
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("CRANE_DB_PATH", str(path))
        generate_demo_data.generate(seed=1, days=120, end=today)
        auth.create_user("admin", PASSWORD, "admin")
        fleet, catalogue = load_fleet(), prediction_engine.load_service_catalogue()
        prediction_engine.get_predictions(fleet, catalogue)
    return path


@pytest.fixture
def demo(demo_file, db):
    shutil.copy(demo_file, database.database_path())
    return db


def open_page(name: str) -> AppTest:
    app = AppTest.from_file(APP, default_timeout=60).run()
    app.radio(key="page").set_value(name).run()
    assert not app.exception
    return app


def open_admin(area: str = "Service records") -> AppTest:
    app = open_page("Admin")
    app.text_input[0].input("admin")
    app.text_input[1].input(PASSWORD)
    app.button[0].click().run()
    app.radio(key="admin_area").set_value(area).run()
    assert not app.exception
    return app


@pytest.mark.parametrize("name", PAGES)
def test_every_page_loads(demo, name):
    app = open_page(name)
    assert app.header


def test_empty_database_shows_instructions(db):
    app = AppTest.from_file(APP, default_timeout=60).run()
    assert not app.exception
    assert "generate_demo_data.py" in app.info[0].value


def test_every_machine_and_task_can_be_analysed(demo):
    app = open_page("Detailed Analysis")
    for machine in ("CRANE-01", "SPR-01"):
        app.selectbox(key="analysis_entity").set_value(machine).run()
        for category in app.selectbox(key="analysis_category").options:
            app.selectbox(key="analysis_category").set_value(category).run()
            assert not app.exception, f"{machine} / {category}"


def test_stored_spreader_says_that_its_usage_stands_still(demo):
    carriers = demo.get_current_carriers()
    stored = next(e for e in load_fleet().spreaders if e.system_id not in carriers)
    app = open_page("Detailed Analysis")
    app.selectbox(key="analysis_entity").set_value(stored.name).run()
    shown = []
    for category in app.selectbox(key="analysis_category").options:
        app.selectbox(key="analysis_category").set_value(category).run()
        shown += [info.value for info in app.info]
    assert any("usage stands still" in text for text in shown)


def test_example_plan_shows_every_kind_of_rejected_row(tmp_path):
    path = tmp_path / "plan.csv"
    generate_demo_data.write_example_plan(path, datetime(2030, 1, 1))
    no_windows = pd.DataFrame(columns=["entity_id", "entity_type", "from_datetime", "to_datetime"])
    result = plan_import.validate_plan(plan_import.read_plan(path), load_fleet(), no_windows)
    assert (len(result.valid), len(result.duplicates), len(result.errors)) == (2, 1, 6)


def test_spreader_timeline_opens(demo):
    app = open_page("Spreader Movement")
    app.button(key="view_SPR-01").click().run()
    assert not app.exception
    assert "SPR-01" in app.subheader[0].value


def test_wrong_password_keeps_the_admin_page_closed(demo):
    app = open_page("Admin")
    app.text_input[0].input("admin")
    app.text_input[1].input("not the password")
    app.button[0].click().run()
    assert app.error
    assert "admin_user" not in app.session_state


@pytest.mark.parametrize("area", ["Service records", "Maintenance windows", "Users"])
def test_every_admin_area_loads(demo, area):
    open_admin(area)


def test_logging_a_service_updates_the_forecast(demo):
    """End to end: form, database, cache invalidation, forecast."""
    app = open_admin()
    before = len(demo.get_service_logs())
    task = app.selectbox(key="log_task").value
    next(b for b in app.button if b.label == "Log service").click().run()
    assert not app.exception
    assert "Service logged" in app.success[0].value
    assert len(demo.get_service_logs()) == before + 1

    with demo.connect() as conn:
        last, days = conn.execute(
            "SELECT last_service_date, days_remaining FROM predictions WHERE entity_id = 'C01' AND task_id = ?",
            (task,)).fetchone()
    assert last.startswith(f"{datetime.now():%Y-%m-%d}")
    assert days > 0


def test_short_demo_password_changes_nothing(db, monkeypatch, capsys):
    monkeypatch.setenv("DEMO_ADMIN_PASSWORD", "x" * (auth.MIN_PASSWORD_LENGTH - 1))
    monkeypatch.setattr("sys.argv", ["generate_demo_data.py", "--force"])
    db.add_user("someone", "hash", "viewer")
    assert generate_demo_data.main() == 1
    assert "at least 10 characters" in capsys.readouterr().out
    assert db.get_user("someone")


def test_same_seed_gives_the_same_data(tmp_path, monkeypatch):
    def rows(name: str) -> list:
        monkeypatch.setenv("CRANE_DB_PATH", str(tmp_path / name))
        generate_demo_data.generate(seed=3, days=60, end=datetime(2030, 1, 1))
        with database.connect() as conn:
            return [conn.execute(f"SELECT * FROM {t}").fetchall()
                    for t in ("crane_stats", "service_log", "maintenance_windows")]

    assert rows("a.db") == rows("b.db")
