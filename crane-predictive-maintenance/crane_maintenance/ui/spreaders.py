"""Where every spreader is and has been."""

from html import escape

import altair as alt
import streamlit as st

from .. import database
from ..fleet import CRANE
from .common import GRID_COLUMNS, PageData, format_date


def render(data: PageData) -> None:
    st.header("Spreader Movement")
    carriers = database.get_current_carriers()
    columns = st.columns(GRID_COLUMNS)
    for i, spreader in enumerate(data.fleet.spreaders):
        history = database.get_spreader_location_history(spreader.system_id)
        location, last_seen, status = "N/A", "N/A", "No history"
        if not history.empty:
            location = data.fleet.name_of(CRANE, history.loc[0, "crane_id"])
            last_seen, status = format_date(history.loc[0, "to_date"]), "Not on a crane now"
        cranes = carriers.get(spreader.system_id, [])
        clash = len(cranes) > 1
        if clash:
            status = "Conflict: reported by " + " and ".join(
                data.fleet.name_of(CRANE, c) for c in cranes)
        elif cranes:
            status = "In use"
        with columns[i % GRID_COLUMNS]:
            st.markdown(
                f'<div class="card{" conflict" if clash else ""}"><b>{escape(spreader.name)}</b><br>'
                f'Last crane: {escape(location)}<br><small>Last seen {last_seen}<br>{escape(status)}</small></div>',
                unsafe_allow_html=True)
            if st.button("View timeline", key=f"view_{spreader.name}"):
                st.session_state.selected_spreader = spreader.name

    st.divider()
    selected = data.fleet.get(st.session_state.get("selected_spreader", ""))
    if selected is None:
        st.info("Click 'View timeline' on a card to see where that spreader has been.")
        return
    st.subheader(f"Movement history of {selected.name}")
    history = database.get_spreader_location_history(selected.system_id)
    if history.empty:
        st.warning("No history found.")
        return
    history["Crane"] = [data.fleet.name_of(CRANE, c) for c in history["crane_id"]]
    st.altair_chart(
        alt.Chart(history).mark_bar(cornerRadius=4, height=22).encode(
            x=alt.X("from_date:T", title="Time"), x2="to_date:T", y=alt.Y("Crane:N"),
            color=alt.Color("Crane:N", legend=None),
            tooltip=["Crane", alt.Tooltip("from_date:T", title="From", format="%d/%m/%y %H:%M"),
                     alt.Tooltip("to_date:T", title="To", format="%d/%m/%y %H:%M"),
                     alt.Tooltip("duration_days:Q", title="Days", format=".1f")],
        ).properties(height=alt.Step(36)),
        use_container_width=True)
    st.dataframe(
        history[["Crane", "from_date", "to_date", "duration_days"]], use_container_width=True, hide_index=True,
        column_config={
            "from_date": st.column_config.DatetimeColumn("From", format="DD/MM/YYYY HH:mm"),
            "to_date": st.column_config.DatetimeColumn("To", format="DD/MM/YYYY HH:mm"),
            "duration_days": st.column_config.NumberColumn("Duration (days)", format="%.1f"),
        })
