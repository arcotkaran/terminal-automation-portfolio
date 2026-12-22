"""Explore page: the full history of one container.

Shows the unit's attributes, its moves on a timeline, and every retained event
with the id of the message it came from. Ignores the global filters.
"""
import pandas as pd
import plotly.express as px
from dash import dash_table, dcc, html, Input, Output

from kpi_core import config
from web import data
from web.theme import TABLE_STYLE
from web.ui import card_head, info


DETAIL_COLS = [
    ("move_id", "Move ID"),
    ("move_type", "Type"),
    ("train_direction", "L/D"),
    ("route", "From → To"),
    ("crane_id", "Crane"),
    ("train_visit_id", "Train"),
    ("assigned_ts", "Assigned"),
    ("completed_ts", "Completed"),
    ("duration_min", "Min"),
    ("status", "Status"),
]


def _all_units():
    df = data.load_moves()
    return sorted(x for x in df["unit_no"].dropna().unique() if x)


def _event_history(unit_no):
    df = data.unit_history(unit_no)
    if df.empty:
        return html.P('No retained event history for this container.')
    df['event_ts'] = pd.to_datetime(df['event_ts'], utc=True).dt.tz_convert(config.SITE_TIMEZONE).astype(str)
    return html.Div(className='card table-card', children=[
        html.Div(className='card-head', children=[
            html.Div('Event history', className='card-title'),
            html.Div('Every event linked to this unit, how it was linked, and its source message id. '
                     'Paste an id into Integrity to read the original message.', className='card-hint')]),
        dash_table.DataTable(columns=[{'name':c.replace('_',' ').title(),'id':c} for c in df.columns],
            data=df.astype(object).where(df.notna(), None).to_dict('records'), page_size=20,
            filter_action='native', sort_action='native', **TABLE_STYLE),
    ])


def layout():
    return html.Div(className="page-explore", children=[
        html.Div(className="page-head", children=[
            html.H2("Explore"),
            html.Div(["Trace a container through the terminal — origin, journey, "
                      "current location, and every move that touched it. ",
                      info("Not affected by the global filter strip — Explore "
                           "always searches the full dataset.")],
                     className="page-sub"),
        ]),

        # Search box
        html.Div(className="card", children=[
            html.Div(className="explore-search-row", children=[
                html.Label(["Container",
                            info("The unit number, for example DEMO0000037. Type to "
                                 "filter the list.")],
                           className="filter-label"),
                dcc.Dropdown(
                    id="explore-unit",
                    options=[{"label": x, "value": x} for x in _all_units()],
                    value=None,
                    placeholder="Type or select a container ID…",
                    clearable=True,
                    searchable=True,
                    className="explore-search-input",
                ),
            ]),
            html.Div(id="explore-hint", className="explore-hint",
                     children=""),
        ]),

        # Everything below is rebuilt on selection
        html.Div(id="explore-body"),
    ])


# ---- Helpers --------------------------------------------------------------
def _profile_card(unit_no, moves, cd):
    """Physical profile strip + narrative + KPIs."""
    def g(df, col):
        if df.empty or col not in df.columns:
            return None
        val = df.iloc[0][col]
        return None if pd.isna(val) else val

    size_type = g(cd, "size_type")
    size = g(moves, "size_class") or "—"
    teu = g(moves, "teu")
    weight = g(cd, "weight_kg")
    category = g(cd, "direction")
    volume = g(cd, "load_state")

    tags = []
    if category == "Import":
        tags.append(html.Span("Import", className="tag tag-imp"))
    elif category == "Export":
        tags.append(html.Span("Export", className="tag tag-exp"))
    elif category:
        tags.append(html.Span(str(category), className="tag tag-neu"))
    if volume:
        tags.append(html.Span(str(volume), className="tag tag-neu"))

    def cell(label, value):
        return html.Div(className="explore-profile-cell", children=[
            html.Div(label, className="explore-profile-k"),
            html.Div(value, className="explore-profile-v"),
        ])

    def cell_id(value):
        return html.Div(className="explore-profile-cell", children=[
            html.Div("Container", className="explore-profile-k"),
            html.Div(value, className="explore-profile-v explore-profile-id"),
        ])

    strip = html.Div(className="explore-profile", children=[
        cell_id(unit_no),
        cell("Size code", size_type or "—"),
        cell("Size", size),
        cell("TEU", f"{teu:.1f}" if teu is not None else "—"),
        cell("Weight",
             f"{int(float(weight)):,} kg" if weight not in (None, "") else "—"),
        cell("Type", html.Div(tags) if tags else "—"),
    ])

    # Narrative
    disc = moves[moves["train_direction"] == "Discharged"]
    load = moves[moves["train_direction"] == "Loaded"]
    bits = []
    if not disc.empty:
        bits.append(html.Span([
            "Discharged from train ",
            html.B(disc.iloc[0]["train_visit_id"] or "?"),
        ]))
    if not load.empty:
        bits.append(html.Span([
            "Loaded onto train ",
            html.B(load.iloc[0]["train_visit_id"] or "?"),
        ]))
    if not bits:
        last_loc = None
        for c in ("target_location", "source_location"):
            v = g(moves.iloc[::-1], c)
            if v:
                last_loc = v
                break
        if last_loc:
            bits.append(html.Span([
                "Last known location ", html.B(last_loc),
            ]))
    narrative = html.Div(className="explore-narrative",
                          children=list(_interleave(bits, "  ·  "))) if bits \
                else None

    times = moves[["requested_ts", "assigned_ts", "lifted_ts", "landed_ts", "completed_ts"]].stack()

    # KPIs
    def _card(label, val, tip):
        return html.Div(className="kpi-card", children=[
            html.Div([label, info(tip)], className="kpi-label"),
            html.Div(val, className="kpi-value"),
        ])
    kpis = html.Div(className="kpi-row kpi-row-4", children=[
        _card("Total moves", f"{len(moves):,}",
              "How many distinct moves this container was part of. Includes "
              "cancelled and rejected moves too."),
        _card("Cranes involved", f"{moves['crane_id'].dropna().nunique()}",
              "Distinct cranes that handled this container. Multiple cranes "
              "typically means it was moved between areas."),
        _card("First seen", _fmt_ts(times.min()),
              "First lifecycle time in any of its moves, usually the request."),
        _card("Last seen", _fmt_ts(times.max()),
              "Last lifecycle time in any of its moves."),
    ])

    parts = [strip]
    if narrative is not None:
        parts.append(narrative)
    parts.append(kpis)
    return html.Div(parts)


