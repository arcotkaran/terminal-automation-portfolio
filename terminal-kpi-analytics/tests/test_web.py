"""The web app and the exported report, on the synthetic half day."""
import re
import shutil

import pytest

from kpi_core import config, pipeline
from synthetic.emit import generate
from web import app as web_app
from web import data, kpis, parser_control, report
from web.pages import moves as moves_page, trains as trains_page


def callback(output):
    """The undecorated function behind the callback that sets `output`."""
    key = next(k for k in web_app.app.callback_map if output in k and "@" not in k)
    return web_app.app.callback_map[key]["callback"].__wrapped__


@pytest.mark.parametrize("path", [p for p, *_ in web_app.PAGES])
def test_pages_render(day, use_db, path):
    use_db(day.db)
    page, nav = web_app.render_page(path, 0)
    assert page is not None and len(nav) == len(web_app.PAGES)


def test_clean_start_without_a_dataset(tmp_path, use_db):
    use_db(tmp_path / "missing.duckdb")
    assert web_app.server.test_client().get("/").status_code == 200
    page, _ = web_app.render_page("/trains", 0)
    assert "No dataset yet" in page.children
    assert web_app.filter_strip() is None


def test_pages_keep_one_dataset_until_it_is_refreshed(day, tmp_path, use_db):
    """A parse that finishes while someone is looking must not mix two datasets."""
    live = tmp_path / "live.duckdb"
    shutil.copy2(day.db, live)
    use_db(live)
    moves = len(data.load_moves())              # only the moves have been asked for so far
    generate(str(tmp_path / "logs"), seed=3, hours=6, faults=0)
    stats = pipeline.run(str(tmp_path / "logs"), str(live))
    assert len(data.load_train_visits()) == day.stats["train_visits"] != stats["train_visits"]
    assert len(data.load_moves()) == moves
    data.clear_caches()
    assert (len(data.load_moves()), len(data.load_train_visits())) == (stats["moves"], stats["train_visits"])


@pytest.mark.parametrize("crane_class, move_types", [("All", []), ("Rail", []), ("Yard", ["Housekeeping"]),
                                                     ("Rail", ["Rehandle"])])
def test_page_callbacks_accept_every_filter(day, use_db, crane_class, move_types):
    """The last case matches no move at all."""
    use_db(day.db)
    first, last = data.data_window()
    window = {"start": first.isoformat(), "end": last.isoformat()}
    for output in ("kpi-total-moves.children", "tm-kpi-total.children", "mv-kpi-count.children",
                   "cr-kpi-active.children", "tr-kpi-visits.children"):
        assert callback(output)(window, crane_class, move_types)


def test_histogram_drill_down_lists_exactly_the_moves_in_the_bar(day, use_db):
    use_db(day.db)
    durations = data.load_moves()["duration_minutes"].dropna()
    width = moves_page._bin_width(durations)
    drill = web_app.app.callback_map[next(k for k in web_app.app.callback_map
                                          if "mv-detail-head" in k and "@" in k)]["callback"].__wrapped__
    listed = 0
    for left in range(0, int(durations.max()) + width, width):
        listed += len(drill({"points": [{"x": left + width / 2}]}, None, "All", [])[1])
    assert listed == len(durations)


def test_time_filter_does_not_cut_train_timings(day, use_db):
    """A window that starts in the middle of a discharge shows the whole train."""
    use_db(day.db)
    moves = data.load_moves()
    train = moves[(moves["train_visit_id"] == "TRN-101") & (moves["train_direction"] == "Discharged")]
    window = {"start": train["completed_ts"].median().isoformat(), "end": data.data_window()[1].isoformat()}
    cut = kpis.filter_moves(moves, window, "All", [])
    assert 0 < (cut["train_visit_id"] == "TRN-101").sum() < (moves["train_visit_id"] == "TRN-101").sum()
    whole = {row["train_visit_id"]: row for row in trains_page._visit_rows(trains_page._timings(moves))}
    shown = callback("tr-kpi-visits.children")(window, "All", [])[8]
    assert shown[0]["train_visit_id"] == "TRN-101"
    assert all(row == whole[row["train_visit_id"]] for row in shown)
    exported = report.build_report(window)
    assert f"<td>{len(train)} of {len(train)}</td>" in exported


