"""Moves page: how long moves take, and where the time goes.

Click a histogram bar to list the moves in that duration range.
"""
import math

import pandas as pd
import plotly.graph_objects as go
from dash import dash_table, dcc, html, Input, Output, State, no_update

from web import data
from web.kpis import filter_moves as _filter_moves
from web.theme import INK_SOFT, MOVE_TYPE_COLORS, SEGMENT_COLORS, TABLE_STYLE
from web.ui import kpi_card, card_head


DETAIL_COLS = [
    ("move_id", "Move ID"),
    ("unit_no", "Container"),
    ("move_type", "Type"),
    ("crane_class", "Class"),
    ("crane_id", "Crane"),
    ("source_location", "From"),
    ("target_location", "To"),
    ("assigned_ts", "Assigned"),
    ("completed_ts", "Completed"),
    ("duration_min", "Min"),
    ("laden_slots", "Slots laden"),
    ("reposition_slots", "Slots empty"),
    ("status", "Status"),
]


layout = html.Div(className="page-moves", children=[
    html.Div(className="page-head", children=[
        html.H2("Moves"),
        html.Div("Move-level analysis and drill-down",
                 className="page-sub"),
    ]),

    # KPIs
    html.Div(className="kpi-row kpi-row-3", children=[
        kpi_card("Matching moves", "mv-kpi-count",
                 "Moves in the selected range that pass every global filter "
                 "(time, crane class, move type)."),
        kpi_card("Median duration", "mv-kpi-median",
                 "50th-percentile overall move duration — half of moves "
                 "took longer, half took less. Robust to outliers."),
        kpi_card("Max duration", "mv-kpi-max",
                 "Slowest move in the range. Worth investigating if it is far "
                 "above the median."),
    ]),

    # Two-up: histogram (drillable) + cycle-time breakdown
    html.Div(className="chart-row two-col-equal", children=[
        html.Div(className="card", children=[
            card_head("Duration distribution",
                      "click a bin to see the moves in that bucket",
                      "Overall duration = time from the move order to "
                      "completion. Bars are stacked by move type so you "
                      "can see e.g. long housekeeping vs quick discharge.",
                      explain=dict(
                      shows=('How many moves took each length of time, from request to '
                             'completion, stacked by move type.'),
                      infer=('A tight cluster means consistent execution. A long right '
                             'tail means some moves waited or were retried, and the '
                             'colours show which move types those were.'),
                      why=('Averages hide the outliers. This chart shows whether slow '
                           'moves are rare exceptions or a regular pattern, and you '
                           'can click a bar to list those moves.'),
                      caveat=('Only moves with both a request and a completion time '
                              'are plotted.'))),
            dcc.Graph(id="mv-hist",
                      config={"displayModeBar": False}),
        ]),
        html.Div(className="card", children=[
            card_head("Cycle-time breakdown",
                      "average minutes per lifecycle segment, by hour of day",
                      "Three segments: Request→Assigned (scheduling), "
                      "Assigned→Lifted (crane approach + lift), Lifted→Landed "
                      "(travel + placement). Growing segments reveal "
                      "where time is being lost.",
                      explain=dict(
                      shows=('The average minutes each hour spent in three stages: '
                             'request to assignment, assignment to lift, and lift '
                             'to landing.'),
                      infer=('Growth in request to assignment suggests scheduling or '
                             'queueing delay. Growth in assignment to lift suggests '
                             'crane travel or approach time. Growth in lift to '
                             'landing suggests travel or placement time.'),
                      why=('It separates waiting from execution, so a slow hour can '
                           'be attributed to scheduling rather than blamed on the '
                           'cranes, or the other way around.'),
                      caveat=('Moves missing a stage timestamp, or with stages out of '
                              'order (for example a retried job), are left out, so '
                              'check move counts before comparing hours.'))),
            dcc.Graph(id="mv-cycle",
                      config={"displayModeBar": False}),
        ]),
    ]),

    # Drill-down header + moves table
    html.Div(id="mv-detail-head", className="detail-head",
             children="Showing all matching moves. Click a histogram bin to narrow down."),
    html.Div(className="card table-card", children=[
        dash_table.DataTable(
            id="mv-detail-table",
            columns=[{"name": n, "id": i} for i, n in DETAIL_COLS],
            data=[], page_size=20, sort_action="native",
            **TABLE_STYLE,
        ),
    ]),
])


# ---- Helpers --------------------------------------------------------------
def _detail_rows(moves_df):
    if moves_df.empty:
        return []
    df = moves_df.copy()
    df["duration_min"] = df["duration_minutes"].round(1)
    for c in ("laden_slots", "reposition_slots"):
        df[c] = df[c].round(1)
    for c in ("assigned_ts", "completed_ts"):
        df[c] = pd.to_datetime(df[c], errors="coerce").dt.strftime("%H:%M:%S")
    cols = [c for c, _ in DETAIL_COLS]
    out = df[cols].astype(object)
    return out.where(out.notna(), None).to_dict("records")


