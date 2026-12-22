"""The three pages that list due work: upcoming, overdue and grouped."""

import streamlit as st

from ..planner import group_services
from .common import PageData, format_date, show_predictions


def render_upcoming(data: PageData) -> None:
    st.header("Upcoming Maintenance")
    days = st.slider("Show services due within (days)", 7, 180, 60, 1, key="overview_days")
    due = data.predictions[data.predictions["days_remaining"].between(0, days)]
    if due.empty:
        st.success(f"No services are due within the next {days} days.")
    else:
        show_predictions(due.sort_values("days_remaining"), height=600)


def render_overdue(data: PageData) -> None:
    st.header("Overdue Services")
    overdue = data.predictions[data.predictions["days_remaining"] < 0]
    if overdue.empty:
        st.success("No services are overdue.")
    else:
        st.caption("'No record' means the task was never logged, so its true due date is unknown.")
        show_predictions(overdue.sort_values("days_remaining"), height=600)


def render_planner(data: PageData) -> None:
    st.header("Smart Planner")
    window = st.slider("Group services due within (days)", 3, 45, 14, 1, key="planner_days")
    groups = group_services(data.predictions, window)
    if not groups:
        st.info("No services fall close enough together to be grouped.")
        return
    st.caption(f"{len(groups)} possible combined visits")
    for name, tasks in groups:
        with st.expander(f"{name}: {len(tasks)} tasks from {format_date(tasks['predicted_date'].iloc[0])}"):
            show_predictions(tasks, with_entity=False)
