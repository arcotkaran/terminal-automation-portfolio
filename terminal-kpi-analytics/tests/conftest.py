"""Shared fixtures. All logs are generated from a seed into a temp folder."""
from types import SimpleNamespace

import pytest

from kpi_core import config, pipeline
from synthetic.emit import generate
from web import data

# Change these and the regression baseline must be regenerated.
SEED, HOURS, FAULTS = 11, 12, 2


@pytest.fixture(scope="session")
def day(tmp_path_factory):
    """Half a synthetic day, parsed once for the whole test session."""
    root = tmp_path_factory.mktemp("day")
    logs, db = root / "logs", root / "day.duckdb"
    manifest = generate(str(logs), seed=SEED, hours=HOURS, faults=FAULTS)
    stats = pipeline.run(str(logs), str(db))
    return SimpleNamespace(logs=logs, db=db, manifest=manifest, stats=stats)


@pytest.fixture
def use_db(monkeypatch):
    """Point the web layer at a dataset, with fresh caches before and after."""
    def use(path):
        monkeypatch.setattr(config, "DB_FILE", str(path))
        data.clear_caches()
    yield use
    monkeypatch.undo()
    data.clear_caches()
