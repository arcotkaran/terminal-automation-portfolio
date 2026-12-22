"""Read-only service log and maintenance windows."""

import streamlit as st

from .. import database
from .common import PageData, service_log_table, window_table


def render(data: PageData) -> None:
    st.header("Maintenance Records")
    view = st.radio("View", ["Service log", "Maintenance windows"], horizontal=True, key="records_view",
                    label_visibility="collapsed")
    if view == "Service log":
        table = service_log_table(database.get_service_logs(), data).drop(columns="id")
        for column, box in zip(("Machine", "Task"), st.columns(2)):
            chosen = box.multiselect(f"{column} (empty = all)", sorted(table[column].unique()), key=f"records_{column}")
            if chosen:
                table = table[table[column].isin(chosen)]
    else:
        table = window_table(database.get_maintenance_windows(), data).drop(columns="id")
    if table.empty:
        st.info("Nothing to show.")
    else:
        st.dataframe(table, use_container_width=True, hide_index=True, height=600)
