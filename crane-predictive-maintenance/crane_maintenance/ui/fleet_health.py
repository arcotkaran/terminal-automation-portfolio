"""One health card per machine."""

from html import escape

import streamlit as st

from .. import health
from .common import GRID_COLUMNS, PageData

COLOURS = {
    health.ACTION_REQUIRED: "#d9534f",
    health.WARNING: "#d08700",
    health.HEALTHY: "#2e9e5b",
    health.NO_DATA: "#888888",
}


def _ring(position: str, score: float | None) -> str:
    colour = COLOURS[health.status_of(score)]
    return (f'<div class="ring {position}" style="background: '
            f'conic-gradient({colour} {(score or 0) * 100:.0f}%, rgba(128,128,128,0.3) 0)"></div>')


def _percent(score: float | None) -> str:
    return "no tasks" if score is None else f"{score:.0%}"


def _card(name: str, result: health.Health) -> str:
    overall = "N/A" if result.overall is None else f"{result.overall * 10:.1f}/10"
    return (
        f'<div class="card health"><b>{escape(name)}</b>'
        f'<div class="rings">{_ring("outer", result.service)}{_ring("inner", result.inspection)}</div>'
        f'<b style="color:{COLOURS[result.status]}">{result.status}</b><br>'
        f'<small>Overall {overall} · {result.overdue} overdue<br>'
        f'Service {_percent(result.service)} · Inspection {_percent(result.inspection)}</small></div>'
    )


def render(data: PageData) -> None:
    st.header("Fleet Health")
    st.caption("Average share of the service allowance still left. Outer ring: services. Inner ring: inspections. "
               "An average can hide one late task, so each card also counts overdue tasks.")
    for title, machines in (("Cranes", data.fleet.cranes), ("Spreaders", data.fleet.spreaders)):
        st.subheader(title)
        columns = st.columns(GRID_COLUMNS)
        for i, entity in enumerate(machines):
            mine = data.predictions[(data.predictions["entity_type"] == entity.entity_type)
                                    & (data.predictions["entity_id"] == entity.system_id)]
            columns[i % GRID_COLUMNS].markdown(_card(entity.name, health.summarise(mine)), unsafe_allow_html=True)
