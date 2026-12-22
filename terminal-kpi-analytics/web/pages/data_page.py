"""Data page: browse any table of the dataset."""
import pandas as pd
from dash import dash_table, dcc, html, Input, Output

from web import data
from web.theme import TABLE_STYLE
from web.ui import info


def layout():
    return html.Div(className="page-data", children=[
        html.Div(className="page-head", children=[
            html.H2("Data"),
            html.Div("Every table behind the charts, for spot checks", className="page-sub"),
        ]),
        html.Div(className="card", children=[
            html.Div(className="data-picker-row", children=[
                html.Label(["Table", info("Moves, trains, cranes and units, plus the evidence tables: "
                                          "source_messages holds every message as it was received.")],
                           className="filter-label"),
                dcc.Dropdown(id="data-table-picker", options=data.table_names(), value=None,
                             placeholder="Select a table…", clearable=False, className="data-picker-input"),
            ]),
            html.Div(id="data-summary", className="data-summary"),
        ]),
        html.Div(id="data-table-wrap"),
    ])


ROW_LIMIT = 5000


def register_callbacks(app):
    @app.callback(
        Output("data-summary", "children"),
        Output("data-table-wrap", "children"),
        Input("data-table-picker", "value"),
    )
    def render(name):
        if not name:
            return "Pick a table to browse.", None
        if name not in data.table_names():      # the name ends up in a query
            return "Unknown table.", None
        full = data.table(name)
        summary = f"{name}: {len(full):,} rows · {len(full.columns)} columns"
        if full.empty:
            return summary, None
        if len(full) > ROW_LIMIT:
            summary += f" · showing the first {ROW_LIMIT:,}"
        df = full.head(ROW_LIMIT).copy()
        for column in df.columns:
            if isinstance(df[column].dtype, pd.DatetimeTZDtype) or pd.api.types.is_datetime64_any_dtype(df[column]):
                df[column] = df[column].astype(str).replace("NaT", "")
        return summary, html.Div(className="card table-card", children=[
            dash_table.DataTable(
                columns=[{"name": c, "id": c} for c in df.columns],
                data=df.astype(object).where(df.notna(), None).to_dict("records"),
                page_size=20, sort_action="native", filter_action="native", **TABLE_STYLE),
        ])
