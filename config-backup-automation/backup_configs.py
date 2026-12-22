"""Pull configuration files from several servers into dated snapshots.

Each job reads one source (a folder, a list of named files, or a folder on a
Linux host over scp) and saves a new snapshot only when something changed.
A run never overwrites an earlier snapshot, and one failed job never stops the
others. See README.md for the configuration format.

Exit codes: 0 = every job fine, 1 = at least one job needs attention,
2 = the run could not start (bad configuration or backup folder).
"""
import argparse
import hashlib
import json
import logging
import os
import re
import shutil
import stat
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

log = logging.getLogger("config-backup")

SAVED, UNCHANGED, WOULD_SAVE, NOT_CHECKED = "SAVED", "UNCHANGED", "WOULD SAVE", "NOT CHECKED"
INCOMPLETE, REFUSED, FAILED = "INCOMPLETE", "REFUSED", "FAILED"
PROBLEMS = {INCOMPLETE, REFUSED, FAILED}

SNAPSHOT_NAME = re.compile(r"\d{8}T\d{9}Z")
SAFE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
SAFE_REMOTE_PATH = re.compile(r"/[A-Za-z0-9._+/-]*[A-Za-z0-9._+-]")

TOP_KEYS = {"backup_root", "keep_snapshots", "max_shrink_percent", "scp_command",
            "scp_timeout_seconds", "jobs"}
REQUIRED_KEYS = {
    "folder": {"name", "type", "source"},
    "files": {"name", "type", "source", "files"},
    "scp": {"name", "type", "host", "user", "key_file", "source"},
}
OPTIONAL_KEYS = {"folder": {"must_contain"}, "files": set(), "scp": {"must_contain"}}


class ConfigError(Exception):
    """The configuration cannot be used, so nothing is run."""


class Refused(Exception):
    """The source answered, but its content looks wrong."""


@dataclass
class Result:
    job: str
    status: str
    files: int
    message: str


# ---------------------------------------------------------------- configuration

def check_keys(where, item, required, optional):
    if not isinstance(item, dict):
        raise ConfigError(f"{where}: expected an object")
    if any("pass" in key.lower() for key in item):
        raise ConfigError(f"{where}: passwords are not supported, use an SSH key (key_file)")
    missing, unknown = required - item.keys(), item.keys() - required - optional
    if missing:
        raise ConfigError(f"{where}: missing {', '.join(sorted(missing))}")
    if unknown:
        raise ConfigError(f"{where}: unknown setting {', '.join(sorted(unknown))}")


def check_number(config, key, default, low, high):
    value = config.setdefault(key, default)
    if type(value) is not int or not low <= value <= high:
        raise ConfigError(f"{key}: expected a whole number from {low} to {high}")


def check_strings(where, value):
    if not isinstance(value, list) or not value or not all(isinstance(v, str) and v for v in value):
        raise ConfigError(f"{where}: expected a non-empty list of names")


def is_inside(path, folder):
    path, folder = os.path.normcase(path), os.path.normcase(folder)
    try:
        return os.path.commonpath([path, folder]) == folder
    except ValueError:  # different drives
        return False


