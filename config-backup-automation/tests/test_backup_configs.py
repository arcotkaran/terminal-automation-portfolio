"""Tests with temporary folders as servers and a stand-in for scp. No network is used."""
import contextlib
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(PROJECT), str(PROJECT / "demo")]

import backup_configs as tool  # noqa: E402
from make_demo_data import make_demo_data  # noqa: E402

FOLDER, FILES, PLANNER, MONITOR, SCP = (
    "crane-control-settings", "power-monitor-files", "job-planner-rules",
    "fleet-monitor-views", "event-collector-profiles")


class Base(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.addCleanup(self.close_log)
        self.root = Path(temp.name)
        self.config = make_demo_data(self.root)
        self.servers = self.root / "servers"
        self.control = self.servers / "crane-control-01" / "live-settings"
        self.power = self.servers / "power-monitor-01" / "exports"
        self.args_file = self.root / "scp_args.json"
        env = mock.patch.dict(os.environ, {"FAKE_SCP_ROOT": str(self.servers),
                                           "FAKE_SCP_ARGS": str(self.args_file)})
        env.start()
        self.addCleanup(env.stop)

    @staticmethod
    def close_log():
        for handler in tool.log.handlers[:]:
            tool.log.removeHandler(handler)
            handler.close()

    def run_tool(self, *options):
        """Run the command line in this process, return (exit code, printed text)."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = tool.main(["--config", str(self.config), *options])
        return code, out.getvalue()

    def edit_config(self, change):
        data = json.loads(self.config.read_text(encoding="utf-8"))
        change(data)
        self.config.write_text(json.dumps(data), encoding="utf-8")

    def saved(self, job):
        return tool.snapshots(self.root / "backups" / "snapshots" / job)

    def status(self, text, job):
        summary = text.split("SUMMARY")[1]
        return next(line for line in summary.splitlines() if line.split()[:1] == [job])


class NormalRuns(Base):
    def test_first_run_copies_every_job_exactly(self):
        code, text = self.run_tool()
        self.assertEqual(code, 0, text)
        self.assertEqual(tool.scan(self.saved(FOLDER)[0]), tool.scan(self.control))
        self.assertEqual(set(tool.scan(self.saved(FILES)[0])), {"meters.json", "alerts.xml"})
        remote = self.servers / "event-collector-01.example/srv/event-collector"
        self.assertEqual(tool.scan(self.saved(SCP)[0]), tool.scan(remote))

    def test_sources_are_never_modified(self):
        before = tool.scan(self.servers)
        self.run_tool()
        self.assertEqual(tool.scan(self.servers), before)

    def test_unchanged_sources_add_no_snapshot(self):
        self.run_tool()
        code, text = self.run_tool()
        self.assertEqual(code, 0)
        for job in (FOLDER, FILES, PLANNER, MONITOR, SCP):
            self.assertEqual(len(self.saved(job)), 1)
            self.assertIn("UNCHANGED", self.status(text, job))

    def test_change_adds_snapshot_and_keeps_the_old_one(self):
        self.run_tool()
        first = tool.scan(self.saved(FOLDER)[0])
        (self.control / "limits.json").write_text("new")
        (self.control / "extra.json").write_text("new")
        _, text = self.run_tool()
        self.assertIn("1 added, 1 changed, 0 removed", self.status(text, FOLDER))
        self.assertEqual(len(self.saved(FOLDER)), 2)
        self.assertEqual(tool.scan(self.saved(FOLDER)[0]), first)

    def test_log_file_holds_the_summary(self):
        self.run_tool()
        logs = list((self.root / "backups" / "logs").iterdir())
        self.assertEqual(len(logs), 1)
        self.assertIn("5 of 5 jobs without problems", logs[0].read_text(encoding="utf-8"))

    def test_only_runs_the_named_job(self):
        self.run_tool("--only", MONITOR)
        self.assertEqual(len(self.saved(MONITOR)), 1)
        self.assertEqual(self.saved(FOLDER), [])


@unittest.skipUnless(os.name == "nt", "Windows junctions")
class Junctions(Base):
    def test_junction_is_reported_and_not_followed(self):
        import _winapi
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "big.json").write_text("not part of the source")
        _winapi.CreateJunction(str(outside), str(self.control / "linked"))
        code, text = self.run_tool("--only", FOLDER)
        self.assertEqual(code, 0)
        self.assertIn("link to a folder is not followed", text)
        self.assertEqual([f for f in tool.scan(self.saved(FOLDER)[0]) if "big" in f], [])


class DryRun(Base):
    def test_writes_nothing_and_does_not_start_scp(self):
        code, text = self.run_tool("--dry-run")
        self.assertEqual(code, 0)
        self.assertFalse((self.root / "backups").exists())
        self.assertFalse(self.args_file.exists())
        self.assertIn("WOULD SAVE", self.status(text, FOLDER))
        self.assertIn("NOT CHECKED", self.status(text, SCP))

    def test_reports_a_missing_source(self):
        shutil.rmtree(self.servers / "job-planner-01")
        code, text = self.run_tool("--dry-run")
        self.assertEqual(code, 1)
        self.assertIn("FAILED", self.status(text, PLANNER))


class Safeguards(Base):
    def test_empty_source_is_refused_and_backup_kept(self):
        # This job has no must_contain and the shrink check is waived,
        # so only the check for an empty source is left to protect the backup.
        self.run_tool()
        before = tool.scan(self.saved(PLANNER)[0])
        source = self.servers / "job-planner-01" / "rules"
        shutil.rmtree(source)
        (source / "empty").mkdir(parents=True)
        code, text = self.run_tool("--accept-shrink", PLANNER)
        self.assertEqual(code, 1)
        self.assertIn("source is empty", self.status(text, PLANNER))
        self.assertEqual(len(self.saved(PLANNER)), 1)
        self.assertEqual(tool.scan(self.saved(PLANNER)[0]), before)

    def test_wrong_folder_is_refused_by_must_contain(self):
        (self.control / "limits.json").unlink()
        code, text = self.run_tool()
        self.assertEqual(code, 1)
        self.assertIn("wrong source?", self.status(text, FOLDER))
        self.assertEqual(self.saved(FOLDER), [])

    def test_large_shrink_needs_consent(self):
        self.run_tool()
        for n in range(1, 5):  # 6 files become 2
            (self.servers / "job-planner-01" / "rules" / f"rule-{n}.json").unlink()
        code, text = self.run_tool()
        self.assertEqual(code, 1)
        self.assertIn("fell from 6 to 2", self.status(text, PLANNER))
        self.assertEqual(len(self.saved(PLANNER)), 1)
        code, _ = self.run_tool("--accept-shrink", PLANNER)
        self.assertEqual(code, 0)
        self.assertEqual(len(self.saved(PLANNER)), 2)

    def test_shrink_exactly_at_the_limit_is_accepted(self):
        self.run_tool()
        for n in range(1, 4):  # 6 files become 3, limit is 50 %
            (self.servers / "job-planner-01" / "rules" / f"rule-{n}.json").unlink()
        self.assertEqual(self.run_tool()[0], 0)

    def test_old_snapshots_are_pruned_after_a_good_save_only(self):
        self.edit_config(lambda c: c.update(keep_snapshots=2))
        target = self.servers / "fleet-monitor-01" / "views" / "view-1.json"
        for n in range(4):
            target.write_text(str(n))
            self.run_tool("--only", MONITOR)
        kept = self.saved(MONITOR)
        self.assertEqual([(s / "view-1.json").read_text() for s in kept], ["2", "3"])
        shutil.rmtree(target.parent)
        self.run_tool("--only", MONITOR)
        self.assertEqual(self.saved(MONITOR), kept)

    def test_read_only_files_can_be_pruned(self):
        self.run_tool("--only", MONITOR)
        old = self.saved(MONITOR)[0]
        os.chmod(old / "view-1.json", stat.S_IREAD)
        tool.remove_tree(old)
        self.assertFalse(old.exists())

    def test_copy_that_differs_from_the_source_is_discarded(self):
        def bad_copy(source, target, names):
            for name in names:
                (target / name).write_text("damaged")
        with mock.patch.object(tool, "copy_files", bad_copy):
            code, text = self.run_tool("--only", MONITOR)
        self.assertEqual(code, 1)
        self.assertIn("does not match", self.status(text, MONITOR))
        self.assertEqual(list((self.root / "backups/snapshots" / MONITOR).iterdir()), [])


class Failures(Base):
    def test_missing_server_does_not_stop_the_other_jobs(self):
        for server in ("crane-control-01", "power-monitor-01"):  # jobs 1 and 2 of 5
            shutil.rmtree(self.servers / server)
        code, text = self.run_tool()
        self.assertEqual(code, 1)
        for job in (FOLDER, FILES):
            self.assertIn("FAILED", self.status(text, job))
        for job in (PLANNER, MONITOR, SCP):
            self.assertIn("SAVED", self.status(text, job))
        self.assertIn("3 of 5 jobs without problems", text)

    def test_unexpected_error_stays_inside_its_job(self):
        real = tool.scan

        def scan(folder):
            if "job-planner" in str(folder):
                raise RuntimeError("boom")
            return real(folder)
        with mock.patch.object(tool, "scan", scan):
            code, text = self.run_tool()
        self.assertEqual(code, 1)
        self.assertIn("RuntimeError: boom", self.status(text, PLANNER))
        self.assertIn("SAVED", self.status(text, SCP))

    def test_missing_named_file_is_reported_and_the_rest_saved(self):
        (self.power / "alerts.xml").unlink()
        for _ in range(2):  # must stay visible on later runs too
            code, text = self.run_tool()
            self.assertEqual(code, 1)
            self.assertIn("INCOMPLETE", self.status(text, FILES))
            self.assertIn("not found: alerts.xml", self.status(text, FILES))
        self.assertEqual(set(tool.scan(self.saved(FILES)[-1])), {"meters.json"})
        self.assertEqual(len(self.saved(FILES)), 1)

    def test_incomplete_snapshot_does_not_push_out_a_complete_one(self):
        self.edit_config(lambda c: c.update(keep_snapshots=1))
        self.run_tool("--only", FILES)
        (self.power / "alerts.xml").unlink()
        self.run_tool("--only", FILES)
        self.assertEqual(len(self.saved(FILES)), 2)
        self.assertTrue((self.saved(FILES)[0] / "alerts.xml").exists())

    def test_newest_snapshot_sorts_last_when_the_clock_repeats_or_goes_back(self):
        self.edit_config(lambda c: c.update(keep_snapshots=1))
        config = tool.load_config(self.config)
        for number, stamp in enumerate(("20300101T120000999Z", "20300101T120000999Z",
                                        "20290101T000000000Z")):
            (self.power / "meters.json").write_text(f'{{"run": {number}}}', encoding="utf-8")
            result = tool.run_all(config, stamp, only=[FILES])[0]
            self.assertEqual(result.status, tool.SAVED, result.message)
            self.assertEqual([p.name for p in self.saved(FILES)],
                             [f"20300101T1200{['00999', '01000', '01001'][number]}Z"])
            self.assertIn(str(number), (self.saved(FILES)[0] / "meters.json").read_text())


class Scp(Base):
    def test_arguments_are_key_only_and_non_interactive(self):
        self.run_tool("--only", SCP)
        args = json.loads(self.args_file.read_text(encoding="utf-8"))
        for option in ("BatchMode=yes", "PasswordAuthentication=no", "StrictHostKeyChecking=yes",
                       "KbdInteractiveAuthentication=no", "IdentitiesOnly=yes"):
            self.assertIn(option, args)
        self.assertEqual(args[args.index("-i") + 1], str(self.root / "demo_key"))
        user, rest = args[-2].split("@")
        self.assertEqual((user, rest), ("config-backup",
                         "event-collector-01.example:/srv/event-collector/profiles"))
        self.assertEqual(args[-1], ".")

    def test_dropped_connection_leaves_no_partial_snapshot(self):
        self.run_tool("--only", SCP)
        before = tool.scan(self.saved(SCP)[0])
        with mock.patch.dict(os.environ, {"FAKE_SCP_FAIL": "1"}):
            code, text = self.run_tool("--only", SCP)
        self.assertEqual(code, 1)
        self.assertIn("Connection closed", self.status(text, SCP))
        self.assertEqual(len(list((self.root / "backups/snapshots" / SCP).iterdir())), 1)
        self.assertEqual(tool.scan(self.saved(SCP)[0]), before)

    def test_empty_remote_folder_is_refused(self):
        self.run_tool("--only", SCP)
        remote = self.servers / "event-collector-01.example/srv/event-collector/profiles"
        shutil.rmtree(remote)
        remote.mkdir()
        code, text = self.run_tool("--only", SCP)
        self.assertEqual(code, 1)
        self.assertIn("source is empty", self.status(text, SCP))
        self.assertEqual(len(self.saved(SCP)), 1)

    def test_missing_key_or_program_fails_only_this_job(self):
        self.edit_config(lambda c: c.update(scp_command=["no-such-scp-program"]))
        code, text = self.run_tool()
        self.assertEqual(code, 1)
        self.assertIn("4 of 5 jobs", text)
        (self.root / "demo_key").unlink()
        self.assertIn("key file not found", self.run_tool()[1])

    def test_timeout_is_a_failure(self):
        sleeper = [sys.executable, "-c", "import time; time.sleep(30)"]
        self.edit_config(lambda c: c.update(scp_command=sleeper, scp_timeout_seconds=1))
        code, text = self.run_tool("--only", SCP)
        self.assertEqual(code, 1)
        self.assertIn("TimeoutExpired", self.status(text, SCP))


class Configuration(Base):
    def assert_rejected(self, change, message):
        original = self.config.read_text(encoding="utf-8")
        self.edit_config(change)
        code, text = self.run_tool()
        self.config.write_text(original, encoding="utf-8")
        self.assertEqual(code, 2, text)
        self.assertIn(message, text)
        self.assertFalse((self.root / "backups").exists())

    def test_password_settings_are_rejected(self):
        for key in ("password", "Passwd", "ssh_pass"):
            self.assert_rejected(lambda c: c["jobs"][4].update({key: "x"}), "passwords are not supported")

    def test_bad_settings_stop_the_run_before_any_copy(self):
        cases = [
            (lambda c: c.pop("jobs"), "missing jobs"),
            (lambda c: c.update(jobs=[]), "non-empty list"),
            (lambda c: c.update(keep_snapshots=0), "keep_snapshots"),
            (lambda c: c.update(max_shrink_percent="50"), "max_shrink_percent"),
            (lambda c: c.update(backup_rot="x"), "unknown setting backup_rot"),
            (lambda c: c["jobs"][0].update(type="ftp"), "type must be one of"),
            (lambda c: c["jobs"][0].update(name="../up"), "name may hold"),
            (lambda c: c["jobs"][1].update(name=FOLDER.upper()), "used twice"),
            (lambda c: c["jobs"][1].update(files=["../secret.txt"]), "plain file names"),
            (lambda c: c["jobs"][1].update(files=[]), "non-empty list"),
            (lambda c: c["jobs"][4].update(host="-oProxyCommand=x"), "host is not valid"),
            (lambda c: c["jobs"][4].update(source="/opt/a;reboot"), "absolute path"),
            (lambda c: c["jobs"][0].update(source="."), "inside the source"),
        ]
        for change, message in cases:
            with self.subTest(message):
                self.assert_rejected(change, message)

    def test_unknown_job_option_and_broken_json(self):
        self.assertEqual(self.run_tool("--only", "typo")[0], 2)
        self.config.write_text("{", encoding="utf-8")
        self.assertEqual(self.run_tool()[0], 2)

    def test_example_config_is_valid(self):
        config = tool.load_config(PROJECT / "config.example.json")
        self.assertEqual({job["type"] for job in config["jobs"]}, {"folder", "files", "scp"})

    @unittest.skipUnless(os.name == "nt", "Windows paths")
    def test_share_path_is_kept_as_a_network_path(self):
        job = tool.load_config(PROJECT / "config.example.json")["jobs"][0]
        self.assertEqual(Path(job["source"]).drive, r"\\" + r"crane-control-01.example\apps")


@unittest.skipUnless(os.name == "nt", "batch launcher")
class Launcher(Base):
    def test_launcher_passes_options_and_exit_code(self):
        for name in ("run_backup.bat", "backup_configs.py"):
            shutil.copyfile(PROJECT / name, self.root / name)
        env = {**os.environ, "PATH": str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"]}

        def launch(*options):
            return subprocess.run(["cmd", "/d", "/c", str(self.root / "run_backup.bat"), *options],
                                  env=env, capture_output=True, text=True)
        self.assertIn("dry run", launch("--dry-run").stdout)
        self.assertFalse((self.root / "backups").exists())
        self.assertEqual(launch().returncode, 0)
        shutil.rmtree(self.servers / "job-planner-01")
        self.assertEqual(launch().returncode, 1)


if __name__ == "__main__":
    unittest.main()
