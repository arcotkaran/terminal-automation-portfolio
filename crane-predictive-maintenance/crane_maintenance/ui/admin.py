"""Login and everything that changes data."""

from datetime import datetime, time, timedelta

import pandas as pd
import streamlit as st

from .. import auth, database, plan_import, prediction_engine
from .common import PageData, pick_task, service_log_table, window_table


def _finish(kind: str, message: str) -> None:
    """Show a message after a rerun, so tables and forecasts are already up to date."""
    st.session_state.admin_message = (kind, message)
    st.rerun()


def _login() -> None:
    with st.form("login"):
        username = st.text_input("Admin username")
        password = st.text_input("Admin password", type="password")
        if st.form_submit_button("Log in"):
            if auth.verify_admin(username, password):
                st.session_state.admin_user = username
                st.rerun()
            st.error("Too many attempts. Wait a minute and try again." if auth.is_locked(username)
                     else "Incorrect username or password.")


def _delete_section(title: str, options: dict[int, str], delete, key: str) -> None:
    with st.expander(title):
        chosen = st.multiselect("Select", list(options), format_func=options.get, key=f"{key}_select")
        if st.button("Delete selected", type="primary", key=f"{key}_button", disabled=not chosen):
            try:
                deleted = delete(chosen)
            except ValueError as error:
                st.error(str(error))
            else:
                _finish("success", f"Deleted {deleted} item(s).")


def _service_records(data: PageData) -> None:
    st.subheader("Log a completed service")
    left, right = st.columns(2)
    entity = data.fleet.get(left.selectbox("Crane or spreader", data.fleet.names, key="log_entity"))
    task_id = pick_task(entity, data.catalogue, "log", left)
    task = data.catalogue.loc[task_id]

    today = datetime.now().date()
    day = right.date_input("Date of service", today, max_value=today, key="log_date")
    hours = right.number_input("Duration (hours)", min_value=0.0, step=0.5, key=f"log_hours_{task_id}",
                               value=0.0 if pd.isna(task["duration_hours"]) else float(task["duration_hours"]))
    value = None
    if prediction_engine.is_usage_based(task):
        history = prediction_engine.get_usage_history(entity.entity_type, entity.system_id, task["tag_name"])
        reading = prediction_engine.usage_at(history, datetime.combine(day, time.max)) or 0.0
        value = right.number_input(
            f"Usage total at service ({task['unit']})", min_value=0.0, value=reading, format="%.1f",
            key=f"log_value_{entity.name}_{task_id}_{day}",
            help="Filled in from the last reading on or before that date.")
    if st.button("Log service", type="primary"):
        database.log_service(entity.system_id, entity.entity_type, task_id, day, value,
                             st.session_state.admin_user, hours)
        _finish("success", f"Service logged for {entity.name}.")

    st.divider()
    st.subheader("Existing records")
    table = service_log_table(database.get_service_logs(), data)
    st.dataframe(table.drop(columns="id"), use_container_width=True, hide_index=True)
    options = {r.id: f"{r.id}: {r.Machine}, {r.Task}, {r.Date}" for r in table.itertuples()}
    _delete_section("Delete service records", options, database.delete_service_logs, "delete_logs")


def _add_window(data: PageData) -> None:
    now = datetime.now().replace(minute=0, second=0, microsecond=0)
    later = now + timedelta(hours=4)
    with st.form("add_window"):
        names = st.multiselect("Cranes or spreaders", data.fleet.names, key="window_machines")
        left, right = st.columns(2)
        service_type = left.text_input("Service type", placeholder="e.g. Planned, Repair, Inspection")
        task = right.text_input("Task")
        notes = st.text_area("Notes")
        left, right = st.columns(2)
        start = datetime.combine(left.date_input("From date", now), left.time_input("From time", now, step=1800))
        end = datetime.combine(right.date_input("To date", later), right.time_input("To time", later, step=1800))
        submitted = st.form_submit_button("Add window")
    if not submitted:
        return
    if not names:
        st.warning("Select at least one crane or spreader.")
        return
    if end <= start:
        st.warning("The window must end after it starts.")
        return
    skipped = [
        entity.name for entity in map(data.fleet.get, names)
        if not database.add_maintenance_window(entity.system_id, entity.entity_type, start, end,
                                               service_type or None, task or None, notes or None)
    ]
    message = f"Added {len(names) - len(skipped)} window(s)."
    if skipped:
        message += f" Skipped because they overlap another window: {', '.join(skipped)}."
    _finish("warning" if skipped else "success", message)


