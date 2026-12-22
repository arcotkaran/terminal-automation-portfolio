"""Overview page: the selected period at a glance."""
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from dash import dcc, html, Input, Output

from web import data, kpis
from web.theme import ACCENT, ACCENT_SOFT, CATEGORY_COLORS, INK_SOFT, MOVE_TYPE_COLORS
from web.ui import kpi_card, card_head


layout = html.Div(className="page-overview", children=[
    html.Div(className="page-head", children=[
        html.H2("Overview"),
        html.Div(
            "The selected period at a glance",
            className="page-sub"),
    ]),

    # KPI row — 8 headline numbers
    html.Div(className="kpi-row kpi-row-8", children=[
        kpi_card("Total moves", "kpi-total-moves",
                 "Every move recorded in the selected time range, regardless "
                 "of status."),
        kpi_card("Completed", "kpi-completed",
                 "Moves that reached the state Completed. The hint below "
                 "shows the completion rate.",
                 hint_id="kpi-completed-hint"),
        kpi_card("GMPH", "kpi-gmph",
                 "Gross moves per hour = completed moves ÷ hours in the selected window. "
                 "The terminal-wide productivity headline number."),
        kpi_card("Trains active", "kpi-trains-active",
                 "Train visits whose arrival–departure span overlaps the "
                 "selected range. Missing departure = still active."),
        kpi_card("Avg move duration", "kpi-avg-dur",
                 "Mean of overall move duration (request → completion) across "
                 "moves that reached completion."),
        kpi_card("Total TEU", "kpi-total-teu",
                 "Sum of the TEU value across all moves in range. TEU is "
                 "derived from the unit's size code (20ft = 1, 40ft and 45ft = 2)."),
        kpi_card("Cancel rate", "kpi-cancel-rate",
                 "Cancelled or rejected moves as a share of total moves. "
                 "Lower is better.",
                 hint_id="kpi-cancel-hint"),
        kpi_card("Rehandle rate", "kpi-rehandle-rate",
                 "Units found standing on top of a requested unit, per 100 "
                 "moves. Each one costs an extra move. Lower is better.",
                 hint_id="kpi-rehandle-hint"),
    ]),

    # Two-up chart row
    html.Div(className="chart-row two-col", children=[
        html.Div(className="card", children=[
            card_head("Moves per hour",
                      "hourly completions, with the range average marked",
                      "Bar shows completed moves in each hour of the day. "
                      "The dashed line marks the mean across the whole "
                      "selected window.",
                      explain=dict(
                      shows=('Completed moves counted in each hour of the selected '
                             'window, with the window average as a dashed line.'),
                      infer=('Hours well above the line are peaks the cranes absorbed; '
                             'hours well below point to slowdowns, shift changes, '
                             'stoppages or simply little work being requested.'),
                      why=('It is the quickest way to see when the terminal was '
                           'productive and which hours to open in Moves or Cranes to '
                           'find out why.'),
                      caveat=('A low bar alone does not mean a crane problem. Check '
                              'whether requests were waiting (Moves cycle time) before '
                              'concluding execution was slow.'))),
            dcc.Graph(id="ov-throughput",
                      config={"displayModeBar": False}),
        ]),
        html.Div(className="card", children=[
            card_head("Move type mix",
                      "share of moves by type (Housekeeping / Productive / …)",
                      "The type comes from the move order. Unknown = the order "
                      "is not in the logs.",
                      explain=dict(
                      shows=('The share of moves by move type, as given in the move '
                             'order.'),
                      infer=('A large housekeeping or rehandle share means crane time '
                             'went into repositioning rather than serving trains, '
                             'trucks or the warehouse.'),
                      why=('Throughput numbers only mean something alongside what the '
                           'work was. The same move count is a very different day if '
                           'half of it is housekeeping.'),
                      caveat=('Unknown means the request was not in the captured logs, '
                              'usually because the move started before the window.'))),
            dcc.Graph(id="ov-mix",
                      config={"displayModeBar": False}),
        ]),
    ]),

    # Status + category strip
    html.Div(className="chart-row two-col-equal", children=[
        html.Div(className="card", children=[
            card_head("Move status",
                      "lifecycle state distribution",
                      "Completed = finished normally. Queued and Assigned = still "
                      "open when the logs end. Cancelled and Rejected = called off.",
                      explain=dict(
                      shows=('How many moves ended in each lifecycle state within the '
                             'selected window.'),
                      infer=('Some Queued or Assigned moves at the end of the window '
                             'are normal work in progress; cancelled or rejected '
                             'moves point to rework or disruption.'),
                      why=('It tells you how much of the requested work actually '
                           'finished, and is the first check before trusting duration '
                           'or throughput averages.'),
                      caveat=('Only Completed moves feed the duration and throughput '
                              'KPIs.'))),
            dcc.Graph(id="ov-status",
                      config={"displayModeBar": False}),
        ]),
        html.Div(className="card", children=[
            card_head("Operational categories",
                      "how the work splits by function",
                      "Train Discharge / Load = rail moves. Truck = road moves. "
                      "Yard = housekeeping, rehandles and clearing of the "
                      "interchange. Other = no category could be derived.",
                      explain=dict(
                      shows=('Moves split by function: train discharge and load, '
                             'truck, warehouse, yard moves and Other.'),
                      infer=('The balance shows where crane capacity went: rail '
                             'service versus road, warehouse or yard reorganisation.'),
                      why=('It links the crane workload to terminal operations, such '
                           'as whether a train service was competing with truck or '
                           'housekeeping work.'),
                      caveat=('Other is work that could not be assigned to a category '
                              'from the logged locations and status. A large Other '
                              'share is a data-linking question to investigate.'))),
            dcc.Graph(id="ov-category",
                      config={"displayModeBar": False}),
        ]),
    ]),
])