def load_config(path):
    """Read and check the whole file first, so a typo stops the run before any copy."""
    path = Path(path).absolute()
    try:
        config = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as error:
        raise ConfigError(f"cannot read {path}: {error}") from error

    def local_path(where, value):
        if not isinstance(value, str) or not value:
            raise ConfigError(f"{where}: expected a path")
        return os.path.abspath(path.parent / os.path.expanduser(value))

    check_keys("config", config, {"backup_root", "jobs"}, TOP_KEYS)
    config["backup_root"] = local_path("backup_root", config["backup_root"])
    check_number(config, "keep_snapshots", 30, 1, 10000)
    check_number(config, "max_shrink_percent", 50, 0, 99)
    check_number(config, "scp_timeout_seconds", 300, 1, 86400)
    check_strings("scp_command", config.setdefault("scp_command", ["scp"]))
    if not isinstance(config["jobs"], list) or not config["jobs"]:
        raise ConfigError("jobs: expected a non-empty list")

    seen = set()
    for number, job in enumerate(config["jobs"], 1):
        where = f"job {number}"
        kind = job.get("type") if isinstance(job, dict) else None
        if not isinstance(kind, str) or kind not in REQUIRED_KEYS:
            raise ConfigError(f"{where}: type must be one of {', '.join(REQUIRED_KEYS)}")
        check_keys(where, job, REQUIRED_KEYS[kind], OPTIONAL_KEYS[kind])
        name = job["name"]
        if not isinstance(name, str) or not SAFE_NAME.fullmatch(name) or name.endswith("."):
            raise ConfigError(f"{where}: name may hold letters, digits, '.', '_' and '-' only")
        if name.lower() in seen:
            raise ConfigError(f"{where}: the name {name} is used twice")
        seen.add(name.lower())
        where = f"job {name}"
        if "must_contain" in job:
            check_strings(f"{where}: must_contain", job["must_contain"])

        if kind == "scp":
            for key in ("host", "user"):
                if not isinstance(job[key], str) or not SAFE_NAME.fullmatch(job[key]):
                    raise ConfigError(f"{where}: {key} is not valid")
            if not isinstance(job["source"], str) or not SAFE_REMOTE_PATH.fullmatch(job["source"]):
                raise ConfigError(f"{where}: source must be an absolute path without spaces")
            job["key_file"] = local_path(f"{where}: key_file", job["key_file"])
            continue

        job["source"] = local_path(f"{where}: source", job["source"])
        if kind == "folder" and is_inside(config["backup_root"], job["source"]):
            raise ConfigError(f"{where}: backup_root is inside the source folder")
        if kind == "files":
            check_strings(f"{where}: files", job["files"])
            if any(re.search(r'[\\/:*?"<>|]', f) or f in (".", "..") for f in job["files"]):
                raise ConfigError(f"{where}: files takes plain file names, not paths or wildcards")
    return config


# -------------------------------------------------------------- file operations

def sha256(path):
    with open(path, "rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def is_link(path):
    """True for a symbolic link or a Windows junction (Python 3.11 has no isjunction)."""
    info = os.lstat(path)
    junction = getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", None)
    return stat.S_ISLNK(info.st_mode) or (
        junction is not None and getattr(info, "st_reparse_tag", 0) == junction)


def scan(folder):
    """Return {relative path: sha256}. An unreadable folder raises instead of being skipped."""
    def stop(error):
        raise error

    found = {}
    for current, folders, files in os.walk(folder, onerror=stop):
        for name in folders[:]:
            if is_link(os.path.join(current, name)):
                log.warning("  link to a folder is not followed: %s", os.path.join(current, name))
                folders.remove(name)  # before 3.12, os.walk would enter a junction
        for name in files:
            full = os.path.join(current, name)
            found[Path(full).relative_to(folder).as_posix()] = sha256(full)
    return found


def copy_files(source, target, names):
    for name in names:
        destination = target / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / name, destination)
        info = os.stat(source / name)
        os.utime(destination, ns=(info.st_atime_ns, info.st_mtime_ns))


def remove_tree(folder):
    """rmtree that also copes with read-only files on Windows."""
    for current, _, files in os.walk(folder):
        for name in files:
            os.chmod(os.path.join(current, name), stat.S_IWRITE | stat.S_IREAD)
    shutil.rmtree(folder)


def publish(staging, final):
    """Rename the finished copy into place. Virus scanners can hold it briefly, so retry."""
    for attempt in range(5):
        try:
            staging.rename(final)
            return
        except PermissionError:
            if attempt == 4:
                raise
            time.sleep(0.5)


def snapshots(job_folder):
    if not job_folder.is_dir():
        return []
    return sorted(p for p in job_folder.iterdir() if p.is_dir() and SNAPSHOT_NAME.fullmatch(p.name))


