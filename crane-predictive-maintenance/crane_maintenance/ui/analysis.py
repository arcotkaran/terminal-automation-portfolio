"""One task on one machine: forecast, what-if limit and usage history."""

from datetime import datetime

import altair as alt
import pandas as pd
import streamlit as st

from .. import database, prediction_engine
from ..config import DATE_FORMAT
from ..fleet import CRANE, SPREADER, Entity
from .common import PageData, format_date, pick_task


def _warn_on_conflict(entity: Entity, data: PageData) -> None:
    for spreader_id, crane_ids in database.find_spreader_conflicts().items():
        involved = crane_ids if entity.entity_type == CRANE else [spreader_id]
        if entity.system_id in involved:
            cranes = " and ".join(data.fleet.name_of(CRANE, c) for c in crane_ids)
            st.warning(f"Data conflict: {cranes} report the same spreader, {data.fleet.name_of(SPREADER, spreader_id)}. "
                       "Spreader forecasts may be wrong until this is fixed.")


def _history_chart(history: pd.DataFrame, logs: pd.DataFrame, unit: str) -> alt.LayerChart:
    usage = alt.Chart(history).mark_line(interpolate="step-after", point=alt.OverlayMarkDef(size=20)).encode(
        x=alt.X("timestamp:T", title="Time"),
        y=alt.Y("usage:Q", title=f"Usage total ({unit})", scale=alt.Scale(zero=False)),
        tooltip=[alt.Tooltip("timestamp:T", title="Time", format="%d/%m/%y %H:%M"),
                 alt.Tooltip("usage:Q", title="Usage", format=",.0f")],
    )
    services = alt.Chart(logs.assign(event="Logged service")).mark_rule(strokeDash=[5, 5], size=2).encode(
        x="service_date:T",
        color=alt.Color("event:N", title=None, scale=alt.Scale(domain=["Logged service"], range=["#d9534f"])),
        tooltip=[alt.Tooltip("service_date:T", title="Service date", format=DATE_FORMAT),
                 alt.Tooltip("serviced_at_value:Q", title="Usage at service", format=",.0f"),
                 alt.Tooltip("serviced_by:N", title="Serviced by")],
    )
    return alt.layer(usage, services).interactive()


def render(data: PageData) -> None:
    st.sidebar.header("Selection")
    entity = data.fleet.get(st.sidebar.selectbox("Crane or spreader", data.fleet.names, key="analysis_entity"))
    task_id = pick_task(entity, data.catalogue, "analysis", st.sidebar)
    task = data.catalogue.loc[task_id]
    unit = task["unit"]
    usage_based = prediction_engine.is_usage_based(task)

    st.header(f"{entity.name}: {task['action_required']}")
    _warn_on_conflict(entity, data)

    history = pd.DataFrame(columns=["timestamp", "usage"])
    custom_limit = None
    if usage_based:
        history = prediction_engine.get_usage_history(entity.entity_type, entity.system_id, task["tag_name"])
        st.sidebar.subheader("What-if")
        custom_limit = st.sidebar.number_input(
            f"Service limit ({unit})", min_value=1.0, value=float(task["service_limit"]),
            step=max(1.0, float(task["service_limit"]) / 20), key=f"limit_{entity.name}_{task_id}")

    now = datetime.now()
    last_service = database.get_last_services().get((entity.entity_type, entity.system_id, task_id))
    stored = prediction_engine.is_stored(entity.entity_type, entity.system_id, database.get_current_carriers())
    if stored and usage_based:
        st.info("No crane reports this spreader now, so its usage stands still. "
                "The usage date assumes that it goes back to work today.")
    result = prediction_engine.forecast(task, history, last_service, now, custom_limit, stored)

    allowance = []
    if result["service_limit"]:
        allowance.append(f"{result['service_limit']:,.0f} {unit}")
    if result["service_interval_days"]:
        allowance.append(f"{result['service_interval_days']:.0f} days")

    columns = st.columns([2, 3, 2, 2])
    columns[0].metric("Last serviced", format_date(result["last_service_date"]) if last_service else "No record")
    columns[1].metric("Service every", " or ".join(allowance))
    if usage_based:
        columns[2].metric("Used since service", f"{result['current_value']:,.0f} {unit}")
        columns[3].metric("Average per day", f"{result['avg_daily_usage']:,.1f} {unit}")
    else:
        columns[2].metric("Days since service", (now - result["last_service_date"]).days if last_service else "N/A")
    if result["remaining_fraction"] is not None:
        st.progress(1 - result["remaining_fraction"], text="Allowance used")

    columns = st.columns(4)
    columns[0].metric("Predicted service date", format_date(result["predicted_date"]))
    columns[1].metric("Days remaining", "N/A" if result["days_remaining"] is None else result["days_remaining"])
    columns[2].metric("Reason", result["due_reason"] or "N/A")
    columns[3].metric("Estimated duration", "N/A" if pd.isna(task["duration_hours"]) else f"{task['duration_hours']:g} h")

    if result["predicted_date"] is None:
        st.warning("No forecast is possible: this machine has no recorded usage for this counter.")
    if not usage_based:
        st.info("This task depends on time only, so there is no usage history to show.")
    elif not history.empty:
        st.subheader(f"Usage history: {task['tag_name']}")
        logs = database.get_service_logs()
        mine = logs[(logs["entity_type"] == entity.entity_type) & (logs["entity_id"] == entity.system_id)
                    & (logs["task_id"] == task_id)]
        st.altair_chart(_history_chart(history, mine, unit), use_container_width=True)
