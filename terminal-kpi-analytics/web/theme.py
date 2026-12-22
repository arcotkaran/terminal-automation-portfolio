"""Colours, the shared Plotly template and the shared table style."""
import plotly.graph_objects as go
import plotly.io as pio


ACCENT = "#1F4E79"
ACCENT_SOFT = "#7096B9"
INK = "#1E293B"
INK_SOFT = "#64748B"
HAIRLINE = "#E4E8ED"

CATEGORY_COLORS = {"Train Discharge": "#D89A93", "Train Load": "#7FA8CC", "Truck": "#92B593",
                   "Yard": "#DCBE7F", "Warehouse": "#B48EC7", "Other": "#C4CBD4"}
SEGMENT_COLORS = {"Request to Assigned": "#D0A29C", "Assigned to Lifted": "#93ACCF",
                  "Lifted to Landed": "#98C2A4"}
MOVE_TYPE_COLORS = {"Productive": ACCENT, "Housekeeping": ACCENT_SOFT,
                    "Rehandle": "#DCBE7F", "Unknown": "#C4CBD4"}

# One look for every data table: DataTable(..., **TABLE_STYLE)
_FONT = "Inter, 'Segoe UI', sans-serif"
TABLE_STYLE = dict(
    style_as_list_view=True,
    style_table={"overflowX": "auto"},
    style_header={"backgroundColor": "#F3F6F9", "fontWeight": "600", "color": INK, "border": "none",
                  "fontFamily": _FONT, "fontSize": "12px", "textTransform": "uppercase",
                  "letterSpacing": "0.04em", "padding": "9px 10px", "whiteSpace": "normal"},
    style_cell={"fontFamily": _FONT, "fontSize": "13px", "color": "#334155", "border": "none",
                "borderBottom": f"1px solid {HAIRLINE}", "padding": "8px 10px", "textAlign": "left",
                "maxWidth": "240px", "overflow": "hidden", "textOverflow": "ellipsis"},
    style_data_conditional=[{"if": {"row_index": "odd"}, "backgroundColor": "#FBFCFD"}],
)

# The crane colour ramp is generated once so a given crane_id always renders
# in the same colour, whichever chart it appears in.
_CRANE_PALETTE = [ACCENT, "#3E6E97", "#5E8FB5", "#7FA8CC", "#9CC0DD",
                  "#2E7D5B", "#4E9E77", "#DCBE7F", "#CE8B84", "#8B9DAF",
                  "#B48EC7", "#8FB0A4"]


def crane_color(crane_id, ordering):
    """Given a crane_id and a stable ordering (list of all crane_ids), return the
    same colour every time. Ordering is usually sorted(unique crane_ids)."""
    idx = ordering.index(crane_id) if crane_id in ordering else 0
    return _CRANE_PALETTE[idx % len(_CRANE_PALETTE)]


# One template, registered once.
pio.templates["terminal"] = go.layout.Template(layout=go.Layout(
    font=dict(family="Inter, 'Segoe UI', sans-serif",
              size=12.5, color="#475569"),
    paper_bgcolor="rgba(0,0,0,0)",
    plot_bgcolor="rgba(0,0,0,0)",
    colorway=[ACCENT, ACCENT_SOFT, "#92B593", "#DCBE7F", "#CE8B84",
              "#9AA5B1", "#5B7F9D", "#B7CDBB"],
    xaxis=dict(gridcolor="#EEF1F5", zeroline=False,
               linecolor=HAIRLINE, tickfont=dict(size=11.5)),
    yaxis=dict(gridcolor="#EEF1F5", zeroline=False,
               linecolor=HAIRLINE, tickfont=dict(size=11.5)),
    legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0,
                font=dict(size=11.5), title_text=None),
    margin=dict(l=8, r=8, t=32, b=8),
    hoverlabel=dict(bgcolor="white", bordercolor=HAIRLINE,
                    font=dict(family="Inter, sans-serif",
                              size=12, color=INK)),
    bargap=0.28,
))
pio.templates.default = "plotly_white+terminal"