def format_stamp(moment):
    return moment.strftime("%Y%m%dT%H%M%S%f")[:-3] + "Z"


def stamp_after(latest, stamp):
    """Snapshots are ordered by name, so a new one must sort last. The clock can
    repeat (about 15 ms per tick on Windows) or be set back."""
    if stamp > latest:
        return stamp
    return format_stamp(datetime.strptime(latest, "%Y%m%dT%H%M%S%fZ") + timedelta(milliseconds=1))


# ------------------------------------------------------------------------- jobs

def check_content(job, found, previous, config, accept_shrink):
    """The safeguard: refuse content that looks like a broken or wrong source."""
    if not found:
        raise Refused("source is empty, existing snapshots kept")
    missing = [name for name in job.get("must_contain", []) if name not in found]
    if missing:
        raise Refused(f"wrong source? expected file not there: {', '.join(missing)}")
    if job["type"] == "files" or accept_shrink:
        return
    limit = config["max_shrink_percent"]
    if len(found) * 100 < len(previous) * (100 - limit):
        raise Refused(f"file count fell from {len(previous)} to {len(found)} "
                      f"(limit {limit}%), use --accept-shrink {job['name']} if this is right")


def describe_change(found, previous):
    added = len(found.keys() - previous.keys())
    removed = len(previous.keys() - found.keys())
    changed = sum(found[name] != previous[name] for name in found.keys() & previous.keys())
    return f"{added} added, {changed} changed, {removed} removed"


def scp_arguments(job, config):
    """Key-only, non-interactive scp. The target is '.', so a Windows drive letter
    can never be mistaken for a host name."""
    return [*config["scp_command"], "-r",
            "-i", job["key_file"],
            "-o", "BatchMode=yes",
            "-o", "IdentitiesOnly=yes",
            "-o", "PasswordAuthentication=no",
            "-o", "KbdInteractiveAuthentication=no",
            "-o", "StrictHostKeyChecking=yes",
            "-o", "ConnectTimeout=15",
            f"{job['user']}@{job['host']}:{job['source']}", "."]


def fetch_scp(job, config, staging):
    done = subprocess.run(scp_arguments(job, config), cwd=staging, stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, errors="replace",
                          timeout=config["scp_timeout_seconds"])
    if done.returncode:
        lines = done.stderr.strip().splitlines()
        raise OSError(f"scp exit code {done.returncode}: {lines[-1] if lines else 'no message'}")


def prune(job_folder, keep):
    for old in snapshots(job_folder)[:-keep]:
        try:
            remove_tree(old)
            log.info("  removed old snapshot %s", old.name)
        except OSError as error:
            log.warning("  could not remove old snapshot %s: %s", old.name, error)


def run_job(job, config, stamp, dry_run, accept_shrink):
    name = job["name"]
    job_folder = Path(config["backup_root"]) / "snapshots" / name
    existing = snapshots(job_folder)
    previous = scan(existing[-1]) if existing else {}
    if existing:
        stamp = stamp_after(existing[-1].name, stamp)
    if job_folder.is_dir():
        for leftover in job_folder.glob(".partial-*"):
            log.warning("  unfinished copy from another run, safe to delete if none is active: %s",
                        leftover)

    absent = []
    if job["type"] == "scp":
        if not os.path.isfile(job["key_file"]):
            raise OSError(f"key file not found: {job['key_file']}")
        if dry_run:
            log.info("  would run: %s", subprocess.list2cmdline(scp_arguments(job, config)))
            return Result(name, NOT_CHECKED, 0, "dry run does not connect to the host")
    else:
        source = Path(job["source"])
        if not source.is_dir():
            raise OSError(f"source not found or not reachable: {source}")
        if job["type"] == "files":
            absent = [f for f in job["files"] if not (source / f).is_file()]
            found = {f: sha256(source / f) for f in job["files"] if f not in absent}
        else:
            found = scan(source)
        check_content(job, found, previous, config, accept_shrink)

    note = f"; not found: {', '.join(absent)}" if absent else ""
    if job["type"] != "scp" and found == previous:
        return Result(name, INCOMPLETE if absent else UNCHANGED, len(found),
                      f"same as {existing[-1].name}{note}")
    if dry_run:
        return Result(name, INCOMPLETE if absent else WOULD_SAVE, len(found),
                      describe_change(found, previous) + note)

    staging = job_folder / f".partial-{stamp}"
    staging.mkdir(parents=True)
    try:
        if job["type"] == "scp":
            fetch_scp(job, config, staging)
            found = scan(staging)
            check_content(job, found, previous, config, accept_shrink)
            if found == previous:
                return Result(name, UNCHANGED, len(found), f"same as {existing[-1].name}")
        else:
            copy_files(source, staging, found)
            if scan(staging) != found:
                raise OSError("the copy does not match the source, it may have changed meanwhile")
        publish(staging, job_folder / stamp)
    finally:
        if staging.exists():
            remove_tree(staging)

    if not absent:  # an incomplete snapshot must never push out a complete one
        prune(job_folder, config["keep_snapshots"])
    return Result(name, INCOMPLETE if absent else SAVED, len(found),
                  describe_change(found, previous) + note)


