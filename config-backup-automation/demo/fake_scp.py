"""Stand-in for scp, used by the demo and the tests. It never opens a connection.

FAKE_SCP_ROOT  folder that holds one sub-folder per pretend host
FAKE_SCP_ARGS  optional file that receives the arguments as JSON
FAKE_SCP_FAIL  if set, copy one file and then fail, like a dropped connection
"""
import json
import os
import shutil
import sys
from pathlib import Path

args = sys.argv[1:]
if os.environ.get("FAKE_SCP_ARGS"):
    Path(os.environ["FAKE_SCP_ARGS"]).write_text(json.dumps(args), encoding="utf-8")

host, remote_path = args[-2].split("@", 1)[1].split(":", 1)
source = Path(os.environ["FAKE_SCP_ROOT"]) / host / remote_path.lstrip("/")
target = Path(args[-1]) / source.name
if not source.is_dir():
    sys.exit(f"scp: {remote_path}: No such file or directory")
if os.environ.get("FAKE_SCP_FAIL"):
    target.mkdir()
    first = sorted(source.iterdir())[0]
    shutil.copyfile(first, target / first.name)
    sys.exit("scp: Connection closed")
shutil.copytree(source, target)
