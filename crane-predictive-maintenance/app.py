"""Streamlit entry point: streamlit run app.py"""

import streamlit as st

from crane_maintenance import database, prediction_engine
from crane_maintenance.fleet import load_fleet
from crane_maintenance.ui import admin, analysis, fleet_health, records, schedule, spreaders
from crane_maintenance.ui.common import PageData, apply_style

PAGES = {
    "Fleet Health": fleet_health.render,
    "Detailed Analysis": analysis.render,
    "Spreader Movement": spreaders.render,
    "Maintenance Overview": schedule.render_upcoming,
    "Overdue Services": schedule.render_overdue,
    "Smart Planner": schedule.render_planner,
    "Maintenance Records": records.render,
    "Admin": admin.render,
}


def main() -> None:
    st.set_page_config(page_title="Crane & Spreader Maintenance", page_icon="🏗️", layout="wide")
    apply_style()
    st.title("🏗️ Crane & Spreader Maintenance Dashboard")

    database.init_db()
    if not database.has_stats():
        st.info("The database is empty. Run `python generate_demo_data.py --force` and reload this page.")
        st.stop()

    fleet = load_fleet()
    catalogue = prediction_engine.load_service_catalogue()
    data = PageData(fleet, catalogue, prediction_engine.get_predictions(fleet, catalogue))

    page = st.radio("Page", list(PAGES), key="page", horizontal=True, label_visibility="collapsed")
    PAGES[page](data)


if __name__ == "__main__":  # also true under "streamlit run"
    main()
