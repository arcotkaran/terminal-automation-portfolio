"""Groups upcoming services on the same machine into one visit."""

import pandas as pd


def group_services(predictions: pd.DataFrame, window_days: int) -> list[tuple[str, pd.DataFrame]]:
    """Return (machine name, tasks) for every group of two or more tasks.

    All tasks in a group fall within window_days of the group's first task.
    """
    upcoming = predictions[predictions["days_remaining"] >= 0].sort_values("predicted_date")
    groups = []
    for name, tasks in upcoming.groupby("entity_name"):
        group_ids, start, current = [], None, -1
        for due in tasks["predicted_date"]:
            if start is None or due - start > pd.Timedelta(days=window_days):
                start, current = due, current + 1
            group_ids.append(current)
        groups += [(name, group) for _, group in tasks.groupby(group_ids) if len(group) > 1]
    return groups
