"""Every site-specific setting in one place.

All values here are DEMO VALUES for an invented terminal. The fleet, area
codes, message namespace and track geometry were made up for this project and
describe no real site. To use the tool elsewhere, replace this file and the
message mapping in `messages.py`.
"""
import os

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# --- Folders and files -------------------------------------------------------
DATA_DIR = os.path.join(PROJECT_ROOT, "data")
RAW_LOGS_DIR = os.path.join(PROJECT_ROOT, "raw_logs")   # searched recursively
RUN_LOGS_DIR = os.path.join(PROJECT_ROOT, "run_logs")
FEEDBACK_DIR = os.path.join(PROJECT_ROOT, "feedback")
DB_FILE = os.path.join(DATA_DIR, "terminal_kpi.duckdb")

LOG_FILE_PATTERNS = ("**/*.log", "**/*.log.*", "**/*.gz", "**/*.zip")

SITE_NAME = "Demo Terminal"

# --- Message format ------------------------------------------------------------
NAMESPACE = "urn:example:terminal:events:v1"

# Timestamps without an offset are wall-clock time in this zone. Dashboards show
# all times in it. The zone is an arbitrary choice that has daylight saving.
SITE_TIMEZONE = "Europe/Berlin"

# --- Crane fleet -----------------------------------------------------------------
# One fleet, two naming systems: the planning side uses CRANE-nn, the equipment
# control side uses EQ-nn. Everything is stored under the CRANE-nn name.
CRANE_ALIASES = {
    "EQ-11": "CRANE-01", "EQ-12": "CRANE-02", "EQ-13": "CRANE-03",
    "EQ-21": "CRANE-04", "EQ-22": "CRANE-05", "EQ-23": "CRANE-06",
    "EQ-31": "CRANE-07", "EQ-32": "CRANE-08",
}
CRANE_CLASSES = {
    "CRANE-01": "Rail", "CRANE-02": "Rail", "CRANE-03": "Rail",
    "CRANE-04": "Yard", "CRANE-05": "Yard", "CRANE-06": "Yard",
    "CRANE-07": "Yard", "CRANE-08": "Yard",
}


def canonical_crane(crane_id):
    """Planning-side name of a crane, whichever system reported it."""
    return CRANE_ALIASES.get(crane_id, crane_id)


def crane_class(crane_id):
    return CRANE_CLASSES.get(crane_id)


# --- Areas -------------------------------------------------------------------------
STACK_AREAS = ("YA", "YB")          # yard stacks: rail cranes must not work here
TRANSFER_AREAS = ("XA",)            # truck and warehouse hand-over rows
INTERCHANGE_AREAS = ("RA", "RB")    # rows beside the tracks, shared by both classes

# --- Rail geometry -------------------------------------------------------------------
# Railcar slots are given in mm along the track, interchange rows in bay numbers.
# These two numbers put both on one axis:
#     track_mm = RAIL_BAY_ORIGIN_MM + bay * RAIL_BAY_PITCH_MM
# DEMO VALUES. On a real site they must come from a survey: every rail distance
# and the planning score scale with them.
RAIL_BAY_PITCH_MM = 6500.0
RAIL_BAY_ORIGIN_MM = 10000.0
# First and last bay of each interchange area. A railcar beyond the end of the
# rows cannot be served directly opposite, so some travel is unavoidable.
INTERCHANGE_BAY_RANGE = {"RA": (3, 48), "RB": (3, 48)}
# A container planned within this many bays of the nearest possible bay counts
# as well placed.
PLACEMENT_TOLERANCE_BAYS = 1.0
