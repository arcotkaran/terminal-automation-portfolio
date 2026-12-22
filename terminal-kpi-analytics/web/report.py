"""Export the current view as one self-contained interactive HTML file.

The report is built from the same builders the pages use, so a number in the
file is the number the dashboard showed. Plotly is embedded, so the file opens
on any computer with no Python, no server and no internet: charts keep hover,
zoom and legend toggling, and tables stay sortable and searchable.

Run standalone:  python -m web.report --out report.html
"""
import datetime as dt
import html
import os
import re
from functools import lru_cache

import pandas as pd
import plotly.io as pio

from kpi_core import config
from web import data, kpis, parser_control
from web.pages import cranes, moves as moves_page, overview, terminal, trains

PAGE_MODULES = (overview, terminal, moves_page, cranes, trains)


# ---- Pull the on-screen explanations out of the page layouts -------------------
def _walk(component):
    yield component
    children = getattr(component, "children", None)
    if children is None:
        return
    if not isinstance(children, (list, tuple)):
        children = [children]
    for child in children:
        if hasattr(child, "children") or hasattr(child, "id"):
            yield from _walk(child)


def _text_of(component):
    """All text in a component, without the hover tooltips."""
    parts = []
    for node in _walk(component):
        if getattr(node, "className", None) == "tt":
            continue
        child = getattr(node, "children", None)
        if isinstance(child, str):
            parts.append(child)
        elif isinstance(child, (list, tuple)):
            parts.extend(c for c in child if isinstance(c, str))
    return " ".join(parts)


def _static(text):
    """Drop click instructions: the report has no drill-down."""
    kept = [part for part in re.split(r"(?<=[.;]) | — ", text) if "click" not in part.lower()]
    return " ".join(kept)


@lru_cache(maxsize=1)
def _explanations():
    """{graph or table id: {title, sub, sections[(heading, text)]}} taken from
    the live page layouts, so the report never repeats the wording."""
    found = {}
    for module in PAGE_MODULES:
        for card in _walk(module.layout):
            if getattr(card, "className", None) != "card":
                continue
            title = sub = None
            sections, ids = [], []
            for node in _walk(card):
                cls = getattr(node, "className", None)
                if cls == "card-title" and title is None:
                    title = _text_of(node).strip()
                elif cls == "card-hint" and sub is None:
                    sub = _static(_text_of(node))
                elif cls == "ex-tt":
                    kids = getattr(node, "children", []) or []
                    for heading, body in zip(kids[::2], kids[1::2]):
                        sections.append((_text_of(heading), _static(_text_of(body))))
                if getattr(node, "id", None):
                    ids.append(node.id)
            for element_id in ids:
                found[element_id] = {"title": title, "sub": sub, "sections": sections}
    return found


def explanation(element_id):
    return _explanations().get(element_id, {})


# ---- HTML pieces ----------------------------------------------------------------
def _esc(value):
    return html.escape("" if value is None else str(value))


def _figure_html(figure, element_id, first):
    """Plotly figure plus the card heading and explanation that go with it."""
    meta = explanation(element_id)
    body = pio.to_html(figure, include_plotlyjs=("inline" if first else False),
                       full_html=False, config={"displayModeBar": False,
                                                "responsive": True})
    sections = "".join(
        f'<div class="ex-h">{_esc(h)}</div><div class="ex-p">{_esc(t)}</div>'
        for h, t in meta.get("sections", []))
    details = (f'<details class="explain"><summary>What this tells us</summary>'
               f'<div class="explain-body">{sections}</div></details>') if sections else ""
    return f'''<section class="card">
  <div class="card-head">
    <div><div class="card-title">{_esc(meta.get("title") or element_id)}</div>
    <div class="card-hint">{_esc(meta.get("sub") or "")}</div></div>
    {details}
  </div>
  {body}
</section>'''


def _table_html(title, frame, note=""):
    if frame is None or len(frame) == 0:
        return f'<section class="card"><div class="card-title">{_esc(title)}</div>' \
               f'<p class="empty">Nothing to show for the selected filters.</p></section>'
    frame = frame.astype(object).where(frame.notna(), None)
    head = "".join(f"<th>{_esc(str(c).replace('_', ' '))}</th>" for c in frame.columns)
    rows = "".join(
        "<tr>" + "".join(f"<td>{_esc(v if not isinstance(v, float) else round(v, 2))}</td>"
                         for v in row) + "</tr>"
        for row in frame.itertuples(index=False, name=None))
    return f'''<section class="card">
  <div class="card-head"><div><div class="card-title">{_esc(title)}</div>
  <div class="card-hint">{_esc(note)}</div></div>
  <input class="tbl-search" type="search" placeholder="Filter rows…" oninput="filterTable(this)"></div>
  <div class="tbl-wrap"><table class="tbl"><thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table></div>
  <div class="tbl-count">{len(frame):,} rows</div>
</section>'''


