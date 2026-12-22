"""Trains page: train waits, discharge and load timings.

Every timing comes from web.kpis.train_timings, built from the visit's own
linked moves. Milestones carry a basis (observed placement vs timetable ETA,
removal event vs last completion), and phases still in progress at the end of
the logs are shown as open instead of pretending the train has finished.

Drill-down: select a visit row, click a phase bar, or click a wait bar to
list the containers behind it.
"""
import numpy as np
import pandas as pd
import plotly.graph_objects as go
from dash import dash_table, dcc, html, Input, Output, State, no_update, ctx

from kpi_core import config
from kpi_core.evidence import FINISHED
from web import data, kpis
from web.kpis import filter_moves as _filter_moves
from web.theme import ACCENT, INK, INK_SOFT, TABLE_STYLE
from web.ui import kpi_card, card_head

PHASE_COLORS = {
    "Wait for work": "#8B9DAF",
    "Wait for crane": "#CE8B84",
    "Discharge": "#7FA8CC",
    "Between discharge and load": "#D0A29C",
    "Load": "#DCBE7F",
    "Wait to depart": "#92B593",
}
LD_COLORS = {"Discharged": "#7FA8CC", "Loaded": "#DCBE7F"}

VISIT_COLS = [
    ("train_visit_id", "Train"), ("track_id", "Track"), ("status", "Status"),
    ("eta", "ETA"), ("arrival", "Arrived"), ("late", "Late vs ETA"),
    ("wait_work", "Wait for work"), ("wait_crane", "Wait for crane"),
    ("discharge", "Discharged"), ("discharge_time", "Discharge time"),
    ("load", "Loaded"), ("load_time", "Load time"),
    ("departure", "Departed"), ("planned_departure", "Planned departure"), ("dwell", "Dwell"),
]

DETAIL_COLS = [
    ("move_id", "Move ID"), ("unit_no", "Container"),
    ("train_direction", "L/D"), ("crane_id", "Crane"),
    ("source_location", "From"), ("target_location", "To"),
    ("requested_ts", "Requested"), ("lifted_ts", "Lifted"),
    ("landed_ts", "Landed"), ("wait_min", "Wait for crane (min)"),
    ("handling_min", "Handling (min)"), ("offset_m", "Planned offset (m)"),
    ("excess_m", "Avoidable (m)"), ("status", "Status"),
]


def _fmt_ts(ts):
    return f"{pd.Timestamp(ts):%d %b %H:%M}" if pd.notna(ts) else "—"