# ---- Helpers --------------------------------------------------------------
def _empty(text):
    fig = go.Figure()
    fig.add_annotation(text=text, showarrow=False, font=dict(color=INK_SOFT))
    fig.update_layout(height=300, margin=dict(t=10, b=8, l=8, r=8),
                      xaxis=dict(visible=False), yaxis=dict(visible=False))
    return fig


# ---- Builders (shared with the exported report) -----------------------------
def build(m, tv, rh, start, end):
    """Every Overview value and figure for an already-filtered move set.

    Returns (kpis, figures): kpis is a list of (label, value, hint) in card
    order; figures is {graph id: figure}."""

    # ---- KPIs ------------------------------------------------------
    n = len(m)
    completed_mask = m["is_completed"]
    n_completed = int(completed_mask.sum())
    completion_pct = (n_completed / n * 100) if n else 0
    completed_hint = f"{completion_pct:.0f}% completion rate"

    # GMPH: completed moves per hour of the selected window
    rate = kpis.gmph(m, start, end)
    gmph = f"{rate:.1f}" if pd.notna(rate) else "—"

    # Trains active
    if not tv.empty and start is not None and end is not None:
        arr = pd.to_datetime(tv.get("arrival_ts"), errors="coerce")
        arr = arr.fillna(pd.to_datetime(tv.get("eta"), errors="coerce"))
        arr = arr.fillna(pd.to_datetime(tv.get("announced_ts"),
                                        errors="coerce"))
        dep = pd.to_datetime(tv.get("departure_ts"), errors="coerce")
        overlap = (arr <= end) & (dep.fillna(pd.Timestamp.max) >= start)
        trains_active = f"{int(overlap.sum())}"
    else:
        trains_active = f"{len(tv)}"

    avg = kpis.avg_duration_minutes(m)
    avg_dur = f"{avg:.1f} min" if pd.notna(avg) else "—"

    teu = m.get("teu", pd.Series(dtype=float)).sum()
    total_teu = f"{teu:,.0f}" if pd.notna(teu) and teu > 0 else "—"

    # Cancel / rejected rate
    adverse_mask = m["status"].str.upper().isin(
        ["CANCELLED", "REJECTED"])
    n_adverse = int(adverse_mask.sum())
    cancel_rate = (n_adverse / n * 100) if n else 0
    cancel_hint = f"{n_adverse} cancelled/rejected"

    # Rehandle rate
    rh_n = 0
    if not rh.empty:
        r = rh.copy()
        if start is not None and end is not None:
            r = r[pd.to_datetime(r["event_ts"], errors="coerce")
                   .between(start, end)]
        rh_n = int(r["move_id"].isin(m["move_id"]).sum())
    rehandle_per_100 = (rh_n / n * 100) if n else 0
    rehandle_rate = f"{rehandle_per_100:.1f}"
    rehandle_hint = f"{rh_n} blocking units"

    # ---- Charts ----------------------------------------------------
    # Throughput
    mph = (m.dropna(subset=["completed_ts"])
            .set_index("completed_ts").resample("h").size()
            .reset_index(name="moves"))
    if mph.empty:
        thr = _empty("No completed moves in range")
    else:
        thr = go.Figure()
        thr.add_trace(go.Bar(
            x=mph["completed_ts"], y=mph["moves"],
            marker_color=ACCENT, name="Moves",
            hovertemplate="<b>%{x|%d %b %H:%M}</b>"
                          "<br>%{y} moves<extra></extra>",
        ))
        # Reference line at the mean
        mean = mph["moves"].mean()
        thr.add_hline(y=mean, line_dash="dash", line_color=INK_SOFT,
                      annotation_text=f"avg {mean:.1f}/h",
                      annotation_position="top right",
                      annotation_bgcolor="rgba(255,255,255,0.8)",
                      annotation_font_color=INK_SOFT,
                      annotation_font_size=11)
        thr.update_layout(height=310, showlegend=False,
                          margin=dict(t=10, b=8, l=8, r=8),
                          xaxis_title=None, yaxis_title="moves",
                          bargap=0.25)

    # Move type mix
    mix_df = m.copy()
    mix_df["move_type"] = mix_df["move_type"].fillna("Unknown")
    if mix_df.empty:
        mix = _empty("No moves in range")
    else:
        mix = px.pie(mix_df, names="move_type", hole=0.55,
                      color="move_type",
                      color_discrete_map=MOVE_TYPE_COLORS)
        mix.update_traces(textposition="inside",
                           textinfo="percent+label",
                           showlegend=False,
                           hovertemplate="<b>%{label}</b>"
                                          "<br>%{value} moves"
                                          "<br>%{percent}<extra></extra>")
    mix.update_layout(height=310, margin=dict(t=10, b=10, l=8, r=8))

    # Status distribution (bar, ordered by count)
    if m.empty:
        status_fig = _empty("No moves in range")
    else:
        st = (m["status"].fillna("(unknown)")
                .value_counts().reset_index())
        st.columns = ["status", "count"]
        # Colour by "family": completed=green, in-flight=blue, adverse=red
        def _sc(s):
            u = str(s).upper()
            if u == "COMPLETED": return "#92B593"
            if u in ("QUEUED", "ASSIGNED"):
                return ACCENT_SOFT
            if u in ("CANCELLED", "REJECTED"):
                return "#CE8B84"
            return "#C4CBD4"
        st["color"] = st["status"].map(_sc)
        status_fig = go.Figure()
        status_fig.add_trace(go.Bar(
            x=st["status"], y=st["count"],
            marker_color=st["color"], text=st["count"],
            textposition="outside",
            hovertemplate="<b>%{x}</b><br>%{y} moves<extra></extra>",
        ))
        status_fig.update_layout(height=310, showlegend=False,
                                  margin=dict(t=10, b=8, l=8, r=8),
                                  yaxis_title="moves",
                                  yaxis_range=[0, st["count"].max() * 1.12],
                                  xaxis_title=None,
                                  bargap=0.35)

    # Categories
    if m.empty:
        cat_fig = _empty("No moves in range")
    else:
        cats = m.copy()
        counts = cats["category"].value_counts().reset_index()
        counts.columns = ["category", "count"]
        counts["color"] = counts["category"].map(
            lambda c: CATEGORY_COLORS.get(c, "#C4CBD4"))
        cat_fig = go.Figure()
        cat_fig.add_trace(go.Bar(
            x=counts["count"], y=counts["category"],
            orientation="h", marker_color=counts["color"],
            text=counts["count"], textposition="outside",
            hovertemplate="<b>%{y}</b>"
                          "<br>%{x} moves<extra></extra>",
        ))
        cat_fig.update_layout(height=310, showlegend=False,
                               margin=dict(t=10, b=8, l=8, r=8),
                               xaxis_title="moves", yaxis_title=None,
                               bargap=0.35)

    return (
        [("Total moves", f"{n:,}", ""),
         ("Completed", f"{n_completed:,}", completed_hint),
         ("GMPH", gmph, "completed moves per hour"),
         ("Trains active", trains_active, ""),
         ("Avg move duration", avg_dur, "request to completion"),
         ("Total TEU", total_teu, ""),
         ("Cancel rate", f"{cancel_rate:.1f}%", cancel_hint),
         ("Rehandle rate", rehandle_rate, rehandle_hint)],
        {"ov-throughput": thr, "ov-mix": mix, "ov-status": status_fig,
         "ov-category": cat_fig},
    )