def _kpi_html(values):
    cards = "".join(
        f'<div class="kpi"><div class="kpi-label">{_esc(label)}</div>'
        f'<div class="kpi-value">{_esc(value)}</div>'
        f'<div class="kpi-hint">{_esc(hint)}</div></div>'
        for label, value, hint in values)
    return f'<div class="kpi-row">{cards}</div>'


STYLE = """
:root { --ink:#1E293B; --ink-soft:#64748B; --ink-faint:#94A3B8; --accent:#1F4E79;
        --hairline:#E4E8ED; --canvas:#F5F7FA; }
* { box-sizing: border-box; }
body { margin:0; background:var(--canvas); color:var(--ink);
       font:14px/1.5 Inter,'Segoe UI',system-ui,sans-serif; }
header.top { background:#FFF; border-bottom:1px solid var(--hairline); padding:1.2rem 1.6rem; }
header.top h1 { margin:0 0 .2rem; font-size:1.3rem; }
.meta { color:var(--ink-soft); font-size:.8rem; }
.meta b { color:var(--ink); font-weight:600; }
nav.toc { position:sticky; top:0; z-index:5; background:#FFF; border-bottom:1px solid var(--hairline);
          padding:.5rem 1.6rem; display:flex; gap:1rem; flex-wrap:wrap; }
nav.toc a { color:var(--accent); text-decoration:none; font-weight:600; font-size:.82rem; }
main { padding:1.2rem 1.6rem 3rem; max-width:1500px; margin:0 auto; }
h2.section { margin:1.8rem 0 .6rem; font-size:1.05rem; }
.card { background:#FFF; border:1px solid var(--hairline); border-radius:10px;
        padding:.9rem 1rem; margin-bottom:1rem; }
.card-head { display:flex; justify-content:space-between; align-items:flex-start; gap:1rem;
             margin-bottom:.4rem; flex-wrap:wrap; }
.card-title { font-weight:650; }
.card-hint { color:var(--ink-faint); font-size:.78rem; }
.kpi-row { display:grid; grid-template-columns:repeat(4,1fr); gap:.7rem; margin-bottom:1rem; }
.kpi { background:#FFF; border:1px solid var(--hairline); border-radius:10px; padding:.7rem .9rem; }
.kpi-label { font-size:.68rem; text-transform:uppercase; letter-spacing:.06em; color:var(--ink-soft); }
.kpi-value { font-size:1.5rem; font-weight:700; }
.kpi-hint { font-size:.72rem; color:var(--ink-faint); }
details.explain { max-width:420px; }
details.explain summary { cursor:pointer; color:#475569; background:#EEF2F6; border-radius:999px;
                          padding:3px 10px; font-size:.72rem; font-weight:600; list-style:none; }
details.explain[open] summary { background:var(--accent); color:#FFF; }
.explain-body { background:#1E293B; color:#FFF; border-radius:8px; padding:10px 13px; margin-top:6px;
                font-size:12px; }
.ex-h { font-size:10.5px; font-weight:700; text-transform:uppercase; letter-spacing:.05em;
        color:#93C5FD; margin-top:7px; }
.ex-h:first-child { margin-top:0; }
.tbl-wrap { overflow-x:auto; max-height:560px; overflow-y:auto; }
table.tbl { border-collapse:collapse; width:100%; font-size:12.5px; }
table.tbl th { position:sticky; top:0; background:#F3F6F9; text-align:left; padding:8px 10px;
               font-size:11px; text-transform:uppercase; letter-spacing:.04em; cursor:pointer;
               white-space:nowrap; }
table.tbl th:hover { color:var(--accent); }
table.tbl td { padding:7px 10px; border-bottom:1px solid var(--hairline); white-space:nowrap; }
table.tbl tr:nth-child(odd) td { background:#FBFCFD; }
.tbl-search { border:1px solid var(--hairline); border-radius:6px; padding:4px 8px; font-size:.78rem; }
.tbl-count { color:var(--ink-faint); font-size:.72rem; margin-top:.4rem; }
.empty { color:var(--ink-faint); font-size:.85rem; }
footer { color:var(--ink-faint); font-size:.75rem; padding:1rem 1.6rem 2rem; max-width:1500px; margin:0 auto; }
@media print { nav.toc { display:none; } .card { break-inside:avoid; } }
"""

