import os
import zipfile
from datetime import datetime

import pytest

from crane_stats.logs import parse_line, recent_files, scan_files
from tools.generate_logs import generate

CRANES = ["CRANE-01", "CRANE-02"]
COUNTERS = ["lifts_total", "energy_used"]


def stat(time, value, crane="CRANE-01", counter="lifts_total"):
    return f"2026-01-15T{time}Z STAT crane={crane} counter={counter} value={value}"


def write_log(path, *lines):
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_parse_valid_line():
    crane, counter, reading = parse_line(stat("08:30:00.250", 42))
    assert (crane, counter, reading.value) == ("CRANE-01", "lifts_total", 42.0)
    assert reading.timestamp == datetime(2026, 1, 15, 8, 30, 0, 250_000)


@pytest.mark.parametrize("line", [
    stat("08:30:00", ""),
    stat("08:30:00", "#ERR"),
    stat("08:30:00", "nan"),
    stat("08:30:00", "-5"),
    stat("08:30:00", "12 34"),
    stat("25:00:00", 1),
    stat("08:30:00", 1).replace("-01-15", "-13-15"),
    stat("08:30:00", 1).replace("crane=CRANE-01 ", ""),
    stat("08:30:00", 1).split(" value")[0],
    stat("08:30:00", 1, crane="CRANE-0\x011"),
    stat("08:30:00", 1, counter="lifts\x1b_total"),
])
def test_malformed_lines_are_rejected(line):
    assert parse_line(line) is None


def test_malformed_line_does_not_replace_a_good_value(tmp_path):
    log = write_log(tmp_path / "a.log", stat("08:00:00", 10), stat("09:00:00", ""))
    scan = scan_files([log], CRANES, COUNTERS)
    assert scan.latest["CRANE-01", "lifts_total"].value == 10
    assert (scan.readings, scan.malformed) == (1, 1)


def test_latest_is_chosen_by_timestamp_not_by_position(tmp_path):
    first = write_log(tmp_path / "a.log", stat("10:00:00", 30), stat("08:00:00", 10))
    second = write_log(tmp_path / "b.log", stat("09:00:00", 20))
    for order in ([first, second], [second, first]):
        assert scan_files(order, CRANES, COUNTERS).latest["CRANE-01", "lifts_total"].value == 30


def test_equal_timestamps_keep_the_later_line(tmp_path):
    log = write_log(tmp_path / "a.log", stat("08:00:00", 10), stat("08:00:00", 11))
    assert scan_files([log], CRANES, COUNTERS).latest["CRANE-01", "lifts_total"].value == 11


def test_cranes_and_counters_are_kept_apart(tmp_path):
    log = write_log(
        tmp_path / "a.log",
        stat("08:00:00", 1), stat("08:00:00", 2, crane="CRANE-02"), stat("08:00:00", 3, counter="energy_used"),
    )
    latest = scan_files([log], CRANES, COUNTERS).latest
    assert {key: r.value for key, r in latest.items()} == {
        ("CRANE-01", "lifts_total"): 1, ("CRANE-02", "lifts_total"): 2, ("CRANE-01", "energy_used"): 3,
    }


def test_unlisted_names_are_counted_not_reported(tmp_path):
    log = write_log(tmp_path / "a.log", stat("08:00:00", 1, crane="CRANE-99"), stat("08:00:00", 1, counter="other"))
    scan = scan_files([log], CRANES, COUNTERS)
    assert scan.latest == {}
    assert scan.unlisted == {"crane CRANE-99": 1, "counter other": 1}


def test_zip_reads_every_log_member_and_nothing_else(tmp_path):
    path = tmp_path / "a.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("one.log", stat("08:00:00", 1))
        archive.writestr("sub/two.LOG", stat("09:00:00", 2))
        archive.writestr("notes.txt", stat("10:00:00", 3))
    scan = scan_files([path], CRANES, COUNTERS)
    assert scan.latest["CRANE-01", "lifts_total"].value == 2
    assert scan.readings == 2


def test_damaged_archive_is_skipped_and_contributes_nothing(tmp_path):
    good = write_log(tmp_path / "good.log", stat("08:00:00", 1))
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad, "w", zipfile.ZIP_STORED) as archive:
        archive.writestr("ok.log", stat("09:00:00", 2))
        archive.writestr("broken.log", stat("10:00:00", 777))
    bad.write_bytes(bad.read_bytes().replace(b"value=777", b"value=778"))  # checksum no longer matches
    scan = scan_files([bad, good], CRANES, COUNTERS)
    assert scan.latest["CRANE-01", "lifts_total"].value == 1
    assert list(scan.files_failed) == ["bad.zip"] and scan.files_read == ["good.log"]


@pytest.mark.parametrize("method", [zipfile.ZIP_DEFLATED, zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA])
def test_damaged_compressed_data_is_skipped(tmp_path, method):
    good = write_log(tmp_path / "good.log", stat("08:00:00", 1))
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad, "w", method) as archive:
        archive.writestr("x.log", "\n".join(stat("09:00:00", n) for n in range(2000)))
    data = bytearray(bad.read_bytes())
    for i in range(60, 100):  # inside the compressed data, after the 35-byte header
        data[i] ^= 0xFF
    bad.write_bytes(data)
    scan = scan_files([bad, good], CRANES, COUNTERS)
    assert list(scan.files_failed) == ["bad.zip"]
    assert scan.latest["CRANE-01", "lifts_total"].value == 1


def test_damaged_name_inside_an_archive_is_skipped(tmp_path):
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad, "w") as archive:
        archive.writestr("\u00e9.log", stat("08:00:00", 1))
    bad.write_bytes(bad.read_bytes().replace("\u00e9".encode(), b"\xff\xff"))
    assert list(scan_files([bad], CRANES, COUNTERS).files_failed) == ["bad.zip"]


def test_undecodable_bytes_do_not_stop_the_scan(tmp_path):
    log = tmp_path / "a.log"
    log.write_bytes(b"\xef\xbb\xbf" + stat("08:00:00", 5).encode() + b"\r\n\xff\xfe\x00 junk\r\n")
    assert scan_files([log], CRANES, COUNTERS).latest["CRANE-01", "lifts_total"].value == 5


def test_recent_files_uses_modification_time_and_file_type(tmp_path):
    for age, name in enumerate(["z.log", "m.zip", "a.LOG", "ignored.txt"]):
        (tmp_path / name).write_text("")
        os.utime(tmp_path / name, (1_000_000 + age, 1_000_000 + age))
    (tmp_path / "folder.log").mkdir()
    assert [p.name for p in recent_files(tmp_path, 2)] == ["m.zip", "a.LOG"]
    assert len(recent_files(tmp_path, 50)) == 3


def test_generator_is_repeatable(tmp_path):
    a = generate(tmp_path / "a", seed=3, hours=5)
    b = generate(tmp_path / "b", seed=3, hours=5)
    c = generate(tmp_path / "c", seed=4, hours=5)
    assert a.readings == b.readings and a.readings != c.readings