layout = html.Div(className="page-trains", children=[
    html.Div(className="page-head", children=[
        html.H2("Trains"),
        html.Div("Train waits, discharge and load timings, and the containers behind them",
                 className="page-sub"),
    ]),

    html.Div(className="kpi-row kpi-row-4", children=[
        kpi_card("Train visits", "tr-kpi-visits",
                 "Train visits with linked moves in the selected range.",
                 hint_id="tr-kpi-visits-hint"),
        kpi_card("Discharged", "tr-kpi-discharged",
                 "Containers taken off trains: completed of requested. "
                 "Counts the moves inside the selected filters; the table below always "
                 "covers whole trains.",
                 hint_id="tr-kpi-discharged-hint"),
        kpi_card("Loaded", "tr-kpi-loaded",
                 "Containers placed onto trains: completed of requested, "
                 "inside the selected filters.",
                 hint_id="tr-kpi-loaded-hint"),
        kpi_card("Avg wait for crane", "tr-kpi-wait",
                 "Average minutes from a train container's move request until a "
                 "crane lifted it. Containers not yet lifted are counted in the "
                 "hint, not in the average.",
                 hint_id="tr-kpi-wait-hint"),
    ]),

    html.Div(className="card", children=[
        card_head("Train visits", "whole trains, also when the time filter cuts through one; "
                                  "select a row to list its containers",
                  explain=dict(
                      shows=("One row per train: when it arrived compared with its "
                             "timetable, how long it waited for work and for a crane, "
                             "how long discharge and load took, and when it left."),
                      infer=("A long wait for work means the railcars sat on the track "
                             "before any move was requested. A long wait for crane means "
                             "moves were requested but cranes were busy elsewhere. Long "
                             "discharge or load time with few containers means slow "
                             "handling."),
                      why=("It separates planning delay (late arrival, late requests) "
                           "from execution delay (cranes), which need different fixes."),
                      caveat=("Arrival is when the railcars were placed on the track; "
                              "if that message is missing the ETA is used and marked. "
                              "Open phases run to the end of the logs and are marked "
                              "'so far'."))),
        dash_table.DataTable(
            id="tr-visits-table",
            columns=[{"name": n, "id": i} for i, n in VISIT_COLS],
            data=[], row_selectable="single", selected_rows=[], page_size=10,
            sort_action="native",
            **{**TABLE_STYLE, "style_data_conditional": TABLE_STYLE["style_data_conditional"] + [
                {"if": {"filter_query": '{status} contains "Being worked"', "column_id": "status"},
                 "color": "#B45309", "fontWeight": "600"},
                {"if": {"state": "selected"}, "backgroundColor": "#EEF3F8",
                 "border": f"1px solid {ACCENT}"},
            ]},
        ),
    ]),

    html.Div(className="chart-row two-col-equal", children=[
        html.Div(className="card", children=[
            card_head("Turnaround timeline", "arrival → departure, by phase",
                      explain=dict(
                          shows=("Each train on a clock, from railcar placement to "
                                 "departure, split into waiting, discharge and load phases. "
                                 "Hatched bars are still in progress at the end of the logs."),
                          infer=("Grey and red segments are idle time on the track; blue "
                                 "and yellow are crane work. Overlapping trains compete for "
                                 "the same rail cranes."),
                          why=("It shows when in the shift the train time was lost, so it "
                               "can be matched against crane availability and other work."),
                          caveat="The vertical tick marks the train's planned departure.")),
            dcc.Graph(id="tr-gantt", config={"displayModeBar": False}),
        ]),
        html.Div(className="card", children=[
            card_head("Where the train time went", "minutes per phase — click to drill in",
                      explain=dict(
                          shows="The same phases as minutes, stacked per train.",
                          infer=("The longest segment is the biggest single contributor "
                                 "to the train's time in the terminal."),
                          why=("Phases that dominate on every train are systemic; one long "
                               "phase on one train is an incident. Click a segment to see "
                               "its containers."),
                          caveat="Open phases count only the time up to the end of the logs.")),
            dcc.Graph(id="tr-phases", config={"displayModeBar": False}),
        ]),
    ]),

    html.Div(className="chart-row two-col-equal", children=[
        html.Div(className="card", children=[
            card_head("Container wait for crane", "request → lift, per container — click a bar",
                      explain=dict(
                          shows=("How long each train container waited between its move "
                                 "request and the crane lifting it, split into discharge "
                                 "and load."),
                          infer=("A spread to the right means containers queue for cranes. "
                                 "If discharge waits are long but handling is quick, the "
                                 "cranes are the bottleneck, not the moves themselves."),
                          why=("Waiting containers keep the train on the track. This is the "
                               "part of train time that crane allocation can reduce."),
                          caveat=("Containers not lifted by the end of the logs have no wait "
                                  "yet and are listed as still waiting in the KPI above."))),
            dcc.Graph(id="tr-waits", config={"displayModeBar": False}),
        ]),
        html.Div(className="card", children=[
            card_head("Train work by crane", "average wait and handling per rail crane",
                      explain=dict(
                          shows=("For each crane that worked trains: average wait before it "
                                 "lifted a container, and average lift-to-landing handling time."),
                          infer=("A crane with long waits but short handling is being "
                                 "allocated late; long handling points at travel distance or "
                                 "slow execution."),
                          why="It shows whether train delay concentrates on particular cranes.",
                          caveat="Only containers the crane actually lifted are included.")),
            dcc.Graph(id="tr-cranes", config={"displayModeBar": False}),
        ]),
    ]),

    # Rail planning: rail crane travel between railcars and interchange
    html.Div(className="section-head", children=[
        html.H3("Rail planning"),
        html.Div("Gantry travel that slot planning and job order cost the rail cranes",
                 className="page-sub"),
    ]),
    html.Div(className="kpi-row kpi-row-4", children=[
        kpi_card("Planning score", "tr-kpi-plan",
                 "Share of train containers planned to an interchange bay within "
                 f"{config.PLACEMENT_TOLERANCE_BAYS:g} bay of the nearest possible bay to "
                 "their railcar slot. 100% = every container planned opposite its railcar. "
                 "Uses the plan, so it covers containers not yet moved.",
                 hint_id="tr-kpi-plan-hint"),
        kpi_card("Avoidable laden travel", "tr-kpi-excess",
                 "Average extra gantry travel per container that the planned interchange "
                 "bay adds, beyond the nearest possible bay.",
                 hint_id="tr-kpi-excess-hint"),
        kpi_card("Rail crane travel per move", "tr-kpi-gantry",
                 "Average gantry travel per train container the rail cranes actually moved: "
                 "carrying the container plus travelling empty from the previous one.",
                 hint_id="tr-kpi-gantry-hint"),
        kpi_card("Gantry efficiency", "tr-kpi-eff",
                 "Least possible travel for the containers the rail cranes moved (nearest bay, "
                 "one sweep along the train) divided by the travel they actually did. "
                 "100% = no avoidable travel from placement or sequence.",
                 hint_id="tr-kpi-eff-hint"),
    ]),
    html.Div(className="chart-row two-col-equal", children=[
        html.Div(className="card", children=[
            card_head("Planned slot vs railcar position", "each container — click a point",
                      explain=dict(
                          shows=("Each train container: where it sits along the train "
                                 "(across) against where its interchange slot is planned (up). "
                                 "The band is directly opposite, within the tolerance."),
                          infer=("Points on the band need almost no gantry travel. Points "
                                 "above or below it make the crane carry the container along "
                                 "the rail; the vertical distance is the extra travel."),
                          why=("Good rail planning keeps containers opposite their railcars "
                               "so rail cranes lift and lower instead of travelling. This shows "
                               "which containers the plan sent far away."),
                          caveat=("Bays can be full or reserved, so some offset may be "
                                  "forced by yard state the logs do not show. The "
                                  "bay spacing in config.py is a demo value; a real site needs "
                                  "surveyed values."))),
            dcc.Graph(id="tr-placement", config={"displayModeBar": False}),
        ]),
        html.Div(className="card", children=[
            card_head("Rail crane travel", "actual vs least possible, per rail crane",
                      explain=dict(
                          shows=("For each rail crane on each train: metres travelled "
                                 "carrying containers, metres travelled empty between them, "
                                 "and the least travel the same containers could have needed."),
                          infer=("The gap between the bar and the marker is avoidable travel. "
                                 "A large empty part means the crane zig-zagged along the "
                                 "train instead of working in one direction."),
                          why=("Gantry travel is time and energy. It separates poor slot "
                               "planning (laden) from poor job sequencing (empty)."),
                          caveat=("Only containers the crane has lifted count, and empty travel "
                                  "needs at least two of them on the same train."))),
            dcc.Graph(id="tr-gantry", config={"displayModeBar": False}),
        ]),
    ]),

    html.Div(id="tr-detail-head", className="detail-head",
             children="Select a train, phase or wait bar above to list containers."),
    html.Div(className="card table-card", children=[
        dash_table.DataTable(
            id="tr-detail-table",
            columns=[{"name": n, "id": i} for i, n in DETAIL_COLS],
            data=[], page_size=15, sort_action="native", **TABLE_STYLE,
        ),
    ]),
])