def _import_plan(data: PageData) -> None:
    file = st.file_uploader("Maintenance plan (CSV)", type="csv", help=(
        f"Required columns: {', '.join(plan_import.REQUIRED_COLUMNS)}. "
        f"Optional: {', '.join(plan_import.OPTIONAL_COLUMNS)}."))
    if file is None:
        return
    try:
        plan = plan_import.read_plan(file)
    except ValueError as error:  # includes pandas parser and encoding errors
        st.error(f"This file cannot be read: {error}")
        return
    result = plan_import.validate_plan(plan, data.fleet, database.get_maintenance_windows())
    if result.valid:
        st.write(f"**Ready to import: {len(result.valid)}**")
        st.dataframe(result.valid, use_container_width=True)
        if st.button("Import valid rows", type="primary"):
            # Overlaps are checked again here: someone may have booked in the meantime.
            added = sum(database.add_maintenance_window(**{k: v for k, v in row.items() if k != "name"})
                        for row in result.valid)
            _finish("success", f"Imported {added} of {len(result.valid)} window(s).")
    for title, rows in (("Duplicates, skipped", result.duplicates), ("Rows with errors", result.errors)):
        if rows:
            st.write(f"**{title}: {len(rows)}**")
            st.dataframe(rows, use_container_width=True)


def _maintenance_windows(data: PageData) -> None:
    st.subheader("Add a maintenance window")
    _add_window(data)
    st.divider()
    st.subheader("Import a plan")
    _import_plan(data)
    st.divider()
    st.subheader("Existing windows")
    table = window_table(database.get_maintenance_windows(), data)
    st.dataframe(table.drop(columns="id"), use_container_width=True, hide_index=True)
    options = {r.id: f"{r.id}: {r.Machine}, {r.From}" for r in table.itertuples()}
    _delete_section("Delete windows", options, database.delete_maintenance_windows, "delete_windows")


def _users(data: PageData) -> None:
    st.subheader("Create a user")
    with st.form("add_user"):
        username = st.text_input("Username")
        password = st.text_input("Password", type="password", help=f"At least {auth.MIN_PASSWORD_LENGTH} characters.")
        confirm = st.text_input("Confirm password", type="password")
        role = st.selectbox("Role", auth.ROLES)
        submitted = st.form_submit_button("Create user")
    if submitted:
        try:
            if password != confirm:
                raise ValueError("The passwords do not match")
            auth.create_user(username, password, role)
        except ValueError as error:
            st.error(str(error))
        else:
            _finish("success", f"User '{username.strip()}' created.")

    st.divider()
    st.subheader("Existing users")
    users = database.get_users()
    st.dataframe(users.drop(columns="id"), use_container_width=True, hide_index=True)
    others = users[users["username"] != st.session_state.admin_user]
    _delete_section("Delete users", dict(zip(others["id"], others["username"])), database.delete_users, "delete_users")


AREAS = {"Service records": _service_records, "Maintenance windows": _maintenance_windows, "Users": _users}


def render(data: PageData) -> None:
    st.header("Admin")
    if not auth.is_admin(st.session_state.get("admin_user")):
        st.session_state.pop("admin_user", None)
        _login()
        return

    left, right = st.columns([5, 1])
    left.write(f"Logged in as **{st.session_state.admin_user}**")
    if right.button("Log out"):
        del st.session_state.admin_user
        st.rerun()
    if "admin_message" in st.session_state:
        kind, message = st.session_state.pop("admin_message")
        (st.success if kind == "success" else st.warning)(message)

    AREAS[st.radio("Area", list(AREAS), horizontal=True, key="admin_area")](data)
