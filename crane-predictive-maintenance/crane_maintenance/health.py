"""Health scores for the fleet overview."""

from dataclasses import dataclass

import pandas as pd

ACTION_REQUIRED = "Action required"
WARNING = "Warning"
HEALTHY = "Healthy"
NO_DATA = "No data"


@dataclass(frozen=True)
class Health:
    service: float | None      # mean share of allowance left, 0-1; None = no tasks
    inspection: float | None
    overall: float | None
    status: str
    overdue: int


def status_of(score: float | None) -> str:
    if score is None:
        return NO_DATA
    if score <= 0.25:
        return ACTION_REQUIRED
    if score <= 0.6:
        return WARNING
    return HEALTHY


def summarise(predictions: pd.DataFrame) -> Health:
    """Health of one machine.

    The status follows the weaker of the two groups, and a machine with an
    overdue task is never called healthy, however good its average is.
    """
    def mean(kind: str) -> float | None:
        scores = predictions.loc[predictions["kind"] == kind, "remaining_fraction"].dropna()
        return None if scores.empty else float(scores.mean())

    service, inspection = mean("service"), mean("inspection")
    # Test for None, not for truth: 0.0 means "everything is overdue".
    known = [s for s in (service, inspection) if s is not None]
    status = status_of(min(known) if known else None)
    overdue = int((predictions["days_remaining"] < 0).sum())
    if overdue and status == HEALTHY:
        status = WARNING
    return Health(
        service=service,
        inspection=inspection,
        overall=sum(known) / len(known) if known else None,
        status=status,
        overdue=overdue,
    )