# ---- Builders -------------------------------------------------------------------
def _empty_fig(text, height=300):
    fig = go.Figure()
    fig.add_annotation(text=text, showarrow=False, font=dict(color=INK_SOFT))
    fig.update_layout(height=height, margin=dict(t=10, b=8, l=8, r=8),
                      xaxis=dict(visible=False), yaxis=dict(visible=False))
    return fig


def _log_end():
    return data.load_moves()["reference_ts"].max()


def _visits_in_scope(moves):
    tv = data.load_train_visits()
    if tv.empty:
        return tv
    return tv[tv["train_visit_id"].isin(set(moves["train_visit_id"].dropna()))]


def _whole_visits(moves):
    """Every move of the trains that appear in the filtered moves. The filters
    choose which trains are shown; they must not cut a train's timings short."""
    everything = data.load_moves()
    return everything[everything["train_visit_id"].isin(set(moves["train_visit_id"].dropna()))]


def _timings(moves):
    return kpis.train_timings(_visits_in_scope(moves), _whole_visits(moves), log_end=_log_end())


def _visit_rows(timings):
    rows = []
    for _, t in timings.iterrows():
        so_far = " so far"
        arrival = _fmt_ts(t["arrival"])
        if t["arrival_basis"] and t["arrival_basis"] != "Railcars placed on track":
            arrival += " (ETA)"
        rows.append({
            "train_visit_id": t["train_visit_id"],
            "track_id": t["track_id"] or "—",
            "status": "Being worked" if t["still_worked"] else ("Departed" if pd.notna(t["departure"]) else "—"),
            "eta": _fmt_ts(t["eta"]),
            "arrival": arrival,
            "late": kpis.fmt_minutes(t["eta_delay_minutes"]),
            "wait_work": kpis.fmt_minutes(t["Wait for work"]),
            "wait_crane": kpis.fmt_minutes(t["Wait for crane"]),
            "discharge": f"{t['discharge_completed']} of {t['discharge_moves']}",
            "discharge_time": kpis.fmt_minutes(t["Discharge"]) + (so_far if t["discharge_open"] and pd.notna(t["Discharge"]) else ""),
            "load": f"{t['load_completed']} of {t['load_moves']}",
            "load_time": kpis.fmt_minutes(t["Load"]) + (so_far if t["load_open"] and pd.notna(t["Load"]) else ""),
            "departure": _fmt_ts(t["departure"]),
            "planned_departure": _fmt_ts(t["planned_departure"]),
            "dwell": kpis.fmt_minutes(t["dwell_minutes"]) + (so_far if t["still_worked"] and pd.notna(t["dwell_minutes"]) else ""),
        })
    return rows