def _interleave(items, sep):
    for i, it in enumerate(items):
        if i > 0:
            yield sep
        yield it


def _fmt_ts(ts):
    if pd.isna(ts):
        return "—"
    return pd.to_datetime(ts).strftime("%d %b %H:%M")


def _timeline(moves):
    spans = moves.dropna(subset=["assigned_ts", "completed_ts"]).copy()
    if spans.empty:
        return None
    spans["label"] = spans.apply(
        lambda r: f"{r['move_id']} · {r.get('move_type', '')}",
        axis=1)
    spans["Handling"] = spans["train_direction"].where(
        spans["train_direction"].isin(["Loaded", "Discharged", "Restow"]),
        other=spans["move_type"].fillna("Move"))
    fig = px.timeline(
        spans, x_start="assigned_ts", x_end="completed_ts",
        y="label", color="Handling",
        hover_data={"crane_id": True, "source_location": True,
                    "target_location": True})
    fig.update_yaxes(autorange="reversed", title=None)
    fig.update_layout(height=max(220, 46 * len(spans) + 90),
                      legend_title_text=None,
                      margin=dict(t=10, b=8, l=8, r=8))
    return html.Div(className="card", children=[
        card_head("Journey timeline", "each move: assigned → completed",
                  explain=dict(
                      shows=("Each move for this container as a bar from crane "
                             "assignment to completion, coloured by handling type."),
                      infer=("Gaps between bars are time the container sat "
                             "still; repeated or overlapping bars suggest "
                             "rehandles, or retries."),
                      why=("It reconstructs the container's full path through "
                           "the terminal, so you can trace one delay back to "
                           "the exact move, crane and location."),
                      caveat=("Moves without both an assignment and a completion "
                              "time are not drawn; see the detail table below."))),
        dcc.Graph(figure=fig, config={"displayModeBar": False}),
    ])


def _detail_table(moves):
    if moves.empty:
        return None
    df = moves.copy()
    df["route"] = (df["source_location"].fillna("—") + "  →  "
                    + df["target_location"].fillna("—"))
    df["duration_min"] = df["duration_minutes"].round(1)
    for c in ("assigned_ts", "completed_ts"):
        df[c] = pd.to_datetime(df[c], errors="coerce").dt.strftime("%H:%M:%S")
    rows = df[[c for c, _ in DETAIL_COLS]].to_dict("records")
    return html.Div(className="card table-card", children=[
        html.Div(className="card-head", children=[
            html.Div("Move-by-move detail", className="card-title"),
        ]),
        dash_table.DataTable(
            columns=[{"name": n, "id": i} for i, n in DETAIL_COLS],
            data=rows, page_size=15, sort_action="native",
            **TABLE_STYLE,
        ),
    ])


# ---- Callbacks ------------------------------------------------------------
def register_callbacks(app):
    @app.callback(
        Output("explore-hint", "children"),
        Output("explore-body", "children"),
        Input("explore-unit", "value"),
    )
    def render(unit_no):
        all_ids = _all_units()
        if not unit_no:
            return (f"{len(all_ids):,} distinct containers available. "
                    "Type an ID to start.", None)

        m = data.load_moves()
        moves = m[m["unit_no"] == unit_no].copy()
        moves = moves.sort_values("reference_ts")

        cd = data.load_units()
        cd = cd[cd["unit_no"] == unit_no] if not cd.empty else cd

        if moves.empty:
            return f"No moves found for {unit_no}.", None

        body_parts = [_profile_card(unit_no, moves, cd)]
        tl = _timeline(moves)
        if tl is not None:
            body_parts.append(tl)
        tbl = _detail_table(moves)
        if tbl is not None:
            body_parts.append(tbl)
        body_parts.append(_event_history(unit_no))

        return "", html.Div(body_parts)
