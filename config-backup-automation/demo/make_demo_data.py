"""Create synthetic "servers" as local folders, plus a config that points at them.

Everything is invented. The same seed always gives the same files.
"""
import json
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def write_settings(path, rng):
    path.parent.mkdir(parents=True, exist_ok=True)
    values = {f"option_{n:02}": rng.randint(1, 500) for n in range(8)}
    path.write_text(json.dumps(values, indent=2) + "\n", encoding="utf-8")


def make_demo_data(root, seed=7):
    """Build the folders under root and return the path of the config file."""
    root, rng = Path(root), random.Random(seed)
    servers = root / "servers"
    control = servers / "crane-control-01" / "live-settings"
    power = servers / "power-monitor-01" / "exports"
    write_settings(control / "limits.json", rng)
    for n in range(1, 12):
        write_settings(control / "cranes" / f"CRANE-{n:02}.json", rng)
    for name in ("meters.json", "alerts.xml", "not-requested.txt"):
        write_settings(power / name, rng)
    for n in range(1, 7):
        write_settings(servers / "job-planner-01" / "rules" / f"rule-{n}.json", rng)
    for n in range(1, 5):
        write_settings(servers / "fleet-monitor-01" / "views" / f"view-{n}.json", rng)
    for n in range(1, 6):
        write_settings(servers / "event-collector-01.example" / "srv"
                       / "event-collector" / "profiles" / f"stream-{n}.json", rng)
    (root / "demo_key").write_text("placeholder, not a real key\n", encoding="utf-8")

    config = {
        "backup_root": "backups",
        "scp_command": [sys.executable, "-B", str(HERE / "fake_scp.py")],
        "jobs": [
            {"name": "crane-control-settings", "type": "folder",
             "source": "servers/crane-control-01/live-settings",
             "must_contain": ["limits.json"]},
            {"name": "power-monitor-files", "type": "files",
             "source": "servers/power-monitor-01/exports",
             "files": ["meters.json", "alerts.xml"]},
            {"name": "job-planner-rules", "type": "folder",
             "source": "servers/job-planner-01/rules"},
            {"name": "fleet-monitor-views", "type": "folder",
             "source": "servers/fleet-monitor-01/views"},
            {"name": "event-collector-profiles", "type": "scp",
             "host": "event-collector-01.example", "user": "config-backup",
             "key_file": "demo_key", "source": "/srv/event-collector/profiles"},
        ],
    }
    path = root / "config.json"
    path.write_text(json.dumps(config, indent=2), encoding="utf-8")
    return path


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python make_demo_data.py NEW_FOLDER")
    print(make_demo_data(sys.argv[1]))