def _phase_bounds(t):
    """(start, end) of each phase of one visit."""
    return {
        "Wait for work": (t["arrival"], t["first_request"]),
        "Wait for crane": (t["first_request"], t["first_lift"]),
        "Discharge": (t["discharge_start"], t["discharge_end"]),
        "Between discharge and load": (pd.NaT if t["discharge_open"] else t["discharge_end"], t["load_start"]),
        "Load": (t["load_start"], t["load_end"]),
        "Wait to depart": (t["work_end"], t["departure"]),
    }


def _open_phase(t, phase):
    return ((phase == "Discharge" and t["discharge_open"])
            or (phase == "Load" and t["load_open"]))


def _build_gantt(timings):
    fig = go.Figure()
    shown = set()
    for _, t in timings.iterrows():
        for phase, (start, end) in _phase_bounds(t).items():
            if pd.isna(start) or pd.isna(end) or end <= start:
                continue
            is_open = _open_phase(t, phase)
            fig.add_trace(go.Bar(
                base=[start], x=[(end - start).total_seconds() * 1000], y=[t["train_visit_id"]],
                orientation="h", name=phase, legendgroup=phase, showlegend=phase not in shown,
                marker=dict(color=PHASE_COLORS[phase],
                            pattern=dict(shape="/" if is_open else "", fgcolor="white")),
                customdata=[f"{t['train_visit_id']}|{phase}"],
                hovertemplate=(f"<b>{phase}</b>{' (in progress)' if is_open else ''}<br>"
                               f"{_fmt_ts(start)} → {_fmt_ts(end)}<br>"
                               f"{kpis.fmt_minutes((end - start).total_seconds() / 60)}<extra></extra>"),
            ))
            shown.add(phase)
        if pd.notna(t["planned_departure"]):
            fig.add_trace(go.Scatter(
                x=[t["planned_departure"]], y=[t["train_visit_id"]], mode="markers",
                marker=dict(symbol="line-ns-open", size=22, color=INK, line=dict(width=2)),
                name="Planned departure", showlegend="plan" not in shown,
                hovertemplate=f"Planned departure {_fmt_ts(t['planned_departure'])}<extra></extra>"))
            shown.add("plan")
    if not fig.data:
        return _empty_fig("No train phases in the selected range.")
    fig.update_layout(barmode="overlay", height=max(240, 70 * len(timings) + 120),
                      margin=dict(t=10, b=8, l=8, r=8), xaxis=dict(type="date"),
                      yaxis_title=None)
    return fig