SCRIPT = """
function filterTable(input){
  const card=input.closest('.card'), q=input.value.toLowerCase();
  let shown=0;
  card.querySelectorAll('tbody tr').forEach(tr=>{
    const hit=tr.innerText.toLowerCase().includes(q);
    tr.style.display=hit?'':'none'; if(hit) shown++;
  });
  card.querySelector('.tbl-count').textContent=shown.toLocaleString()+' rows';
}
document.querySelectorAll('table.tbl th').forEach(th=>{
  th.addEventListener('click',()=>{
    const tbody=th.closest('table').querySelector('tbody');
    const rows=[...tbody.rows];
    const dir=th.dataset.dir==='up'?-1:1;
    th.closest('tr').querySelectorAll('th').forEach(o=>delete o.dataset.dir);
    th.dataset.dir=dir===1?'up':'down';
    const val=r=>r.cells[th.cellIndex].innerText.trim();
    const num=s=>/^-?[0-9][0-9.,]*%?$/.test(s)?parseFloat(s.replace(/,/g,'')):null;
    rows.sort((a,b)=>{
      const x=val(a),y=val(b),nx=num(x),ny=num(y);
      if(nx!==null&&ny!==null) return (nx-ny)*dir;
      return x.localeCompare(y)*dir;
    });
    rows.forEach(r=>tbody.appendChild(r));
  });
});
"""


# ---- Sections ----------------------------------------------------------------------
def _sections(moves, time_range, crane_class, move_types):
    """(anchor, heading, [html blocks]) for each part of the report."""
    start, end = kpis.time_bounds(time_range)
    figures_seen = [0]

    def fig(figure, element_id):
        first = figures_seen[0] == 0
        figures_seen[0] += 1
        return _figure_html(figure, element_id, first)

    out = []

    # Overview
    values, figures = overview.build(moves, data.load_train_visits(), data.load_blocked_moves(), start, end)
    out.append(("overview", "Overview",
                [_kpi_html(values)] + [fig(figures[i], i) for i in
                                       ("ov-throughput", "ov-mix", "ov-status", "ov-category")]))

    # Terminal
    done = kpis.completed(moves).copy()
    done["move_category"] = done["category"]
    chart, summary = terminal._build_chart(done)
    blocks = [fig(chart, "tm-throughput")]
    if summary is not None and not summary.empty:
        hourly = summary.reset_index()
        hourly.columns = [str(c) for c in hourly.columns]
        hourly[hourly.columns[0]] = pd.to_datetime(hourly[hourly.columns[0]]).dt.strftime("%d %b %H:%M")
        blocks.append(_table_html("Throughput by hour", hourly, "completed moves per category"))
    out.append(("terminal", "Terminal throughput", blocks))

    # Moves
    out.append(("moves", "Moves", [fig(moves_page._build_hist(moves), "mv-hist"),
                                   fig(moves_page._build_cycle(moves), "mv-cycle")]))

    # Cranes
    slots = kpis.slot_summary(moves)
    productivity = pd.DataFrame(cranes._crane_productivity(moves))
    out.append(("cranes", "Cranes", [
        _table_html("Per-crane productivity", productivity, "completed-move durations"),
        fig(cranes._build_slots(slots), "cr-slots"),
        _table_html("Horizontal slot movement", pd.DataFrame(cranes._slot_rows(slots)),
                    "bays per completed move; rail crane travel also in metres"),
        fig(cranes._build_modes(cranes._mode_segments(time_range, crane_class)), "cr-modes"),
        fig(cranes._build_throughput(moves), "cr-throughput"),
    ]))

    # Trains
    timings = trains._timings(moves)
    train_moves = kpis.train_move_waits(moves)
    blocks = [_table_html("Train visits", pd.DataFrame(trains._visit_rows(timings)).rename(columns=dict(trains.VISIT_COLS)),
                          "arrival, waits, discharge and load timings of whole trains, also when the time filter cuts through one")]
    if not timings.empty:
        blocks += [fig(trains._build_gantt(timings), "tr-gantt"),
                   fig(trains._build_phases(timings), "tr-phases")]
    blocks += [fig(trains._build_waits(train_moves), "tr-waits"),
               fig(trains._build_cranes(train_moves), "tr-cranes")]
    out.append(("trains", "Trains", blocks))

    # Rail planning
    placement = kpis.rail_placement(moves)
    efficiency = kpis.rail_gantry_efficiency(moves)
    summary = kpis.rail_planning_summary(moves)
    rail_kpis = [
        ("Planning score", f"{summary['placement_score']:.0f}%" if pd.notna(summary["placement_score"]) else "—",
         f"{int(placement['well_placed'].sum()) if len(placement) else 0} of {summary['planned_moves']} well placed"),
        ("Avoidable laden travel", f"{summary['avg_excess_m']:.1f} m" if pd.notna(summary["avg_excess_m"]) else "—",
         f"{summary['total_excess_m']:.0f} m across the plan" if pd.notna(summary["total_excess_m"]) else ""),
        ("Rail crane travel per move", f"{summary['avg_gantry_m_per_move']:.1f} m" if pd.notna(summary["avg_gantry_m_per_move"]) else "—",
         f"{summary['executed_moves']} containers lifted"),
        ("Gantry efficiency", f"{summary['gantry_efficiency']:.0f}%" if pd.notna(summary["gantry_efficiency"]) else "—",
         f"{summary['avoidable_m']:.0f} m avoidable" if pd.notna(summary["avoidable_m"]) else ""),
    ]
    out.append(("rail", "Rail planning", [
        _kpi_html(rail_kpis),
        fig(trains._build_placement(placement), "tr-placement"),
        fig(trains._build_gantry(efficiency), "tr-gantry"),
    ]))

    # Move detail + data quality
    detail_cols = ["move_id", "unit_no", "status", "move_type", "category", "crane_id",
                   "crane_class", "train_visit_id", "source_location", "target_location",
                   "requested_ts", "lifted_ts", "landed_ts",
                   "completed_ts", "duration_minutes", "laden_slots",
                   "reposition_slots", "job_id"]
    detail = moves[[c for c in detail_cols if c in moves.columns]].copy()
    for col in detail.columns:
        if pd.api.types.is_datetime64_any_dtype(detail[col]):
            detail[col] = detail[col].dt.strftime("%d %b %H:%M:%S")
        elif pd.api.types.is_float_dtype(detail[col]):
            detail[col] = detail[col].round(1)
    issues = data.table("integrity_issues")
    quality = (issues.groupby("category").size().reset_index(name="records")
               if not issues.empty else pd.DataFrame())
    out.append(("detail", "Every move in this report", [
        _table_html("Moves", detail, "sortable and searchable — click a heading to sort"),
        _table_html("Data integrity findings", quality,
                    "records the parser could not link or found inconsistent"),
    ]))
    return out


