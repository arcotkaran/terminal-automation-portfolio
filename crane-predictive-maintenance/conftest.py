"""Shared fixtures. Lives in the project root so tests can import the package."""

import pandas as pd
import pytest

from crane_maintenance import auth, database
from crane_maintenance.fleet import Entity, Fleet
from crane_maintenance.prediction_engine import CATALOGUE_COLUMNS


@pytest.fixture
def db(tmp_path, monkeypatch):
    """An empty database in a temporary folder."""
    monkeypatch.setenv("CRANE_DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setattr(auth, "_failures", {})
    database.init_db()
    return database


@pytest.fixture
def fleet():
    return Fleet([
        Entity("CRANE-01", "crane", "C01", "Yard"),
        Entity("CRANE-02", "crane", "C02", "Rail"),
        Entity("SPR-01", "spreader", "101"),
    ])


@pytest.fixture
def make_task():
    """Build one catalogue row; override only what a test is about."""
    def build(**overrides) -> pd.Series:
        task = dict.fromkeys(CATALOGUE_COLUMNS, "")
        task.update(entity_type="crane", kind="service", action_required="Demo task",
                    service_interval_days=None, service_limit=None, duration_hours=1.0, unit="h")
        return pd.Series({**task, **overrides})
    return build