def _build_phases(timings):
    if timings.empty:
        return _empty_fig("No train phases in the selected range.")
    fig = go.Figure()
    for phase in kpis.TRAIN_PHASES:
        vals = timings[phase]
        if vals.fillna(0).sum() == 0:
            continue
        fig.add_trace(go.Bar(
            y=timings["train_visit_id"], x=vals.fillna(0), name=phase, orientation="h",
            marker_color=PHASE_COLORS[phase],
            customdata=[f"{vid}|{phase}" for vid in timings["train_visit_id"]],
            hovertemplate=f"<b>{phase}</b><br>%{{y}}<br>%{{x:.0f}} min<extra></extra>"))
    if not fig.data:
        return _empty_fig("No completed phase durations yet.")
    fig.update_layout(barmode="stack", height=max(240, 60 * len(timings) + 120),
                      margin=dict(t=10, b=8, l=8, r=8), xaxis_title="minutes", yaxis_title=None)
    return fig


def _build_waits(train_moves):
    waits = train_moves.dropna(subset=["wait_minutes"])
    if waits.empty:
        return _empty_fig("No lifted train containers in range.")
    fig = go.Figure()
    for ld in ("Discharged", "Loaded"):
        sub = waits[waits["train_direction"] == ld]
        if sub.empty:
            continue
        fig.add_trace(go.Histogram(
            x=sub["wait_minutes"], name=ld, marker_color=LD_COLORS[ld],
            xbins=dict(size=1),
            hovertemplate=f"<b>{ld}</b><br>%{{x}} min<br>%{{y}} containers<extra></extra>"))
    avg = waits["wait_minutes"].mean()
    fig.add_vline(x=avg, line_dash="dash", line_color=INK_SOFT,
                  annotation_text=f"avg {avg:.1f} min", annotation_font_color=INK_SOFT,
                  annotation_font_size=11)
    fig.update_layout(barmode="stack", height=300, margin=dict(t=10, b=8, l=8, r=8),
                      xaxis_title="minutes waiting for a crane", yaxis_title="containers")
    return fig


def _build_cranes(train_moves):
    lifted = train_moves.dropna(subset=["crane_id", "lifted_ts"])
    if lifted.empty:
        return _empty_fig("No crane has lifted a train container in range.")
    per = (lifted.groupby("crane_id")
           .agg(wait=("wait_minutes", "mean"),
                handling=("handling_minutes", "mean"),
                containers=("move_id", "count"))
           .reset_index().sort_values("crane_id"))
    fig = go.Figure()
    fig.add_trace(go.Bar(x=per["crane_id"], y=per["wait"], name="Wait for crane",
                         marker_color=PHASE_COLORS["Wait for crane"], customdata=per["containers"],
                         hovertemplate="<b>%{x}</b><br>wait %{y:.1f} min<br>%{customdata} containers<extra></extra>"))
    fig.add_trace(go.Bar(x=per["crane_id"], y=per["handling"], name="Handling (lift → landing)",
                         marker_color=PHASE_COLORS["Discharge"], customdata=per["containers"],
                         hovertemplate="<b>%{x}</b><br>handling %{y:.1f} min<br>%{customdata} containers<extra></extra>"))
    fig.update_layout(barmode="group", height=300, margin=dict(t=10, b=8, l=8, r=8),
                      yaxis_title="average minutes", xaxis_title=None)
    return fig