def build_report(time_range=None, crane_class="All", move_types=None, title=f"{config.SITE_NAME} KPI report"):
    """Render the whole report as one HTML string."""
    all_moves = data.load_moves()
    moves = kpis.filter_moves(all_moves, time_range, crane_class, move_types)
    if not time_range:
        # Unfiltered means the whole data window, so rates match the dashboard
        # rather than the span between the first and last completion.
        first, last = data.data_window()
        if first is not None:
            time_range = {"start": first.isoformat(), "end": last.isoformat()}
    start, end = kpis.time_bounds(time_range)
    info = parser_control.dataset_info() or {}
    window = f"{start:%d %b %Y %H:%M} → {end:%d %b %Y %H:%M}" if start is not None else "all data"

    sections = _sections(moves, time_range, crane_class, move_types)
    toc = "".join(f'<a href="#{a}">{_esc(h)}</a>' for a, h, _ in sections)
    body = "".join(f'<h2 class="section" id="{a}">{_esc(h)}</h2>' + "".join(blocks)
                   for a, h, blocks in sections)

    filters = [f"<b>{_esc(window)}</b>"]
    filters.append(f"crane class <b>{_esc(crane_class or 'All')}</b>")
    filters.append("move types <b>" + _esc(", ".join(move_types) if move_types else "all") + "</b>")

    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_esc(title)}</title><style>{STYLE}</style></head>
<body>
<header class="top">
  <h1>{_esc(title)}</h1>
  <div class="meta">{" · ".join(filters)}</div>
  <div class="meta"><b>{len(moves):,}</b> moves in this report of {len(all_moves):,} in the dataset
    · dataset built {_esc(f"{info.get('published'):%d %b %Y %H:%M}" if info.get("published") else "unknown")}
    from <b>{_esc(info.get("files", "?"))}</b> log files
    · exported {dt.datetime.now():%d %b %Y %H:%M}</div>
</header>
<nav class="toc">{toc}</nav>
<main>{body}</main>
<footer>Charts are interactive: hover for values, drag to zoom, double-click to reset.
Tables sort on a heading click and filter with the search box. Generated by the Terminal KPI tool
from {_esc(os.path.basename(config.DB_FILE))}; every number is reproducible by re-parsing the same logs.</footer>
<script>{SCRIPT}</script>
</body></html>"""


def main():
    import argparse
    cli = argparse.ArgumentParser(description="Export the KPI report as standalone HTML")
    cli.add_argument("--out", default="kpi_report.html")
    cli.add_argument("--db", help="DuckDB dataset to report on")
    args = cli.parse_args()
    if args.db:
        config.DB_FILE = os.path.abspath(args.db)
        data.clear_caches()
    if data.data_window()[0] is None:
        raise SystemExit(f"No dataset at {config.DB_FILE}. Run run_parser.py first.")
    html_text = build_report()
    with open(args.out, "w", encoding="utf-8") as fh:
        fh.write(html_text)
    print(f"Wrote {args.out} ({os.path.getsize(args.out) / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