@pytest.fixture
def app_options(monkeypatch, use_db):
    use_db(config.DB_FILE)      # restores the settings and clears the caches afterwards
    monkeypatch.setattr(config, "RAW_LOGS_DIR", config.RAW_LOGS_DIR)
    monkeypatch.setattr(parser_control, "allowed", True)
    started = []
    monkeypatch.setattr(parser_control.subprocess, "Popen", lambda command, **_: started.append(command) or 1 / 0)
    return started


def test_parse_is_off_for_a_dataset_without_its_logs(app_options, day):
    web_app.open_dataset(db=str(day.db))
    assert parser_control.start() is False and app_options == []
    lines, disabled, *_ = web_app.parse_status(0, 0, None)
    assert disabled and "Parsing is off" in lines[0].children


def test_parse_uses_the_logs_that_belong_to_the_dataset(app_options, day, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RUN_LOGS_DIR", str(tmp_path))
    monkeypatch.setattr(parser_control, "CONSOLE_LOG", str(tmp_path / "console.txt"))
    web_app.open_dataset(db=str(day.db), logs=str(day.logs))
    with pytest.raises(ZeroDivisionError):      # stands in for starting the process
        parser_control.start()
    assert app_options[0][-4:] == ["--db", str(day.db), "--logs", str(day.logs)]


def test_other_logs_cannot_replace_the_default_dataset(app_options, tmp_path):
    with pytest.raises(ValueError, match="--logs needs --db"):
        web_app.open_dataset(logs=str(tmp_path))


def test_unknown_table_name_is_not_queried(day, use_db):
    use_db(day.db)
    summary, body = callback("data-summary.children")("moves; DROP TABLE moves")
    assert (summary, body) == ("Unknown table.", None)


def test_source_message_is_reachable_from_a_finding(day, use_db):
    use_db(day.db)
    finding = data.table("integrity_issues").dropna(subset=["source_message_id"]).iloc[0]
    xml, _, places = data.source_message(finding["source_message_id"])
    assert xml.startswith("<?xml") and places[0][2] > 0
    assert data.source_message("nope") is None


def test_report_is_self_contained_and_agrees_with_the_dashboard(day, use_db):
    use_db(day.db)
    text = web_app.export_report(1, None, "All", [])["content"]
    markup = re.sub(r"<script.*?</script>", "", text, flags=re.S)
    assert "Plotly.newPlot" in text
    assert not re.search(r'<(script|link|img)[^>]+(src|href)=', text)       # nothing is fetched
    for heading in ("Overview", "Terminal throughput", "Moves", "Cranes", "Trains", "Rail planning",
                    "Every move in this report"):
        assert f">{heading}</h2>" in markup
    assert f">{kpis.avg_duration_minutes(data.load_moves()):.1f} min<" in markup
    assert f"{len(data.load_moves()):,} rows" in markup
    assert "click a bin" not in markup.lower()


def test_report_escapes_text_from_the_logs(use_db):
    import pandas as pd
    assert "<b>" not in report._table_html("t", pd.DataFrame({"unit": ["<b>x</b>"]}))


def test_feedback_is_saved_with_a_safe_name(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "FEEDBACK_DIR", str(tmp_path / "feedback"))
    client = web_app.server.test_client()
    assert client.post("/api/feedback", data='{"kind": "bug"}', content_type="text/plain").status_code == 400
    answer = client.post("/api/feedback", json={"kind": "../bug", "description": "../../etc: Wrong total"})
    saved = [p.name for p in (tmp_path / "feedback").iterdir()]
    assert answer.status_code == 200 and saved == [answer.json["file"]]
    assert re.fullmatch(r"\d{8}_\d{6}_\d{6}_note_etc_wrong_total\.json", saved[0])