def _build_placement(placement):
    if placement.empty:
        return _empty_fig("No train containers with railcar and interchange positions in range.")
    tol = config.PLACEMENT_TOLERANCE_BAYS * config.RAIL_BAY_PITCH_MM / 1000.0
    lo = min(placement["railcar_m"].min(), placement["interchange_m"].min())
    hi = max(placement["railcar_m"].max(), placement["interchange_m"].max())
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=[lo, hi, hi, lo], y=[lo - tol, hi - tol, hi + tol, lo + tol],
                             mode="lines", fill="toself", fillcolor="rgba(146,181,147,0.18)",
                             line=dict(width=0), hoverinfo="skip", name="Opposite (±tolerance)"))
    for placed, name, color in ((True, "Well placed", "#4E9E77"), (False, "Extra travel", "#CE8B84")):
        sub = placement[placement["well_placed"] == placed]
        if sub.empty:
            continue
        fig.add_trace(go.Scatter(
            x=sub["railcar_m"], y=sub["interchange_m"], mode="markers", name=name,
            marker=dict(color=color, size=9, line=dict(width=1, color="white")),
            customdata=sub["move_id"],
            text=[f"{r.unit_no}<br>{r.railcar_location} → {r.interchange_location}"
                  f"<br>offset {r.offset_m:.1f} m · avoidable {r.excess_m:.1f} m"
                  f"<br>{r.crane_id or 'not assigned'} · {r.status}"
                  for r in sub.itertuples()],
            hovertemplate="%{text}<extra></extra>"))
    fig.update_layout(height=340, margin=dict(t=10, b=8, l=8, r=8),
                      xaxis_title="railcar slot along the track (m)",
                      yaxis_title="planned interchange slot (m)")
    return fig


def _build_gantry(efficiency):
    if efficiency.empty:
        return _empty_fig("No train containers lifted by a rail crane in range.")
    eff = efficiency.sort_values(["crane_id", "train_visit_id"])
    label = eff["crane_id"] + (" · " + eff["train_visit_id"] if eff["train_visit_id"].nunique() > 1 else "")
    fig = go.Figure()
    fig.add_trace(go.Bar(x=label, y=eff["laden_m"], name="Laden (carrying)", marker_color=ACCENT,
                         hovertemplate="<b>%{x}</b><br>laden %{y:.0f} m<extra></extra>"))
    fig.add_trace(go.Bar(x=label, y=eff["empty_m"], name="Empty (between moves)", marker_color="#9CC0DD",
                         hovertemplate="<b>%{x}</b><br>empty %{y:.0f} m<extra></extra>"))
    fig.add_trace(go.Scatter(
        x=label, y=eff["ideal_m"], mode="markers", name="Least possible",
        marker=dict(symbol="line-ew-open", size=34, color=INK, line=dict(width=3)),
        customdata=np.stack([eff["moves"], eff["efficiency"], eff["avoidable_m"]], axis=-1),
        hovertemplate=("<b>%{x}</b><br>least possible %{y:.0f} m<br>%{customdata[0]} containers"
                       "<br>efficiency %{customdata[1]:.0f}% · avoidable %{customdata[2]:.0f} m"
                       "<extra></extra>")))
    fig.update_layout(barmode="stack", height=340, margin=dict(t=10, b=8, l=8, r=8),
                      yaxis_title="gantry travel (m)", xaxis_title=None)
    return fig


