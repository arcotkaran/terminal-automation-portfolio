"""Run the backup tool against pretend servers in a temporary folder.

Usage: python demo/run_demo.py
Exits with 0 only if every step behaved as described.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from make_demo_data import HERE, make_demo_data

TOOL = HERE.parent / "backup_configs.py"
CONTROL = "crane-control-settings"


def count(folder):
    return sum(p.is_file() for p in Path(folder).rglob("*"))


def main():
    checks = []

    def check(text, passed):
        checks.append(passed)
        print(f"  [{'ok' if passed else 'NOT OK'}] {text}")

    with tempfile.TemporaryDirectory(prefix="config-backup-demo-") as temp:
        root = Path(temp)
        config = make_demo_data(root)
        servers, backups = root / "servers", root / "backups"
        env = {**os.environ, "FAKE_SCP_ROOT": str(servers)}

        def step(title, *options):
            print(f"\n=== {title}", flush=True)
            return subprocess.run([sys.executable, "-B", str(TOOL), "--config", str(config), *options],
                                  env=env).returncode

        def saved(job):
            folder = backups / "snapshots" / job
            return sorted(folder.iterdir()) if folder.exists() else []

        code = step("1. Dry run", "--dry-run")
        check("exit code 0 and nothing written", code == 0 and not backups.exists())

        code = step("2. First backup")
        check("exit code 0 and one snapshot for each of 5 jobs",
              code == 0 and len(list(backups.glob("snapshots/*/*"))) == 5)

        code = step("3. Same again, nothing changed")
        check("exit code 0 and no new snapshot",
              code == 0 and len(list(backups.glob("snapshots/*/*"))) == 5)

        control = servers / "crane-control-01" / "live-settings"
        good = count(saved(CONTROL)[-1])
        shutil.rmtree(control)
        control.mkdir()
        shutil.rmtree(servers / "job-planner-01")
        (servers / "fleet-monitor-01" / "views" / "view-1.json").write_text("{}\n")
        code = step("4. One source is empty, one server is gone, one file changed")
        check("exit code 1, so a scheduler can raise an alarm", code == 1)
        check(f"empty source: the snapshot still holds all {good} files",
              len(saved(CONTROL)) == 1 and count(saved(CONTROL)[-1]) == good)
        check("the changed file was still saved by its own job",
              len(saved("fleet-monitor-views")) == 2)

        print("\n=== 5. The same empty source with robocopy /MIR (local folders)", flush=True)
        if shutil.which("robocopy"):
            mirror = root / "mirror"
            shutil.copytree(saved(CONTROL)[-1], mirror)
            before = count(mirror)
            subprocess.run(["robocopy", str(control), str(mirror), "/MIR"], stdout=subprocess.DEVNULL)
            print(f"  files in the mirror before: {before}, after: {count(mirror)}")
            check("the mirror was emptied", before == good and count(mirror) == 0)
        else:
            print("  skipped, robocopy is only on Windows")

    print(f"\n{sum(checks)} of {len(checks)} checks passed")
    return 0 if all(checks) else 1


if __name__ == "__main__":
    sys.exit(main())
