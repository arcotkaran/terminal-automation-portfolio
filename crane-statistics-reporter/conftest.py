"""Makes `crane_stats` and `tools` importable and holds the shared fixtures."""

from types import SimpleNamespace

import pytest

from crane_stats.cli import main
from tools.generate_logs import generate


@pytest.fixture(scope="session")
def demo(tmp_path_factory):
    """One full run on synthetic logs: generator truth, exit code and report paths."""
    root = tmp_path_factory.mktemp("demo")
    truth = generate(root / "logs")
    db = root / "history.db"
    args = ["--logs", str(root / "logs"), "--output", str(root / "out"), "--db", str(db)]
    code = main(args)
    return SimpleNamespace(
        truth=truth, args=args, code=code, db=db, logs=root / "logs",
        excel=root / "out" / "crane_statistics.xlsx", pdf=root / "out" / "crane_statistics.pdf",
    )