def _detail_rows(moves_df):
    if moves_df.empty:
        return []
    df = moves_df.copy()
    df["wait_min"] = df["wait_minutes"].round(1)
    df["handling_min"] = df["handling_minutes"].round(1)
    placement = kpis.rail_placement(moves_df).set_index("move_id")
    df["offset_m"] = df["move_id"].map(placement["offset_m"]).round(1)
    df["excess_m"] = df["move_id"].map(placement["excess_m"]).round(1)
    for c in ("requested_ts", "lifted_ts", "landed_ts"):
        df[c] = pd.to_datetime(df[c], errors="coerce").dt.strftime("%H:%M:%S")
    df = df.replace({np.nan: None})
    return df[[c for c, _ in DETAIL_COLS]].to_dict("records")


def _detail_head(title, scope, n):
    return html.Div([html.Span(title, className="dh-crane"),
                     html.Span(scope, className="dh-window"),
                     html.Span(f"{n} containers", className="dh-count")])


def _pct(value):
    return f"{value:.0f}%" if pd.notna(value) else "—"


def _metres(value):
    return f"{value:.1f} m" if pd.notna(value) else "—"


def _rail_planning_outputs(moves):
    placement = kpis.rail_placement(moves)
    efficiency = kpis.rail_gantry_efficiency(moves)
    s = kpis.rail_planning_summary(moves)
    well = int(placement["well_placed"].sum())
    return (
        _pct(s["placement_score"]), f"{well} of {s['planned_moves']} containers well placed",
        _metres(s["avg_excess_m"]), f"{s['total_excess_m']:.0f} m across the plan",
        _metres(s["avg_gantry_m_per_move"]), f"{s['executed_moves']} containers lifted by rail cranes",
        _pct(s["gantry_efficiency"]), f"{s['avoidable_m']:.0f} m avoidable",
        _build_placement(placement), _build_gantry(efficiency),
    )


