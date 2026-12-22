"""Cranes page: productivity, travel and automation mode per crane.

Click a segment of the hourly chart to list that crane's moves in that hour.
"""
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from dash import dash_table, dcc, html, Input, Output, State, no_update

from kpi_core import config
from web import data, kpis
from web.kpis import filter_moves as _filter_moves
from web.theme import ACCENT, ACCENT_SOFT, INK_SOFT, TABLE_STYLE, crane_color
from web.ui import kpi_card, card_head


MODE_COLORS = {"Automatic": "#7FA8CC", "Remote": "#DCBE7F",
               "Manual": "#CE8B84"}

DETAIL_COLS = [
    ("move_id", "Move ID"),
    ("unit_no", "Container"),
    ("move_type", "Type"),
    ("source_location", "From"),
    ("target_location", "To"),
    ("train_visit_id", "Train"),
    ("assigned_ts", "Assigned"),
    ("completed_ts", "Completed"),
    ("duration_min", "Min"),
    ("laden_slots", "Slots laden"),
    ("reposition_slots", "Slots empty"),
    ("status", "Status"),
]


layout = html.Div(className="page-cranes", children=[
    html.Div(className="page-head", children=[
        html.H2("Cranes"),
        html.Div("Fleet utilisation, automation modes, and drill-down",
                 className="page-sub"),
    ]),

    # KPIs
    html.Div(className="kpi-row kpi-row-4", children=[
        kpi_card("Active cranes", "cr-kpi-active",
                 "Number of distinct cranes with at least one move in the "
                 f"selected range, of {len(config.CRANE_CLASSES)} in the fleet."),
        kpi_card("Top crane", "cr-kpi-top",
                 "The crane with the most moves in the selected range. "
                 "The hint shows the raw move count.",
                 hint_id="cr-kpi-top-hint"),
        kpi_card("Avg slots / move", "cr-kpi-avg",
                 "Average horizontal slot (bay) movement per completed move "
                 "across all cranes: bays travelled carrying the container "
                 "plus bays travelled empty from the previous move's end. "
                 "Bay 14 to bay 25 is 11 slots.",
                 hint_id="cr-kpi-avg-hint"),
        kpi_card("Automatic mode %", "cr-kpi-auto",
                 "Share of reported crane time in Automatic mode. "
                 "The rest is Remote (operator via camera) or Manual "
                 "(in the cab).",
                 hint="share of reported crane time"),
    ]),

    # Per-crane productivity table
    html.Div(className="card", children=[
        card_head("Per-crane productivity",
                  "moves, average duration, TEU handled per crane",
                  "Rail cranes serve trains, yard cranes serve the stacks. Avg min is the mean "
                  "duration of that crane's completed moves. Trains touched = "
                  "how many train visits each crane worked on.",
                  explain=dict(
                  shows=('Moves, average duration, TEU and train visits for each '
                         'crane.'),
                  infer=('A crane whose average is well above similar cranes is '
                         'slower or is given longer moves. Low move counts can mean '
                         'the crane was idle, in maintenance or assigned less work.'),
                  why=('It lets you compare like with like (rail with rail, yard '
                       'with yard) and pick which crane to open in the charts '
                       'below.'),
                  caveat=('Duration includes time waiting before assignment, so a '
                          "slow figure is not necessarily the crane's fault; check "
                          'the Moves cycle-time breakdown.'))),
        dash_table.DataTable(
            id="cr-table",
            columns=[
                {"name": "Crane", "id": "crane_id"},
                {"name": "Class", "id": "crane_class"},
                {"name": "Moves", "id": "moves", "type": "numeric"},
                {"name": "Avg min", "id": "avg_min"},
                {"name": "TEU", "id": "teu"},
                {"name": "Trains touched", "id": "trains", "type": "numeric"},
            ],
            data=[], page_size=12, sort_action="native",
            **TABLE_STYLE,
        ),
    ]),

    # Horizontal slot movement per crane
    html.Div(className="card", children=[
        card_head("Horizontal slot movement",
                  "average bays per completed move, per crane and fleet-wide",
                  explain=dict(
                      shows=("For each crane, the average number of bays (slots) it "
                             "moved per completed move: laden while carrying the "
                             "container, and empty while travelling from where its "
                             "previous move ended to where this one started. The "
                             "dashed line is the fleet average."),
                      infer=("A crane with high empty travel is being given work far "
                             "from where it finished; high laden travel means its moves "
                             "span long distances. Comparing cranes that share an area "
                             "shows whether work is allocated evenly."),
                      why=("Gantry travel is time. Reducing empty repositioning through "
                           "better job allocation shortens cycle times without changing "
                           "the cranes."),
                      caveat=("Railcar positions are placed on the bay axis "
                              "from the train's track geometry; rail crane travel is also shown in "
                              "metres. Only lifted containers count, and empty travel needs two "
                              "consecutive moves by the same crane."))),
        dcc.Graph(id="cr-slots", config={"displayModeBar": False}),
        dash_table.DataTable(
            id="cr-slots-table",
            columns=[
                {"name": "Crane", "id": "crane_id"},
                {"name": "Completed moves", "id": "moves", "type": "numeric"},
                {"name": "Moves with bays", "id": "moves_with_slots", "type": "numeric"},
                {"name": "Avg slots laden", "id": "avg_laden_slots", "type": "numeric"},
                {"name": "Avg slots empty", "id": "avg_reposition_slots", "type": "numeric"},
                {"name": "Avg slots total", "id": "avg_total_slots", "type": "numeric"},
                {"name": "Total slots", "id": "total_slots", "type": "numeric"},
                {"name": "Rail avg laden m", "id": "avg_laden_m", "type": "numeric"},
                {"name": "Rail avg empty m", "id": "avg_reposition_m", "type": "numeric"},
            ],
            data=[], sort_action="native", **{**TABLE_STYLE, "style_data_conditional": TABLE_STYLE["style_data_conditional"] + [
                {"if": {"filter_query": '{crane_id} = "All cranes"'},
                 "fontWeight": "700", "backgroundColor": "#EEF3F8"}]},
        ),
    ]),

    # Automation-mode timeline
    html.Div(className="card", children=[
        card_head("Automation mode timeline",
                  "Automatic / Remote / Manual per crane over time",
                  "From the mode each crane reports. A block "
                  "= the crane held that mode until the next transition. "
                  "Frequent Remote spans mean an operator was actively "
                  "supervising via camera.",
                  explain=dict(
                  shows=('When each crane was in Automatic, Remote or Manual mode, '
                         'from its mode reports.'),
                  infer=('Remote or Manual blocks mean an operator had to step in, '
                         'and frequent switching means the automation kept needing '
                         'help.'),
                  why=('Operator intervention costs time and staffing. Lining these '
                       'blocks up with slow hours shows whether interventions '
                       'caused lost productivity.'),
                  caveat=('A block lasts until the next logged mode change, so gaps '
                          'in the logs can make a mode look longer than it was.'))),
        dcc.Graph(id="cr-modes",
                  config={"displayModeBar": False}),
    ]),

    # Throughput drill-down chart
    html.Div(className="card", children=[
        card_head("Moves per crane, by hour",
                  "click any bar segment to see that crane's moves in that hour",
                  "Stacked hourly count of completed moves per crane. "
                  "Colour is consistent with the productivity table above.",
                  explain=dict(
                  shows=('Completed moves each hour, stacked by crane.'),
                  infer=('You can see which cranes carried the load in each hour and '
                         "when one crane dropped out or took over another's work."),
                  why=('It turns a terminal-wide dip into a specific crane and hour '
                       'you can investigate. Click a segment to see those moves.'),
                  caveat=('Compare cranes of the same class: rail and yard cranes do '
                          'different work.'))),
        dcc.Graph(id="cr-throughput",
                  config={"displayModeBar": False}),
    ]),

    # Drill-down detail
    html.Div(id="cr-detail-head", className="detail-head",
             children="Select a bar above to drill into the underlying moves."),
    html.Div(className="card table-card", children=[
        dash_table.DataTable(
            id="cr-detail-table",
            columns=[{"name": n, "id": i} for i, n in DETAIL_COLS],
            data=[], page_size=15, sort_action="native",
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


def _crane_productivity(mv):
    d = mv.dropna(subset=["crane_id"]).copy()
    if d.empty:
        return []
    d["completed_duration_minutes"] = d["duration_minutes"].where(d["is_completed"])
    grouped = d.groupby(["crane_id", "crane_class"]).agg(
        moves=("move_id", "count"),
        avg_min=("completed_duration_minutes", "mean"),
        teu=("teu", "sum"),
        trains=("train_visit_id", pd.Series.nunique),
    ).reset_index().sort_values("moves", ascending=False)
    rows = []
    for _, r in grouped.iterrows():
        rows.append({
            "crane_id": r["crane_id"],
            "crane_class": r["crane_class"] or "—",
            "moves": int(r["moves"]),
            "avg_min": f"{r['avg_min']:.1f}" if pd.notna(r["avg_min"]) else "—",
            "teu": f"{r['teu']:.1f}" if pd.notna(r["teu"]) else "—",
            "trains": int(r["trains"]),
        })
    return rows


def _slot_rows(summary):
    rows = summary.copy()
    for col in ("avg_laden_slots", "avg_reposition_slots", "avg_total_slots", "avg_laden_m", "avg_reposition_m"):
        rows[col] = rows[col].round(1)
    rows["total_slots"] = rows["total_slots"].round(0)
    rows = rows.astype(object).where(rows.notna(), None)
    return rows.to_dict("records")


def _build_slots(summary):
    per = summary[(summary["crane_id"] != "All cranes") & summary["avg_total_slots"].notna()]
    if per.empty:
        return _empty_fig("No completed moves with bay positions in range.")
    fig = go.Figure()
    fig.add_trace(go.Bar(x=per["crane_id"], y=per["avg_laden_slots"], name="Laden (carrying container)",
                         marker_color=ACCENT,
                         hovertemplate="<b>%{x}</b><br>laden %{y:.1f} slots<extra></extra>"))
    fig.add_trace(go.Bar(x=per["crane_id"], y=per["avg_reposition_slots"], name="Empty (repositioning)",
                         marker_color=ACCENT_SOFT,
                         hovertemplate="<b>%{x}</b><br>empty %{y:.1f} slots<extra></extra>"))
    fleet = summary.loc[summary["crane_id"] == "All cranes", "avg_total_slots"]
    if not fleet.empty and pd.notna(fleet.iloc[0]):
        fig.add_hline(y=fleet.iloc[0], line_dash="dash", line_color=INK_SOFT,
                      annotation_text=f"fleet avg {fleet.iloc[0]:.1f} slots/move",
                      annotation_position="top left", annotation_font_color=INK_SOFT,
                      annotation_font_size=11)
    fig.update_layout(barmode="stack", height=300, margin=dict(t=10, b=8, l=8, r=8),
                      yaxis_title="average slots per move", xaxis_title=None)
    return fig


def _mode_segments(time_range, crane_class):
    modes = data.load_crane_modes()
    if crane_class and crane_class != "All":
        modes = modes[modes["crane_class"] == crane_class]
    start, end = kpis.time_bounds(time_range)
    if start is None:
        start, end = data.data_window()
    return kpis.mode_segments(modes, start, end)


def _build_modes(segments):
    sdf = segments.rename(columns={"crane_id": "crane", "start_ts": "start", "end_ts": "end"})
    sdf = sdf[sdf["mode"].isin(MODE_COLORS)]
    if sdf.empty:
        return _empty_fig("No crane mode reports in this range.")
    fig = px.timeline(sdf, x_start="start", x_end="end", y="crane",
                       color="mode", color_discrete_map=MODE_COLORS)
    fig.update_yaxes(categoryorder="category ascending", title=None)
    fig.update_layout(height=max(220, 32 * sdf["crane"].nunique() + 80),
                       margin=dict(t=10, b=8, l=8, r=8),
                       legend_title_text=None)
    return fig


def _build_throughput(mv):
    d = mv.dropna(subset=["hour", "crane_id"]).copy()
    if d.empty:
        return _empty_fig("No hourly throughput to show.")
    cranes_sorted = sorted(d["crane_id"].dropna().unique())
    pivot = d.groupby(["hour", "crane_id"]).size().reset_index(name="moves")
    fig = go.Figure()
    for crane in cranes_sorted:
        sub = pivot[pivot["crane_id"] == crane]
        fig.add_trace(go.Bar(
            x=sub["hour"], y=sub["moves"], name=crane,
            marker_color=crane_color(crane, cranes_sorted),
            customdata=[crane] * len(sub),
            hovertemplate="<b>%{customdata}</b><br>%{x|%d %b %H:%M}"
                          "<br>%{y} moves<extra></extra>",
        ))
    fig.update_layout(barmode="stack", height=380,
                       margin=dict(t=10, b=8, l=8, r=8),
                       yaxis_title="moves", xaxis_title=None,
                       bargap=0.25)
    return fig


# ---- Callbacks ------------------------------------------------------------
def register_callbacks(app):
    @app.callback(
        Output("cr-kpi-active", "children"),
        Output("cr-kpi-top", "children"),
        Output("cr-kpi-top-hint", "children"),
        Output("cr-kpi-avg", "children"),
        Output("cr-kpi-avg-hint", "children"),
        Output("cr-kpi-auto", "children"),
        Output("cr-slots", "figure"),
        Output("cr-slots-table", "data"),
        Output("cr-table", "data"),
        Output("cr-modes", "figure"),
        Output("cr-throughput", "figure"),
        Input("time-range-store", "data"),
        Input("crane-class-store", "data"),
        Input("move-type-store", "data"),
    )
    def refresh(time_range, crane_class, move_types):
        mv = _filter_moves(data.load_moves(), time_range, crane_class,
                            move_types)
        active = mv["crane_id"].dropna().nunique()

        per_crane = mv.dropna(subset=["crane_id"]) \
                      .groupby("crane_id").size().sort_values(ascending=False)
        if not per_crane.empty:
            top = per_crane.index[0]
            top_val = int(per_crane.iloc[0])
            top_hint = f"{top_val} moves"
        else:
            top, top_hint = "—", ""

        slots = kpis.slot_summary(mv)
        fleet = slots[slots["crane_id"] == "All cranes"].iloc[0]
        avg_str = f"{fleet['avg_total_slots']:.1f}" if pd.notna(fleet["avg_total_slots"]) else "—"
        avg_hint = (f"{fleet['avg_laden_slots']:.1f} laden + {fleet['avg_reposition_slots']:.1f} empty"
                    if pd.notna(fleet["avg_total_slots"]) else "no bay positions in range")

        segments = _mode_segments(time_range, crane_class)
        seconds = (segments["end_ts"] - segments["start_ts"]).dt.total_seconds()
        auto_str = (f"{100 * seconds[segments['mode'] == 'Automatic'].sum() / seconds.sum():.0f}%"
                    if seconds.sum() else "—")

        return (str(active), top, top_hint, avg_str, avg_hint, auto_str,
                _build_slots(slots), _slot_rows(slots),
                _crane_productivity(mv),
                _build_modes(segments),
                _build_throughput(mv))

    @app.callback(
        Output("cr-detail-head", "children"),
        Output("cr-detail-table", "data"),
        Input("cr-throughput", "clickData"),
        State("time-range-store", "data"),
        State("crane-class-store", "data"),
        State("move-type-store", "data"),
    )
    def drill(click, time_range, crane_class, move_types):
        if not click or not click.get("points"):
            return no_update, no_update
        pt = click["points"][0]
        crane = pt.get("customdata")
        hour = pd.to_datetime(pt.get("x"))
        mv = _filter_moves(data.load_moves(), time_range, crane_class,
                            move_types)
        sub = mv[(mv["crane_id"] == crane) & (mv["hour"] == hour)]
        head = html.Div([
            html.Span(crane, className="dh-crane"),
            html.Span(f"{hour:%d %b · %H:%M}–"
                       f"{(hour + pd.Timedelta(hours=1)):%H:%M}",
                       className="dh-window"),
            html.Span(f"{len(sub)} moves", className="dh-count"),
        ])
        return head, _detail_rows(sub)
