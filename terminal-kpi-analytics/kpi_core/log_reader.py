"""Read delivered log files: plain, gzipped, zipped, or archives of archives."""
import glob
import gzip
import io
import os
import re
import zipfile
from datetime import datetime

# Every entry starts with a bracketed local timestamp. An entry can span lines.
_ENTRY_START = re.compile(r"^(?=\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3}\])", re.MULTILINE)
_ENTRY_TIME = re.compile(r"\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3})\]")


def find_log_files(logs_dir, patterns):
    """Every matching file below logs_dir, once each, in a stable order."""
    found = set()
    for pattern in patterns:
        for path in glob.glob(os.path.join(logs_dir, pattern), recursive=True):
            if os.path.isfile(path):
                found.add(os.path.abspath(path))
    return sorted(found)


def iter_members(raw, name):
    """Yield (member_path, text) for every log inside a delivered file.

    Log rotation can ship a zip holding the live log plus older logs that are
    zips themselves, so archives are opened recursively in memory. The member
    path keeps the full nesting, which makes each event traceable to the exact
    file it came from."""
    lower = name.lower()
    if lower.endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            for inner in sorted(archive.namelist()):
                if inner.endswith("/"):
                    continue
                for member, text in iter_members(archive.read(inner), inner):
                    yield f"{name}/{member}", text
    elif lower.endswith(".gz"):
        yield from iter_members(gzip.decompress(raw), name[:-3])
    else:
        yield name, raw.decode("utf-8", errors="replace")


def iter_entries(raw, name):
    """Yield (member_path, entry_number, entry_text) in file order."""
    for member, text in iter_members(raw, name):
        entries = [e for e in _ENTRY_START.split(text) if e.strip()]
        for number, entry in enumerate(entries, 1):
            yield member, number, entry


def entry_time(entry):
    """Local time at which the entry was written, or None."""
    match = _ENTRY_TIME.match(entry)
    if not match:
        return None
    try:
        return datetime.strptime(match.group(1), "%Y-%m-%d %H:%M:%S.%f")
    except ValueError:
        return None