def _empty_fig(text, height=280):
    fig = go.Figure()
    fig.add_annotation(text=text, showarrow=False,
                       font=dict(color=INK_SOFT))
    fig.update_layout(height=height, margin=dict(t=10, b=8, l=8, r=8),
                      xaxis=dict(visible=False), yaxis=dict(visible=False))
    return fig


def _bin_width(durations):
    """Whole-minute bin width giving at most 30 bars. The chart and the
    drill-down share it, so a click lists exactly the moves in the bar."""
    return max(1, math.ceil(durations.max() / 30))


def _build_hist(mv):
    d = mv.dropna(subset=["duration_minutes"]).copy()
    if d.empty:
        return _empty_fig("No durations available.")
    d["move_type"] = d["move_type"].fillna("Unknown")
    width = _bin_width(d["duration_minutes"])
    fig = go.Figure()
    for kind in sorted(d["move_type"].unique()):
        fig.add_trace(go.Histogram(
            x=d.loc[d["move_type"] == kind, "duration_minutes"], name=kind,
            xbins=dict(start=0, size=width), marker_color=MOVE_TYPE_COLORS.get(kind, "#C4CBD4"),
            hovertemplate=f"<b>{kind}</b><br>%{{x}} min<br>%{{y}} moves<extra></extra>"))
    fig.update_layout(
        height=310, margin=dict(t=10, b=8, l=8, r=8),
        barmode="stack",
        xaxis_title="minutes", yaxis_title=None,
    )
    return fig


def _build_cycle(mv):
    df = mv.copy()
    df["Request to Assigned"] = df["request_to_assigned_seconds"] / 60
    df["Assigned to Lifted"] = df["assigned_to_lifted_seconds"] / 60
    df["Lifted to Landed"] = df["lifted_to_landed_seconds"] / 60
    segs = ["Request to Assigned", "Assigned to Lifted", "Lifted to Landed"]
    df = df.dropna(subset=["completed_ts"] + segs)
    if df.empty:
        return _empty_fig("Not enough timestamped moves.")
    df["hour"] = df["completed_ts"].dt.hour
    hourly = df.groupby("hour")[segs].mean().reset_index()
    fig = go.Figure()
    for s in segs:
        fig.add_trace(go.Bar(x=hourly["hour"], y=hourly[s], name=s,
                              marker_color=SEGMENT_COLORS[s]))
    fig.update_layout(barmode="stack", height=310,
                      margin=dict(t=10, b=8, l=8, r=8),
                      xaxis_title="hour of day",
                      yaxis_title="avg minutes")
    return fig


# ---- Callbacks ------------------------------------------------------------
def register_callbacks(app):
    @app.callback(
        Output("mv-kpi-count", "children"),
        Output("mv-kpi-median", "children"),
        Output("mv-kpi-max", "children"),
        Output("mv-hist", "figure"),
        Output("mv-cycle", "figure"),
        Output("mv-detail-head", "children"),
        Output("mv-detail-table", "data"),
        Input("time-range-store", "data"),
        Input("crane-class-store", "data"),
        Input("move-type-store", "data"),
    )
    def refresh_moves(time_range, crane_class, move_types):
        mv = _filter_moves(data.load_moves(), time_range, crane_class,
                            move_types)
        dur = mv["duration_minutes"].dropna()
        count = f"{len(mv):,}"
        median = f"{dur.median():.1f} min" if not dur.empty else "—"
        mx = f"{dur.max():.0f} min" if not dur.empty else "—"
        head = html.Div([
            html.Span("All matching moves", className="dh-window"),
            html.Span(f"{len(mv)} moves", className="dh-count"),
        ])
        return (count, median, mx,
                _build_hist(mv), _build_cycle(mv),
                head, _detail_rows(mv))

    @app.callback(
        Output("mv-detail-head", "children", allow_duplicate=True),
        Output("mv-detail-table", "data", allow_duplicate=True),
        Input("mv-hist", "clickData"),
        State("time-range-store", "data"),
        State("crane-class-store", "data"),
        State("move-type-store", "data"),
        prevent_initial_call=True,
    )
    def drill_histogram(click, time_range, crane_class, move_types):
        if not click or not click.get("points"):
            return no_update, no_update
        pt = click["points"][0]
        mv = _filter_moves(data.load_moves(), time_range, crane_class,
                            move_types)
        dur = mv["duration_minutes"].dropna()
        if dur.empty:
            return no_update, no_update
        width = _bin_width(dur)
        lo = math.floor(pt["x"] / width) * width
        hi = lo + width
        sub = mv[(mv["duration_minutes"] >= lo) & (mv["duration_minutes"] < hi)]
        head = html.Div([
            html.Span("Duration bin", className="dh-window"),
            html.Span(f"{lo}–{hi} min", className="dh-crane"),
            html.Span(f"{len(sub)} moves", className="dh-count"),
        ])
        return head, _detail_rows(sub)
