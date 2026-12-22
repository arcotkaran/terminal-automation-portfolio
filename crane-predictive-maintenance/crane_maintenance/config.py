"""Paths, settings and logging."""

import logging
import os
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
FLEET_MAP_FILE = PROJECT_DIR / "config" / "fleet_map.csv"
SERVICE_CATALOGUE_FILE = PROJECT_DIR / "config" / "service_catalogue.csv"
DATA_DIR = PROJECT_DIR / "data"

DATE_FORMAT = "%d/%m/%y"
DATETIME_FORMAT = "%d/%m/%y %H:%M"

# Telemetry tag that says which spreader a crane is carrying.
SPREADER_ID_TAG = "Spreader ID"

# A task with no service record is treated as last done this long ago, so it
# shows up as due instead of being silently skipped.
ASSUMED_LAST_SERVICE_DAYS = 5 * 365


def database_path() -> Path:
    """Database location. Read on every call so tests can redirect it."""
    return Path(os.environ.get("CRANE_DB_PATH") or DATA_DIR / "crane_maintenance.db")


def _build_logger() -> logging.Logger:
    log = logging.getLogger("crane_maintenance")
    if not log.handlers:  # Streamlit re-runs the script; add the handler once.
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(module)s: %(message)s"))
        log.addHandler(handler)
        log.setLevel(os.environ.get("LOG_LEVEL", "INFO").upper())
        log.propagate = False
    return log


logger = _build_logger()
