"""Pieces shared by the pages."""

from dataclasses import dataclass

import pandas as pd
import streamlit as st

from ..config import DATE_FORMAT, DATETIME_FORMAT
from ..fleet import Entity, Fleet

GRID_COLUMNS = 4

# Semi-transparent greys, so the same rules work in the light and dark theme.
STYLE = """
<style>
[data-testid="stMetric"], .card {
    background: rgba(128, 128, 128, 0.10);
    border: 1px solid rgba(128, 128, 128, 0.35);
    border-radius: 12px;
    padding: 16px;
}
[data-testid="stMetricValue"] { font-size: 1.5rem; }
.card { margin-bottom: 12px; }
.card.conflict { border: 2px solid #d9534f; }
.health { text-align: center; }
.rings { position: relative; width: 130px; height: 130px; margin: 12px auto; }
.ring {
    position: absolute;
    border-radius: 50%;
    -webkit-mask: radial-gradient(farthest-side, transparent calc(100% - 17px), #000 calc(100% - 16px));
    mask: radial-gradient(farthest-side, transparent calc(100% - 17px), #000 calc(100% - 16px));
}
.ring.outer { inset: 0; }
.ring.inner { inset: 24px; }
</style>
"""


@dataclass(frozen=True)
class PageData:
    fleet: Fleet
    catalogue: pd.DataFrame
    predictions: pd.DataFrame


def apply_style() -> None:
    st.markdown(STYLE, unsafe_allow_html=True)


def format_date(value) -> str:
    return "N/A" if pd.isna(value) else value.strftime(DATE_FORMAT)


def show_predictions(df: pd.DataFrame, height: int | None = None, with_entity: bool = True) -> None:
    columns = {"action_required": "Task", "predicted_date": "Due date",
               "days_remaining": "Days remaining", "due_reason": "Reason"}
    if with_entity:
        columns = {"entity_name": "Machine", **columns}
    table = df[list(columns)].rename(columns=columns)
    table["Due date"] = table["Due date"].dt.strftime(DATE_FORMAT)
    st.dataframe(table, use_container_width=True, hide_index=True, height=height)


def service_log_table(logs: pd.DataFrame, data: PageData) -> pd.DataFrame:
    """Service log with readable names. Keeps the id column for deletions."""
    return pd.DataFrame({
        "id": logs["id"],
        "Machine": [data.fleet.name_of(t, i) for t, i in zip(logs["entity_type"], logs["entity_id"])],
        "Task": logs["task_id"].map(data.catalogue["action_required"]).fillna(logs["task_id"]),
        "Date": logs["service_date"].dt.strftime(DATE_FORMAT),
        "Usage at service": logs["serviced_at_value"],
        "Duration (h)": logs["duration_hours"],
        "Serviced by": logs["serviced_by"],
    })


def window_table(windows: pd.DataFrame, data: PageData) -> pd.DataFrame:
    return pd.DataFrame({
        "id": windows["id"],
        "Machine": [data.fleet.name_of(t, i) for t, i in zip(windows["entity_type"], windows["entity_id"])],
        "From": windows["from_datetime"].dt.strftime(DATETIME_FORMAT),
        "To": windows["to_datetime"].dt.strftime(DATETIME_FORMAT),
        "Service type": windows["service_type"],
        "Task": windows["task_description"],
        "Notes": windows["notes"],
    })


def pick_task(entity: Entity, catalogue: pd.DataFrame, key: str, container=st) -> str:
    """Category, then component, then task. Only tasks for this kind of machine are offered."""
    tasks = catalogue[catalogue["entity_type"] == entity.entity_type]
    category = container.selectbox("Category", sorted(tasks["category"].unique()), key=f"{key}_category")
    tasks = tasks[tasks["category"] == category]
    component = container.selectbox("Component", sorted(tasks["component"].unique()), key=f"{key}_component")
    tasks = tasks[tasks["component"] == component].sort_values("action_required")
    return container.selectbox("Service or inspection", list(tasks.index), key=f"{key}_task",
                               format_func=catalogue["action_required"].to_dict().get)