# ---- Callbacks --------------------------------------------------------------------
def register_callbacks(app):
    @app.callback(
        Output("tr-kpi-visits", "children"), Output("tr-kpi-visits-hint", "children"),
        Output("tr-kpi-discharged", "children"), Output("tr-kpi-discharged-hint", "children"),
        Output("tr-kpi-loaded", "children"), Output("tr-kpi-loaded-hint", "children"),
        Output("tr-kpi-wait", "children"), Output("tr-kpi-wait-hint", "children"),
        Output("tr-visits-table", "data"),
        Output("tr-gantt", "figure"), Output("tr-phases", "figure"),
        Output("tr-waits", "figure"), Output("tr-cranes", "figure"),
        Output("tr-kpi-plan", "children"), Output("tr-kpi-plan-hint", "children"),
        Output("tr-kpi-excess", "children"), Output("tr-kpi-excess-hint", "children"),
        Output("tr-kpi-gantry", "children"), Output("tr-kpi-gantry-hint", "children"),
        Output("tr-kpi-eff", "children"), Output("tr-kpi-eff-hint", "children"),
        Output("tr-placement", "figure"), Output("tr-gantry", "figure"),
        Input("time-range-store", "data"),
        Input("crane-class-store", "data"),
        Input("move-type-store", "data"),
    )
    def refresh_trains(time_range, crane_class, move_types):
        moves = _filter_moves(data.load_moves(), time_range, crane_class, move_types)
        timings = _timings(moves)
        train_moves = kpis.train_move_waits(moves)

        disc = train_moves[train_moves["train_direction"] == "Discharged"]
        load = train_moves[train_moves["train_direction"] == "Loaded"]
        waiting = int((train_moves["lifted_ts"].isna() & ~train_moves["status"].isin(FINISHED)).sum())
        avg_wait = train_moves["wait_minutes"].mean()
        worked = int(timings["still_worked"].sum()) if not timings.empty else 0
        departed = int(timings["departure"].notna().sum()) if not timings.empty else 0

        if timings.empty:
            gantt = phases = _empty_fig("No train visits in the selected range.")
        else:
            gantt, phases = _build_gantt(timings), _build_phases(timings)

        return (
            f"{len(timings)}", f"{departed} departed, {worked} being worked",
            f"{int(disc['is_completed'].sum())} / {len(disc)}",
            f"{disc.loc[disc['is_completed'], 'teu'].sum():.0f} TEU completed",
            f"{int(load['is_completed'].sum())} / {len(load)}",
            f"{load.loc[load['is_completed'], 'teu'].sum():.0f} TEU completed",
            kpis.fmt_minutes(avg_wait),
            f"{waiting} containers not lifted yet",
            _visit_rows(timings),
            gantt, phases, _build_waits(train_moves), _build_cranes(train_moves),
            *_rail_planning_outputs(moves),
        )

    @app.callback(
        Output("tr-detail-head", "children"),
        Output("tr-detail-table", "data"),
        Input("tr-visits-table", "selected_rows"),
        Input("tr-phases", "clickData"),
        Input("tr-gantt", "clickData"),
        Input("tr-waits", "clickData"),
        Input("tr-placement", "clickData"),
        State("tr-visits-table", "data"),
        State("time-range-store", "data"),
        State("crane-class-store", "data"),
        State("move-type-store", "data"),
    )
    def drill_in(selected_rows, phase_click, gantt_click, wait_click, placement_click, table_rows,
                 time_range, crane_class, move_types):
        trigger = ctx.triggered_id
        moves = _filter_moves(data.load_moves(), time_range, crane_class, move_types)
        train_moves = kpis.train_move_waits(moves)
        if trigger in ("tr-phases", "tr-gantt", "tr-visits-table"):
            train_moves = kpis.train_move_waits(_whole_visits(moves))   # as in the table and bars

        if trigger in ("tr-phases", "tr-gantt"):
            click = phase_click if trigger == "tr-phases" else gantt_click
            cd = (click or {}).get("points", [{}])[0].get("customdata")
            if not (isinstance(cd, str) and "|" in cd):
                return no_update, no_update
            vid, phase = cd.split("|", 1)
            sub = train_moves[train_moves["train_visit_id"] == vid]
            if phase in ("Discharge", "Wait for crane"):
                sub = sub[sub["train_direction"] == "Discharged"] if phase == "Discharge" else sub
            elif phase in ("Load", "Between discharge and load", "Wait to depart"):
                sub = sub[sub["train_direction"] == "Loaded"] if phase == "Load" else sub
            return _detail_head(vid, phase, len(sub)), _detail_rows(sub)

        if trigger == "tr-placement" and placement_click and placement_click.get("points"):
            mid = placement_click["points"][0].get("customdata")
            if mid is None:
                return no_update, no_update
            sub = train_moves[train_moves["move_id"] == mid]
            return _detail_head("Rail planning", "selected container", len(sub)), _detail_rows(sub)

        if trigger == "tr-waits" and wait_click and wait_click.get("points"):
            point = wait_click["points"][0]
            waits = train_moves.dropna(subset=["wait_minutes"])
            traces = [ld for ld in ("Discharged", "Loaded")
                      if (waits["train_direction"] == ld).any()]
            curve = point.get("curveNumber", 0)
            if curve >= len(traces):
                return no_update, no_update
            ld = traces[curve]
            sub = waits[waits["train_direction"] == ld].iloc[point.get("pointNumbers", [])]
            return (_detail_head(ld, f"waited about {point.get('x')} min for a crane", len(sub)),
                    _detail_rows(sub))

        if trigger == "tr-visits-table" and selected_rows:
            idx = selected_rows[0]
            if 0 <= idx < len(table_rows):
                vid = table_rows[idx]["train_visit_id"]
                sub = train_moves[train_moves["train_visit_id"] == vid]
                return _detail_head(vid, "all containers", len(sub)), _detail_rows(sub)

        return no_update, no_update
