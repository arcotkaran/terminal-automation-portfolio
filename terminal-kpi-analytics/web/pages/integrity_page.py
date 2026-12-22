"""Integrity page: what the parser could not trust, and the message behind it."""
from dash import dash_table, dcc, html, Input, Output, ctx

from web import data
from web.theme import TABLE_STYLE
from web.ui import card_head

MEANING = {
    "unparseable_message": "The message is not well-formed XML or has an unknown namespace. It is stored, not used.",
    "invalid_timestamp": "The event time is missing, impossible or ambiguous. The event is kept out of all durations.",
    "ambiguous_link": "The event fits more than one open move and nothing says which. It is not guessed.",
    "unmatched_event": "No known move fits: the unit or job is unknown, or none of the unit's moves was open at that time.",
    "conflicting_unit": "Messages of one move name different units.",
    "out_of_order_lifecycle": "A later milestone is stamped before an earlier one. That duration is left empty.",
    "incomplete_lifecycle": "The move completed, but a milestone was never seen or not safely linked.",
    "repeated_assignment": "The move was assigned more than once. All attempts are kept; the summary uses the first.",
    "crane_zone_rule": "A rail crane worked in the yard stacks, which the operating rules exclude.",
    "stale_removal": "Railcars were reported removed before the train's last move. Not used as a departure.",
}
COLUMNS = ["category", "move_id", "unit_no", "detail", "source_message_id"]

_STYLE = {**TABLE_STYLE, "style_cell": {**TABLE_STYLE["style_cell"], "whiteSpace": "normal", "maxWidth": "420px"}}

layout = html.Div(className="page-integrity", children=[
    html.Div(className="page-head", children=[
        html.H2("Data integrity"),
        html.Div("Findings for the whole dataset. The filters above do not hide any of them.",
                 className="page-sub"),
    ]),
    html.Div(id="integrity-summary", className="card integrity-summary"),
    html.Div(className="card", children=[
        card_head("Findings", "filter by category, move or unit; select a row about a single message to read its original text"),
        dash_table.DataTable(
            id="integrity-findings", data=[],
            columns=[{"name": c.replace("_", " ").title(), "id": c} for c in COLUMNS],
            page_size=15, filter_action="native", sort_action="native",
            row_selectable="single", selected_rows=[], **_STYLE),
    ]),
    html.Div(className="card", children=[
        card_head("Source message", "the original text, and the file, archive member and entry it came from"),
        dcc.Input(id="integrity-source-id", type="text", debounce=True, className="source-input",
                  placeholder="Select a finding, or paste a source message id from Explore"),
        html.Pre(id="integrity-source", className="source-text"),
    ]),
])


def register_callbacks(app):
    @app.callback(
        Output("integrity-summary", "children"),
        Output("integrity-findings", "data"),
        Input("url", "pathname"),
        Input("dataset-revision", "data"),
    )
    def refresh(*_):
        findings, quality = data.table("integrity_issues"), data.table("move_quality")
        if quality.empty:
            return "No dataset yet. Parse the logs first.", []
        jobs, timed = int(quality["job_count"].gt(0).sum()), int(quality["has_full_timing"].sum())
        counts = findings["category"].value_counts()
        summary = [html.P(f"{len(quality):,} moves checked · {jobs:,} linked to a job · "
                          f"{timed:,} with full request-to-completion timing · {len(findings):,} findings")]
        summary.append(html.Table([html.Tr([html.Td(f"{n:,}", className="is-count"),
                                            html.Td(category.replace("_", " "), className="is-name"),
                                            html.Td(MEANING.get(category, ""))])
                                   for category, n in counts.items()]))
        rows = findings[COLUMNS].sort_values(COLUMNS[:2])
        return summary, rows.astype(object).where(rows.notna(), None).to_dict("records")

    @app.callback(
        Output("integrity-source", "children"),
        Input("integrity-source-id", "value"),
        Input("integrity-findings", "derived_virtual_selected_rows"),
        Input("integrity-findings", "derived_virtual_data"),
    )
    def show_source(message_id, selected, rows):
        if ctx.triggered_id != "integrity-source-id" and selected and rows and selected[0] < len(rows):
            row = rows[selected[0]]
            message_id = row.get("source_message_id")
            if not message_id:
                return (f"This finding is about a whole move, not one message. Look up unit "
                        f"{row.get('unit_no') or '(unknown)'} or move {row.get('move_id') or '(none)'} "
                        "in Explore or the move_events table.")
        if not message_id:
            return ""
        found = data.source_message(message_id.strip())
        if found is None:
            return "No message with this id in the dataset."
        xml, problem, places = found
        lines = [f"{file} → {member} · entry {entry} · logged {logged}" for file, member, entry, logged in places]
        return "\n".join(lines + ([f"Problem: {problem}"] if problem else []) + ["", xml])
