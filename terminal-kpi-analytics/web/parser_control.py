"""Run the parser from the web app and report how fresh the dataset is.

The parser runs as its own process and publishes with a file swap, so the
dashboard keeps answering from the previous dataset in the meantime.
"""
import os
import subprocess
import sys
import threading
import time
from datetime import datetime

import duckdb

from kpi_core import config
from kpi_core.database import read_connection
from kpi_core.log_reader import find_log_files

CONSOLE_LOG = os.path.join(config.RUN_LOGS_DIR, "parser_console.txt")

# Off when the app shows a dataset whose logs folder is unknown: a parse would
# replace that dataset with the contents of another folder.
allowed = True

_lock = threading.Lock()
_state = {"process": None, "started": None, "finished": None, "exit_code": None}


def log_file_count():
    return len(find_log_files(config.RAW_LOGS_DIR, config.LOG_FILE_PATTERNS))


def start():
    """Start a parse unless one is running. Returns True if it started."""
    if not allowed:
        return False
    with _lock:
        process = _state["process"]
        if process is not None and process.poll() is None:
            return False
        os.makedirs(config.RUN_LOGS_DIR, exist_ok=True)
        command = [sys.executable, os.path.join(config.PROJECT_ROOT, "run_parser.py"),
                   "--db", config.DB_FILE, "--logs", config.RAW_LOGS_DIR]
        with open(CONSOLE_LOG, "w", encoding="utf-8") as log:
            process = subprocess.Popen(command, cwd=config.PROJECT_ROOT, stdout=log, stderr=subprocess.STDOUT)
        _state.update(process=process, started=time.time(), finished=None, exit_code=None)
        return True


def status():
    """{'running', 'elapsed', 'exit_code', 'finished', 'last_error'}"""
    with _lock:
        process = _state["process"]
        running = process is not None and process.poll() is None
        if process is not None and not running and _state["finished"] is None:
            _state.update(finished=time.time(), exit_code=process.returncode)
        result = dict(running=running, elapsed=time.time() - _state["started"] if running else None,
                      exit_code=_state["exit_code"], finished=_state["finished"], last_error=None)
    if result["exit_code"] not in (None, 0):
        result["last_error"] = "Parser failed"
        try:
            with open(CONSOLE_LOG, encoding="utf-8", errors="replace") as fh:
                lines = [line.strip() for line in fh if line.strip()]
            result["last_error"] = lines[-1] if lines else result["last_error"]
        except OSError:
            pass
    return result


def dataset_info():
    """When the published dataset was built and from how many files."""
    if not os.path.exists(config.DB_FILE):
        return None
    mtime = os.path.getmtime(config.DB_FILE)
    info = {"published": datetime.fromtimestamp(mtime), "mtime": mtime, "files": None}
    try:
        with read_connection() as conn:
            info["files"] = conn.execute("SELECT files_parsed + files_skipped FROM parser_runs").fetchone()[0]
    except duckdb.Error:
        pass        # being swapped at this very moment; the next poll will succeed
    return info