# ---- Callbacks ------------------------------------------------------------
def register_callbacks(app):
    @app.callback(
        Output("kpi-total-moves", "children"),
        Output("kpi-completed", "children"),
        Output("kpi-completed-hint", "children"),
        Output("kpi-gmph", "children"),
        Output("kpi-trains-active", "children"),
        Output("kpi-avg-dur", "children"),
        Output("kpi-total-teu", "children"),
        Output("kpi-cancel-rate", "children"),
        Output("kpi-cancel-hint", "children"),
        Output("kpi-rehandle-rate", "children"),
        Output("kpi-rehandle-hint", "children"),
        Output("ov-throughput", "figure"),
        Output("ov-mix", "figure"),
        Output("ov-status", "figure"),
        Output("ov-category", "figure"),
        Input("time-range-store", "data"),
        Input("crane-class-store", "data"),
        Input("move-type-store", "data"),
    )
    def refresh(time_range, crane_class, move_types):
        m = kpis.filter_moves(data.load_moves(), time_range, crane_class, move_types)
        start, end = kpis.time_bounds(time_range)
        values, figures = build(m, data.load_train_visits(), data.load_blocked_moves(), start, end)
        return (
            values[0][1], values[1][1], values[1][2],
            values[2][1], values[3][1], values[4][1], values[5][1],
            values[6][1], values[6][2], values[7][1], values[7][2],
            figures["ov-throughput"], figures["ov-mix"],
            figures["ov-status"], figures["ov-category"],
        )
