"""Dash app shell: navigation, global filters, dataset controls and routing.

Every filter writes to a dcc.Store and every page listens to those stores, so
a filter change reaches all pages. A page is a module in web/pages with a
`layout` (a component, or a function when it depends on the dataset) and
`register_callbacks(app)`.

Run:  python web/app.py   then open http://localhost:8050
"""
import argparse
import json
import os
import re
import sys
from datetime import datetime, timedelta

import pandas as pd
from dash import Dash, Input, Output, State, ctx, dcc, html, no_update
from flask import jsonify, request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from kpi_core import config  # noqa: E402
from web import data, parser_control, report  # noqa: E402
from web.pages import (  # noqa: E402
    cranes, data_page, explore, integrity_page, moves, overview, terminal, trains,
)
from web.ui import empty_hint, info  # noqa: E402

app = Dash(__name__, title=f"{config.SITE_NAME} KPI", suppress_callback_exceptions=True)
server = app.server
server.config["MAX_CONTENT_LENGTH"] = 256 * 1024


# ---- Feedback endpoint ----------------------------------------------------------
@server.route("/api/feedback", methods=["POST"])
def save_feedback():
    """Store one report from the in-app Report button as a JSON file.

    Only accepts a JSON content type, which another website cannot send to
    localhost without the browser asking first."""
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"ok": False, "error": "expected a JSON object"}), 400
    kind = payload.get("kind") if payload.get("kind") in ("bug", "improvement", "question") else "note"
    words = re.sub(r"[^a-z0-9]+", "_", str(payload.get("description") or "").lower()[:30]).strip("_")
    now = datetime.now()
    name = "_".join(filter(None, [f"{now:%Y%m%d_%H%M%S_%f}", kind, words])) + ".json"
    os.makedirs(config.FEEDBACK_DIR, exist_ok=True)
    with open(os.path.join(config.FEEDBACK_DIR, name), "w", encoding="utf-8") as fh:
        json.dump({**payload, "saved_at": now.isoformat(timespec="seconds")}, fh, indent=2, ensure_ascii=False)
    return jsonify({"ok": True, "file": name})


# ---- Navigation -------------------------------------------------------------------
PAGES = [
    ("/", "Overview", "◐", overview),
    ("/terminal", "Terminal", "≡", terminal),
    ("/trains", "Trains", "▤", trains),
    ("/moves", "Moves", "→", moves),
    ("/cranes", "Cranes", "◈", cranes),
    ("/explore", "Explore", "⌕", explore),
    ("/data", "Data", "▦", data_page),
    ("/integrity", "Integrity", "✓", integrity_page),
]
PAGE_BY_PATH = {path: module for path, _, _, module in PAGES}