def run_all(config, stamp, dry_run=False, only=(), accept_shrink=()):
    results = []
    for job in config["jobs"]:
        name = job["name"]
        if only and name not in only:
            continue
        log.info("[%s] %s", name, job["type"])
        try:
            result = run_job(job, config, stamp, dry_run, name in accept_shrink)
        except Refused as error:
            result = Result(name, REFUSED, 0, str(error))
        except Exception as error:  # job boundary: record it and carry on with the next job
            log.debug("details", exc_info=True)
            result = Result(name, FAILED, 0, f"{type(error).__name__}: {error}")
        log.log(logging.ERROR if result.status in PROBLEMS else logging.INFO,
                "  %s: %s", result.status, result.message)
        results.append(result)
    return results


# ----------------------------------------------------------------- command line

def write_summary(results, dry_run):
    width = max(len(r.job) for r in results)
    log.info("")
    log.info("SUMMARY%s", " (dry run, nothing was written)" if dry_run else "")
    for r in results:
        log.info("  %-*s  %-11s  %4d files  %s", width, r.job, r.status, r.files, r.message)
    problems = sum(r.status in PROBLEMS for r in results)
    log.info("  %d of %d jobs without problems", len(results) - problems, len(results))
    return 1 if problems else 0


def set_up_log(log_file):
    log.setLevel(logging.DEBUG)
    for handler in log.handlers[:]:
        log.removeHandler(handler)
        handler.close()
    console = logging.StreamHandler(sys.stdout)
    console.setLevel(logging.INFO)
    log.addHandler(console)
    if log_file:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        to_file = logging.FileHandler(log_file, encoding="utf-8")
        to_file.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s"))
        log.addHandler(to_file)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Back up configuration files into dated snapshots.")
    parser.add_argument("--config", default="config.json", help="settings file (default: config.json)")
    parser.add_argument("--dry-run", action="store_true", help="check and report, write nothing")
    parser.add_argument("--only", action="append", default=[], metavar="JOB",
                        help="run this job only (repeatable)")
    parser.add_argument("--accept-shrink", action="append", default=[], metavar="JOB",
                        help="allow this job to lose many files, once (repeatable)")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")

    try:
        config = load_config(args.config)
        unknown = {*args.only, *args.accept_shrink} - {job["name"] for job in config["jobs"]}
        if unknown:
            raise ConfigError(f"no such job: {', '.join(sorted(unknown))}")
        stamp = format_stamp(datetime.now(timezone.utc))
        set_up_log(None if args.dry_run else Path(config["backup_root"]) / "logs" / f"run-{stamp}.log")
    except (ConfigError, OSError) as error:
        print(f"Cannot start: {error}", file=sys.stderr)
        return 2
    return write_summary(run_all(config, stamp, args.dry_run, args.only, args.accept_shrink),
                         args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
