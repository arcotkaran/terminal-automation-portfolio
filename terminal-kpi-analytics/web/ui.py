"""Shared UI primitives (tooltips, KPI cards, empty-states) so every page
looks and behaves consistently. Import from here rather than reinventing per
page.
"""
from dash import html


def info(text):
    """A small ⓘ icon that reveals `text` in a tooltip on hover.

    Uses a pure-CSS pattern (see web/assets/style.css .info-icon). No
    JavaScript, no extra dependencies — the tooltip is a nested span
    revealed via `.info-icon:hover .tt`.
    """
    return html.Span(className="info-icon", children=[
        html.Span(text, className="tt"),
    ])


def label_with_info(label, tip):
    """Text label followed by an info icon. Use inside a container that already
    has label styling (e.g. `.kpi-label`, `.filter-label`, `.card-title`)."""
    return [label, info(tip)]


def kpi_card(label, value_id, tip, hint=None, hint_id=None):
    """Standard KPI card with an info tooltip on the label.

    label     display label (short, uppercase-styled by CSS).
    value_id  Dash id for the value div (set by callback).
    tip       tooltip text — plain English definition + how it's calculated.
    hint      optional static hint text below the value.
    hint_id   optional Dash id for a dynamic hint below the value.
    """
    children = [
        html.Div(label_with_info(label, tip), className="kpi-label"),
        html.Div(id=value_id, className="kpi-value"),
    ]
    if hint_id is not None:
        children.append(html.Div(id=hint_id, className="kpi-hint"))
    elif hint:
        children.append(html.Div(hint, className="kpi-hint"))
    return html.Div(className="kpi-card", children=children)


def chart_explainer(shows, infer, why, caveat=None):
    """A "What this tells us" chip that reveals a structured explanation on
    hover: what the chart plots, what to read from it, why it matters for
    terminal operations and (optionally) what it does not show."""
    sections = [("What it shows", shows), ("What we can infer", infer),
                ("Why it's useful", why)]
    if caveat:
        sections.append(("Keep in mind", caveat))
    body = []
    for heading, text in sections:
        body.append(html.Div(heading, className="ex-h"))
        body.append(html.Div(text, className="ex-p"))
    return html.Span(className="explain-chip", tabIndex="0", children=[
        "What this tells us",
        html.Span(body, className="ex-tt"),
    ])


def card_head(title, sub=None, tip=None, explain=None):
    """Header block for a chart / table card. Optional info tooltip and an
    optional `explain` dict (shows / infer / why / caveat) for chart_explainer."""
    title_children = label_with_info(title, tip) if tip else [title]
    kids = [html.Div(title_children, className="card-title")]
    if sub:
        kids.append(html.Div(sub, className="card-hint"))
    if explain:
        return html.Div(className="card-head card-head-explain", children=[
            html.Div(kids), chart_explainer(**explain)])
    return html.Div(kids, className="card-head")


def empty_hint(text):
    """Uniform empty-state chip for charts/tables."""
    return html.Div(text, className="empty-hint")
