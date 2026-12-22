import sqlite3
from contextlib import closing

import pytest
from openpyxl import load_workbook
from pypdf import PdfReader

from crane_stats import cli
from crane_stats.counters import load_counters

COUNTERS = load_counters()


def details(book):
    return {item: value for item, value in book["Run details"].iter_rows(min_row=2, values_only=True)}


def test_excel_matches_the_generator_for_every_crane_and_counter(demo):
    assert demo.code == 0
    expected = demo.truth.expected_latest(recent_files=20)
    book = load_workbook(demo.excel)
    checked = 0
    for i in range(1, 9):
        crane = f"CRANE-{i:02d}"
        rows = list(book[crane].iter_rows(min_row=2, values_only=True))
        assert [r[0] for r in rows] == [c.label for c in COUNTERS]
        for counter, (_, value, unit, when) in zip(COUNTERS, rows):
            assert unit == counter.unit
            if (crane, counter.name) in expected:
                true_when, true_value = expected[crane, counter.name]
                assert value == pytest.approx(counter.convert(true_value))
                assert abs((when - true_when).total_seconds()) < 0.002  # Excel stores dates as fractions
            else:
                assert (value, when) == ("N/A", "N/A")
            checked += 1
    assert checked == 192


def test_excel_summary_and_run_details(demo):
    book = load_workbook(demo.excel)
    rows = {r[0]: r[1:4] for r in book["Summary"].iter_rows(min_row=2, values_only=True)}
    assert rows["CRANE-01"] == ("Complete", 24, 0)
    assert rows["CRANE-03"] == ("Complete", 23, 1)
    assert rows["CRANE-05"] == ("Complete", 23, 1)     # last reading is older than the 20 newest files
    assert rows["CRANE-06"] == ("Incomplete", 16, 8)
    assert rows["CRANE-08"] == ("Incomplete", 0, 24)

    info = details(book)
    newest = [p.name for p in demo.truth.files[-20:]]
    assert info["Files read"] == 19
    assert info["Files skipped as unreadable"] == 1
    assert info["Skipped: fleet-damaged.zip"].startswith("BadZipFile")
    assert info["Counter readings used"] == sum(len(demo.truth.readings[n]) for n in newest)
    assert info["Malformed counter lines"] == sum(demo.truth.malformed[n] for n in newest) > 0
    assert info["Not in the list: counter test_counter"] == f"{19 * 6} lines"


def test_pdf_has_a_summary_and_one_page_per_complete_crane(demo):
    pages = [p.extract_text() for p in PdfReader(demo.pdf).pages]
    assert len(pages) == 1 + 6
    assert "6 of 8 cranes are complete" in pages[0] and "CRANE-08" in pages[0]
    for page, number in zip(pages[1:], (1, 2, 3, 4, 5, 7)):
        assert f"CRANE-0{number}" in page
        assert all(c.label in page for c in COUNTERS)
    truth = demo.truth.expected_latest(20)["CRANE-01", "lifts_total"][1]
    assert f"{truth:,}" in pages[1]


def test_history_has_raw_values_and_a_second_run_adds_nothing(demo, capsys):
    expected = demo.truth.expected_latest(20)
    with closing(sqlite3.connect(demo.db)) as db:
        rows = {(c, n): v for c, n, v in db.execute("SELECT crane, counter, raw_value FROM readings")}
    assert rows == {key: value for key, (_, value) in expected.items()}
    assert cli.main(demo.args) == 0
    assert "History: 0 new rows" in capsys.readouterr().out


def test_more_recent_files_bring_back_the_old_counter(demo, tmp_path):
    cli.main(["--logs", str(demo.logs), "--output", str(tmp_path), "--recent-files", "25"])
    book = load_workbook(tmp_path / "crane_statistics.xlsx")
    assert {r[0]: r[3] for r in book["Summary"].iter_rows(values_only=True)}["CRANE-05"] == 0


def test_threshold_and_fleet_size_arguments(demo, tmp_path):
    cli.main(["--logs", str(demo.logs), "--output", str(tmp_path), "--max-missing", "0", "--cranes", "4"])
    book = load_workbook(tmp_path / "crane_statistics.xlsx")
    status = {r[0]: r[1] for r in book["Summary"].iter_rows(min_row=2, values_only=True)}
    assert status == {"CRANE-01": "Complete", "CRANE-02": "Complete", "CRANE-03": "Incomplete", "CRANE-04": "Complete"}


def test_no_readings_gives_an_error_and_no_report(tmp_path, capsys):
    (tmp_path / "empty.log").write_text("nothing here\n")
    assert cli.main(["--logs", str(tmp_path), "--output", str(tmp_path / "out")]) == 1
    assert "No counter readings found" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()


def test_control_character_in_a_log_line_does_not_stop_the_reports(tmp_path):
    line = "2026-01-15T08:00:00Z STAT crane={} counter=lifts_total value=5\n"
    (tmp_path / "a.log").write_text(line.format("CRANE-01") + line.format("CRANE-0\x011"), encoding="utf-8")
    assert cli.main(["--logs", str(tmp_path), "--output", str(tmp_path / "out")]) == 0
    assert details(load_workbook(tmp_path / "out" / "crane_statistics.xlsx"))["Malformed counter lines"] == 1
    assert (tmp_path / "out" / "crane_statistics.pdf").exists()


def test_locked_excel_file_does_not_stop_the_pdf(demo, tmp_path, monkeypatch, capsys):
    def locked(*args):
        raise PermissionError
    monkeypatch.setattr(cli, "write_excel", locked)
    assert cli.main(["--logs", str(demo.logs), "--output", str(tmp_path)]) == 1
    assert "Close it in other programs" in capsys.readouterr().err
    assert (tmp_path / "crane_statistics.pdf").exists()


@pytest.mark.parametrize("extra", [["--recent-files", "0"], ["--max-missing", "-1"], ["--counters", "missing.csv"]])
def test_bad_arguments_stop_with_a_message(tmp_path, extra):
    with pytest.raises(SystemExit) as stop:
        cli.main(["--logs", str(tmp_path), "--output", str(tmp_path / "out"), *extra])
    assert stop.value.code == 2
