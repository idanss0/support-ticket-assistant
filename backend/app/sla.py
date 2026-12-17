"""SLA clock for the team manager dashboard (docs/DASHBOARD_SPEC.md).

Counted 24/7 in calendar time and paused while the ticket waits on the customer (status "pending").
First response = the first time the ticket leaves "new". Resolution = the move to "resolved".
"""
from datetime import datetime
from typing import Optional

# urgency -> (first response, resolution), in minutes. The defaults of docs/DASHBOARD_SPEC.md; the live
# targets (TARGETS) can be changed in the settings screen (app/admin.py) and are kept in the database.
DEFAULT_TARGETS = {
    "critical": (60, 8 * 60),
    "high": (4 * 60, 24 * 60),
    "medium": (8 * 60, 3 * 24 * 60),
    "low": (24 * 60, 5 * 24 * 60),
}
TARGETS = dict(DEFAULT_TARGETS)


def set_targets(targets: dict) -> None:
    """Replace the live targets in place (every reader of TARGETS sees the change). Past tickets are judged
    by the current targets too: the dashboard recalculates its history."""
    TARGETS.clear()
    TARGETS.update({u: (int(r), int(s)) for u, (r, s) in targets.items()})
PAUSED = {"pending"}


def _get(step, key):
    return step[key] if isinstance(step, dict) else getattr(step, key)


def active_minutes(history, start: datetime, end: datetime) -> float:
    """Minutes between start and end, minus the time the ticket spent in a paused status.
    history: status changes in time order, each with status and at (dicts or objects)."""
    if end <= start:
        return 0.0
    steps = sorted(history, key=lambda s: _get(s, "at"))
    paused = 0.0
    for i, s in enumerate(steps):
        if _get(s, "status") not in PAUSED:
            continue
        a = max(_get(s, "at"), start)
        b = min(_get(steps[i + 1], "at") if i + 1 < len(steps) else end, end)
        if b > a:
            paused += (b - a).total_seconds()
    return max(0.0, ((end - start).total_seconds() - paused) / 60)


def ticket_sla(urgency: Optional[str], created: datetime, first_response: Optional[datetime],
               resolved: Optional[datetime], history, now: datetime) -> dict:
    """response / resolution: met | breached | running; overall: met | breached | running | n/a."""
    if urgency not in TARGETS:
        return {"response": "n/a", "resolution": "n/a", "overall": "n/a", "response_min": None, "resolution_min": None}
    resp_target, res_target = TARGETS[urgency]

    def part(done: Optional[datetime], target: int):
        mins = active_minutes(history, created, done or now)
        if done:
            return ("met" if mins <= target else "breached"), mins
        return ("breached" if mins > target else "running"), None

    response, response_min = part(first_response, resp_target)
    resolution, resolution_min = part(resolved, res_target)
    if "breached" in (response, resolution):
        overall = "breached"
    elif response == "met" and resolution == "met":
        overall = "met"
    else:
        overall = "running"
    return {"response": response, "resolution": resolution, "overall": overall,
            "response_min": response_min, "resolution_min": resolution_min}
