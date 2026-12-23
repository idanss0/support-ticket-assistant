"""Team manager tools (the "ניהול צוות" screen): what needs the manager's action now.

The dashboard (app/dashboard.py) answers "how did we do in a date range". This screen answers "what do I act on
this morning": queues of live tickets, each row linking to its ticket. See docs/wiki/decisions.md 20.

- sla_risk: open tickets whose SLA clock is already over or close to it, the closest first.
"""
from datetime import datetime
from typing import Optional

from .sla import TARGETS, ticket_clock

# Tickets that wait on the customer ("pending") are left out: their clock is paused (app/sla.py).
RISK_STATUSES = ("new", "open", "escalated")
RISK_SHARE = 0.25   # "at risk" = the part that runs now has used 75% of its target or more


def clock(t, now: datetime) -> Optional[dict]:
    return ticket_clock(t.urgency, t.created_at, t.first_response_at, t.resolved_at, t.status_history, now, t.status)


def risk_state(t, now: datetime) -> Optional[dict]:
    """None when the ticket is not at risk. Otherwise {state: breached | at_risk, part, left_min, target_min}.
    A ticket counts as breached when either part is already over (a missed first response stays missed),
    and its row then shows the part that runs now, so the manager sees what can still be saved."""
    if t.status not in RISK_STATUSES or t.urgency not in TARGETS:
        return None
    c = clock(t, now)
    if not c or not c["next"]:
        return None
    part = c[c["next"]]
    left = part["left_min"]
    if c["overall"] == "breached":
        state = "breached"
    elif left is not None and left <= part["target_min"] * RISK_SHARE:
        state = "at_risk"
    else:
        return None
    return {"state": state, "part": c["next"], "left_min": left, "target_min": part["target_min"],
            "response_missed": c["response"]["state"] == "breached"}


def _row(t, r: dict) -> dict:
    return {"id": t.id, "subject": t.subject, "status": t.status, "urgency": t.urgency, "category": t.category,
            "requester_site": t.requester_site, "assigned_to": t.assigned_to, "demo": t.demo,
            "created_at": t.created_at.isoformat(), **r}


def sla_risk(tickets: list, now: datetime) -> dict:
    """Open tickets over their SLA or close to it, the least time left first (most overdue at the top)."""
    rows = []
    for t in tickets:
        r = risk_state(t, now)
        if r:
            rows.append(_row(t, r))
    rows.sort(key=lambda x: (x["left_min"], x["id"]))
    return {"breached": sum(1 for x in rows if x["state"] == "breached"),
            "at_risk": sum(1 for x in rows if x["state"] == "at_risk"),
            "risk_share": RISK_SHARE, "items": rows}


def build(tickets: list, now: datetime, agents: list[dict], demo: bool = True) -> dict:
    pool = [t for t in tickets if demo or not t.demo]
    return {"at": now.isoformat(), "sla_risk": sla_risk(pool, now)}
