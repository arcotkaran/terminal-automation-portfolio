"""Terminal page: hourly throughput by type of work.

Click a bar segment to list the moves in that category and hour.
"""
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from dash import dash_table, dcc, html, Input, Output, State, no_update

from web import data, kpis
from web.kpis import filter_moves as _filter_moves
from web.theme import ACCENT, CATEGORY_COLORS, INK_SOFT, TABLE_STYLE
from web.ui import kpi_card, card_head


CATS = kpis.CATEGORIES


DETAIL_COLS = [
    ("move_id", "Move ID"),
    ("move_type", "Type"),
    ("train_direction", "L/D"),
    ("crane_id", "Crane"),
    ("source_location", "From"),
    ("target_location", "To"),
    ("assigned_ts", "Assigned"),
    ("completed_ts", "Completed"),
    ("duration_min", "Min"),
    ("status", "Status"),
]


layout = html.Div(className="page-terminal", children=[
    html.Div(className="page-head", children=[
        html.H2("Terminal"),
        html.Div("Hourly throughput by type of work, in gross moves per hour (GMPH)",
                 className="page-sub"),
    ]),

    # KPIs
    html.Div(className="kpi-row kpi-row-4", children=[
        kpi_card("Completed in range", "tm-kpi-total",
                 "Total moves that finished (status Completed) inside the "
                 "selected time window."),
        kpi_card("Peak GMPH", "tm-kpi-peak",
                 "Most completed moves in a single clock hour. "
                 "Marks the busiest hour."),
        kpi_card("Avg GMPH", "tm-kpi-avg",
                 "Completed moves divided by the hours in the selected "
                 "window (same definition as Overview). Lower than Peak "
                 "because of quiet hours."),
        kpi_card("Top category", "tm-kpi-top",
                 "The move category with the highest volume in range "
                 "(Train Discharge / Train Load / Truck / Yard / Warehouse).",
                 hint_id="tm-kpi-top-hint"),
    ]),

    # Throughput drill-down chart
    html.Div(className="card", children=[
        card_head("Throughput & GMPH by hour",
                  "stacked bars by category, GMPH line overlay — click a "
                  "segment to drill into those moves",
                  "GMPH (right axis) = completed moves per hour. Categories "
                  "are derived from the train direction, the flow named in the "
                  "order, and the move type.",
                  explain=dict(
                  shows=('Completed moves each hour stacked by operational category, '
                         'with the gross moves per hour (GMPH) rate as a line.'),
                  infer=('You can see which kind of work drove each peak or dip, '
                         'such as a train discharge wave or truck traffic crowding '
                         'out rail work.'),
                  why=('GMPH is the headline productivity measure, and this chart '
                       'explains it by showing what the terminal was doing when the '
                       'rate changed. Click a segment to see those moves.'),
                  caveat=('Includes completed moves only, with uncategorised work '
                          'shown as Other so the totals reconcile with Overview.'))),
        dcc.Graph(id="tm-throughput",
                  config={"displayModeBar": False}),
    ]),

    # Drill-in
    html.Div(id="tm-detail-head", className="detail-head",
             children="Click a bar segment above to drill in."),
    html.Div(className="card table-card", children=[
        dash_table.DataTable(
            id="tm-detail-table",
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
    for c in ("assigned_ts", "completed_ts"):
        df[c] = pd.to_datetime(df[c], errors="coerce").dt.strftime("%H:%M:%S")
    cols = [c for c, _ in DETAIL_COLS]
    return df[cols].to_dict("records")


def _empty_fig(text, height=380):
    fig = go.Figure()
    fig.add_annotation(text=text, showarrow=False,
                       font=dict(color=INK_SOFT))
    fig.update_layout(height=height, margin=dict(t=10, b=8, l=8, r=8),
                      xaxis=dict(visible=False), yaxis=dict(visible=False))
    return fig


def _build_chart(f):
    """f is the filtered + completed subset with move_category assigned."""
    if f.empty:
        return _empty_fig("No completed moves in range."), None
    f = f.dropna(subset=["completed_ts"]).copy()
    f["hour"] = f["completed_ts"].dt.floor("h")
    summ = f.groupby(["hour", "move_category"]).size().unstack(fill_value=0)
    for c in CATS:
        if c not in summ.columns:
            summ[c] = 0
    summ["Total"] = summ[CATS].sum(axis=1)
    summ["GMPH"] = summ["Total"]  # 1-hour buckets = GMPH == count/hour

    fig = make_subplots(specs=[[{"secondary_y": True}]])
    for c in CATS:
        vals = summ[c]
        if vals.sum() == 0:
            continue
        fig.add_trace(go.Bar(
            x=summ.index, y=vals, name=c,
            marker_color=CATEGORY_COLORS.get(c, "#C4CBD4"),
            customdata=[c] * len(summ),
            hovertemplate=f"<b>{c}</b><br>%{{x|%d %b %H:%M}}"
                          "<br>%{y} moves<extra></extra>",
        ), secondary_y=False)
    fig.add_trace(go.Scatter(
        x=summ.index, y=summ["GMPH"], name="GMPH",
        mode="lines+markers",
        line=dict(color=ACCENT, width=2.4),
        hovertemplate="<b>GMPH</b><br>%{x|%d %b %H:%M}"
                      "<br>%{y} moves/h<extra></extra>",
    ), secondary_y=True)
    # Reference line: mean GMPH across the range
    if not summ["GMPH"].empty and summ["GMPH"].mean() > 0:
        avg = summ["GMPH"].mean()
        fig.add_hline(y=avg, line_dash="dash", line_color=INK_SOFT,
                       secondary_y=True,
                       annotation_text=f"avg {avg:.1f}/h",
                       annotation_position="top left",
                       annotation_font_color=INK_SOFT,
                       annotation_font_size=11)
    fig.update_layout(barmode="stack", height=380,
                      margin=dict(t=10, b=8, l=8, r=8),
                      legend_title_text=None)
    # One scale for both axes: with hourly bars, the line must meet the bar tops.
    fig.update_yaxes(range=[0, summ["GMPH"].max() * 1.08])
    fig.update_yaxes(title_text="moves", secondary_y=False)
    fig.update_yaxes(title_text="GMPH", secondary_y=True, showgrid=False)
    return fig, summ


# ---- Callbacks ------------------------------------------------------------
def register_callbacks(app):
    @app.callback(
        Output("tm-kpi-total", "children"),
        Output("tm-kpi-peak", "children"),
        Output("tm-kpi-avg", "children"),
        Output("tm-kpi-top", "children"),
        Output("tm-kpi-top-hint", "children"),
        Output("tm-throughput", "figure"),
        Input("time-range-store", "data"),
        Input("crane-class-store", "data"),
        Input("move-type-store", "data"),
    )
    def refresh(time_range, crane_class, move_types):
        mv = _filter_moves(data.load_moves(), time_range, crane_class,
                            move_types)
        mv = kpis.completed(mv)
        if mv.empty:
            fig, _ = _build_chart(mv)
            return "0", "0", "0.0", "—", "", fig
        mv["move_category"] = mv["category"]
        fig, summ = _build_chart(mv)
        if summ is None or summ.empty:
            return "0", "0", "0.0", "—", "", fig
        total = int(summ["Total"].sum())
        peak = int(summ["GMPH"].max())
        rate = kpis.gmph(mv, *kpis.time_bounds(time_range))
        avg = f"{rate:.1f}" if rate == rate else "—"
        # Top category
        top = summ[CATS].sum().sort_values(ascending=False)
        top_cat = top.index[0] if not top.empty else "—"
        top_n = int(top.iloc[0]) if not top.empty else 0
        return (f"{total:,}", str(peak), avg, top_cat,
                f"{top_n} moves", fig)

    @app.callback(
        Output("tm-detail-head", "children"),
        Output("tm-detail-table", "data"),
        Input("tm-throughput", "clickData"),
        State("time-range-store", "data"),
        State("crane-class-store", "data"),
        State("move-type-store", "data"),
    )
    def drill(click, time_range, crane_class, move_types):
        if not click or not click.get("points"):
            return no_update, no_update
        pt = click["points"][0]
        cat = pt.get("customdata")
        hour = pd.to_datetime(pt.get("x"))
        if cat is None:
            return no_update, no_update
        mv = _filter_moves(data.load_moves(), time_range, crane_class,
                            move_types)
        mv["move_category"] = mv["category"]
        mv["hour"] = pd.to_datetime(mv["completed_ts"],
                                     errors="coerce").dt.floor("h")
        sub = mv[(mv["move_category"] == cat) & (mv["hour"] == hour)]
        head = html.Div([
            html.Span(cat, className="dh-crane"),
            html.Span(f"{hour:%d %b · %H:%M}–"
                       f"{(hour + pd.Timedelta(hours=1)):%H:%M}",
                       className="dh-window"),
            html.Span(f"{len(sub)} moves", className="dh-count"),
        ])
        return head, _detail_rows(sub)