# ---- Global filter strip --------------------------------------------------------------
def _slider_marks(first, last):
    """Hour marks, thinned so at most about eight labels share the slider."""
    hours = pd.date_range(pd.Timestamp(first).ceil("h"), last, freq="h")
    every = max(1, -(-len(hours) // 8))
    return {int((h - pd.Timestamp(first)).total_seconds()): f"{h:%H:%M}" for h in hours[::every]}


def filter_strip():
    first, last = data.data_window()
    if first is None:
        return None
    # The slider counts seconds from the start of the data. Plain numbers of
    # seconds carry no time zone, so nothing can shift by an offset.
    span = int((last - first).total_seconds())
    move_types = sorted(t for t in data.load_moves()["move_type"].dropna().unique() if t)
    return html.Div(className="filter-strip", children=[
        html.Div(className="filter-group", children=[
            html.Label(["Time range", info("Applies to every page except Explore, Data and Integrity. "
                                           "Presets count back from the end of the data.")],
                       className="filter-label"),
            dcc.Dropdown(id="time-preset", value="all", clearable=False, className="filter-input",
                         options=[{"label": "All", "value": "all"},
                                  {"label": "Last 8 hours", "value": "8"},
                                  {"label": "Last 4 hours", "value": "4"},
                                  {"label": "Last hour", "value": "1"}]),
            dcc.RangeSlider(id="time-slider", min=0, max=span, value=[0, span], step=15 * 60,
                            marks=_slider_marks(first, last), allowCross=False, className="filter-slider"),
        ]),
        html.Div(className="filter-group filter-group-narrow", children=[
            html.Label(["Crane class", info("Rail cranes serve the tracks. Yard cranes serve the stacks, "
                                            "trucks and the warehouse.")], className="filter-label"),
            dcc.Dropdown(id="crane-class-select", value="All", clearable=False, className="filter-input",
                         options=[{"label": "All classes", "value": "All"},
                                  {"label": "Rail", "value": "Rail"}, {"label": "Yard", "value": "Yard"}]),
        ]),
        html.Div(className="filter-group", children=[
            html.Label(["Move types", info("From the move order. Productive serves a train, truck or the "
                                           "warehouse; Housekeeping tidies the yard; Rehandle clears a unit "
                                           "that blocks another. Leave empty for all.")],
                       className="filter-label"),
            dcc.Dropdown(id="move-type-select", options=move_types, value=[], multi=True,
                         placeholder="All types", className="filter-input"),
        ]),
        html.Div(className="strip-side", children=[
            html.Div(id="filter-summary", className="filter-summary"),
            html.Div(className="strip-buttons", children=[
                html.Button("Refresh dataset", id="refresh-dataset", n_clicks=0,
                            title="Load the newest published dataset and reset the time range."),
                html.Button("Export report", id="export-report", n_clicks=0,
                            title="Download this view as one interactive HTML file that opens on any "
                                  "computer without Python, a server or internet."),
            ]),
        ]),
    ])


# ---- Layout -----------------------------------------------------------------------------
def serve_layout():
    return html.Div(className="app-shell", children=[
        dcc.Location(id="url", refresh=False),
        dcc.Store(id="time-range-store"),
        dcc.Store(id="crane-class-store", data="All"),
        dcc.Store(id="move-type-store", data=[]),
        dcc.Store(id="dataset-revision", data=0),
        dcc.Store(id="dataset-reload"),
        dcc.Store(id="parse-seen", data=parser_control.status()["finished"]),
        dcc.Download(id="report-download"),
        dcc.Interval(id="parse-poll", interval=2000),
        html.Div(className="sidebar", children=[
            html.Div(className="brand", children=[
                html.Div(f"{config.SITE_NAME} KPI", className="brand-title"),
                html.Div("Synthetic data", className="brand-sub"),
            ]),
            html.Nav(id="side-nav", className="nav"),
            html.Div(className="side-foot", children=[
                html.Div(id="db-status", className="db-status"),
                html.Div(id="parse-status", className="parse-status"),
                html.Button("Parse logs", id="parse-start", n_clicks=0, className="parse-button",
                            title="Rebuild the dataset from every log in its logs folder. The current data stays "
                                  "on screen until the new dataset is ready."),
            ]),
        ]),
        html.Div(className="main-col", children=[
            html.Div(filter_strip(), id="filter-strip-wrap"),
            html.Div(id="page-container", className="page-container"),
        ]),
    ])


app.layout = serve_layout


# ---- Routing and dataset refresh ----------------------------------------------------------
@app.callback(
    Output("page-container", "children"),
    Output("side-nav", "children"),
    Input("url", "pathname"),
    Input("dataset-revision", "data"),
)
def render_page(pathname, _):
    path = pathname if pathname in PAGE_BY_PATH else "/"
    nav = [dcc.Link(href=p, className="nav-link" + (" nav-link-active" if p == path else ""), children=[
        html.Span(icon, className="nav-icon"), html.Span(label, className="nav-label")])
        for p, label, icon, _ in PAGES]
    if data.data_window()[0] is None:
        return empty_hint("No dataset yet. Put logs in raw_logs (or run generate_logs.py), "
                          "then press Parse logs."), nav
    page = PAGE_BY_PATH[path].layout
    return page() if callable(page) else page, nav


@app.callback(
    Output("filter-strip-wrap", "children"),
    Output("dataset-revision", "data"),
    Input("dataset-reload", "data"),
    prevent_initial_call=True,
)
def reload_dataset(_):
    data.clear_caches()
    return filter_strip(), datetime.now().isoformat()


@app.callback(
    Output("dataset-reload", "data", allow_duplicate=True),
    Input("refresh-dataset", "n_clicks"),
    prevent_initial_call=True,
)
def request_reload(clicks):
    return datetime.now().isoformat() if clicks else no_update


# ---- Filters to stores --------------------------------------------------------------------
@app.callback(
    Output("time-slider", "value"),
    Input("time-preset", "value"),
    prevent_initial_call=True,
)
def preset_to_slider(preset):
    first, last = data.data_window()
    if first is None:
        return no_update
    span = int((last - first).total_seconds())
    return [0 if preset == "all" else max(0, span - int(preset) * 3600), span]


@app.callback(
    Output("time-range-store", "data"),
    Output("filter-summary", "children"),
    Input("time-slider", "value"),
)
def slider_to_store(value):
    first, last = data.data_window()
    if not value or first is None:
        return {}, ""
    # A handle at either end means the edge of the data, not the whole second it
    # was rounded to, or the first and last moves would fall outside.
    span = int((last - first).total_seconds())
    start = first if value[0] <= 0 else first + timedelta(seconds=int(value[0]))
    end = last if value[1] >= span else first + timedelta(seconds=int(value[1]))
    count = int(data.load_moves()["reference_ts"].between(start, end).sum())
    return ({"start": start.isoformat(), "end": end.isoformat()},
            f"{start:%d %b %H:%M} → {end:%d %b %H:%M}  ·  {count:,} moves")


@app.callback(Output("crane-class-store", "data"), Input("crane-class-select", "value"))
def class_to_store(value):
    return value


@app.callback(Output("move-type-store", "data"), Input("move-type-select", "value"))
def types_to_store(value):
    return value or []


# ---- Report and parser --------------------------------------------------------------------
@app.callback(
    Output("report-download", "data"),
    Input("export-report", "n_clicks"),
    State("time-range-store", "data"),
    State("crane-class-store", "data"),
    State("move-type-store", "data"),
    prevent_initial_call=True,
)
def export_report(clicks, time_range, crane_class, move_types):
    if not clicks:
        return no_update
    return dict(content=report.build_report(time_range, crane_class, move_types),
                filename=f"kpi_report_{datetime.now():%Y%m%d_%H%M}.html")


@app.callback(
    Output("parse-status", "children"),
    Output("parse-start", "disabled"),
    Output("dataset-reload", "data"),
    Output("parse-seen", "data"),
    Input("parse-poll", "n_intervals"),
    Input("parse-start", "n_clicks"),
    State("parse-seen", "data"),
)
def parse_status(_, clicks, seen):
    if clicks and ctx.triggered_id == "parse-start":
        parser_control.start()
    state = parser_control.status()
    logs = parser_control.log_file_count()
    if state["running"]:
        return ([html.Div(f"Parsing {logs} logs… {int(state['elapsed'])} s", className="parse-running"),
                 html.Div("Current data stays available.", className="db-window")], True, no_update, seen)

    reload_token = no_update
    if state["finished"] and state["finished"] != seen:
        seen = state["finished"]
        if state["exit_code"] == 0:
            reload_token = seen
    if state["exit_code"] not in (None, 0):
        return ([html.Div("Parse failed, data unchanged", className="parse-failed"),
                 html.Div(state["last_error"], className="db-window", title=state["last_error"])],
                False, reload_token, seen)

    built = parser_control.dataset_info()
    if not parser_control.allowed:
        lines = [html.Div("Parsing is off: this dataset was opened without its --logs folder.", className="db-window")]
        if built and built["mtime"] != data.loaded_mtime():
            lines.append(html.Div("Newer dataset available. Press Refresh dataset.", className="parse-stale"))
        return lines, True, reload_token, seen
    if built is None:
        return html.Div(f"{logs} logs ready to parse", className="db-window"), False, reload_token, seen
    files = built["files"]
    lines = [html.Div(f"Built {built['published']:%d %b %H:%M}" + (f" from {files} logs" if files is not None else ""),
                      className="db-window")]
    if files is not None and logs != files:
        lines.append(html.Div(f"{logs} logs in the folder. Parse to update.", className="parse-stale"))
    if reload_token is no_update and built["mtime"] != data.loaded_mtime():
        lines.append(html.Div("Newer dataset available. Press Refresh dataset.", className="parse-stale"))
    return lines, False, reload_token, seen


@app.callback(
    Output("db-status", "children"),
    Input("dataset-revision", "data"),
)
def dataset_status(_):
    first, last = data.data_window()
    if first is None:
        return html.Div("Nothing loaded")
    return [html.Div(f"{len(data.load_moves()):,} moves", className="db-count"),
            html.Div(f"{first:%d %b %H:%M} to {last:%d %b %H:%M}", className="db-window")]


for _, _, _, page_module in PAGES:
    page_module.register_callbacks(app)


def open_dataset(db=None, logs=None):
    """Choose the dataset to show and the logs folder that Parse logs rebuilds
    it from. The two belong together, so another dataset needs its own folder."""
    target = os.path.abspath(db or config.DB_FILE)
    folder = os.path.abspath(logs or config.RAW_LOGS_DIR)
    other_db, other_logs = target != config.DB_FILE, folder != config.RAW_LOGS_DIR
    if other_logs and not other_db:
        raise ValueError("--logs needs --db, or Parse logs would replace the default dataset")
    parser_control.allowed = bool(logs) or not other_db
    config.DB_FILE, config.RAW_LOGS_DIR = target, folder
    data.clear_caches()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description="Terminal KPI dashboard")
    cli.add_argument("--db", help="dataset to open instead of the default one")
    cli.add_argument("--logs", help="logs folder of that dataset; without it Parse logs is switched off")
    cli.add_argument("--port", type=int, default=8050)
    args = cli.parse_args()
    try:
        open_dataset(args.db, args.logs)
    except ValueError as exc:
        cli.error(str(exc))
    app.run(debug=False, host="127.0.0.1", port=args.port)
