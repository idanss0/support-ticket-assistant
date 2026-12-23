"""Team manager tools (the "ניהול צוות" screen): what needs the manager's action now.

The dashboard (app/dashboard.py) answers "how did we do in a date range". This screen answers "what do I act on
this morning": queues of live tickets, each row linking to its ticket. See docs/wiki/decisions.md 20.

- sla_risk: open tickets whose SLA clock is already over or close to it, the closest first.
- workload: per agent, the open tickets now: how many, how old, how many over SLA or close to it.
- complaint_queue: tickets flagged as a possible complaint that no Tier 2 agent has decided yet, oldest flag first.
"""
from datetime import datetime
from typing import Optional

from . import complaints
from .dashboard import OPEN_STATUSES, Filters, params_of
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


def _age_min(t, now: datetime) -> float:
    return max(0.0, (now - t.created_at).total_seconds() / 60)


def workload(tickets: list, now: datetime, agents: list[dict]) -> dict:
    """One row per agent with open tickets or active, plus a row for open tickets nobody owns. "Open" is every
    status but resolved (pending included: the ticket is still on the agent's desk, though its clock is paused).
    Each count carries the inbox query behind it, like the dashboard's numbers (app/dashboard.py)."""
    open_ = [t for t in tickets if t.status in OPEN_STATUSES]

    def row(aid: str, name: str, tier: Optional[int], active: bool) -> dict:
        mine = [t for t in open_ if t.assigned_to == aid]
        risk = [risk_state(t, now) for t in mine]
        ages = [_age_min(t, now) for t in mine]
        key = aid or "none"
        return {"id": aid, "name": name, "tier": tier, "active": active, "open": len(mine),
                "drill_open": params_of(Filters(status="open_now", assigned_to=key)),
                "pending": sum(1 for t in mine if t.status == "pending"),
                "escalated": sum(1 for t in mine if t.status == "escalated"),
                "avg_age_min": round(sum(ages) / len(ages)) if ages else None,
                "oldest_age_min": round(max(ages)) if ages else None,
                # over SLA, pending included, so the number matches its inbox list (sla=breached)
                "breached": sum(1 for t in mine if (clock(t, now) or {}).get("overall") == "breached"),
                "drill_breached": params_of(Filters(status="open_now", assigned_to=key, sla="breached")),
                "at_risk": sum(1 for r in risk if r and r["state"] == "at_risk"),
                "complaints": sum(1 for t in mine if complaints.state_of(t) == "awaiting")}

    rows = [row(a["id"], a["name"], a["tier"], a.get("active", True)) for a in agents]
    rows = [r for r in rows if r["active"] or r["open"]]
    rows.sort(key=lambda r: (-r["open"], r["name"]))
    known = {a["id"] for a in agents}
    unassigned = row("", "", None, True)
    # tickets assigned to an id no longer in the agents list count as unassigned here: nobody can act on them
    stray = [t for t in open_ if t.assigned_to and t.assigned_to not in known]
    return {"open": len(open_), "agents": rows, "unassigned": unassigned, "unknown_agent": len(stray)}


def flagged_at(t) -> datetime:
    """When the ticket was first flagged: the first flag line in its history. complaint_ai.at is reset on every
    analysis, so it is only the fallback (tickets flagged before the history line existed)."""
    times = [e.at for e in t.events if e.type == "complaint_flag"]
    return min(times) if times else t.complaint_ai.at


def complaint_queue(tickets: list, now: datetime) -> dict:
    """Possible complaints waiting for a Tier 2 decision (app/complaints.py), the oldest flag first. A flagged
    ticket can't be resolved without a decision, so every row here is still open."""
    rows = []
    for t in tickets:
        if complaints.state_of(t) != "awaiting":
            continue
        at = flagged_at(t)
        c = t.complaint_ai
        rows.append({"id": t.id, "subject": t.subject, "status": t.status, "urgency": t.urgency, "demo": t.demo,
                     "requester_site": t.requester_site, "assigned_to": t.assigned_to, "level": c.level,
                     "patient_impact": c.patient_impact, "flagged_at": at.isoformat(),
                     "age_min": max(0, round((now - at).total_seconds() / 60))})
    rows.sort(key=lambda x: (-x["age_min"], x["id"]))
    return {"total": len(rows), "reportable": sum(1 for x in rows if x["level"] == "potentially_reportable"),
            "items": rows}


def build(tickets: list, now: datetime, agents: list[dict], demo: bool = True) -> dict:
    pool = [t for t in tickets if demo or not t.demo]
    return {"at": now.isoformat(), "sla_risk": sla_risk(pool, now),
            "workload": workload(pool, now, agents), "complaints": complaint_queue(pool, now)}
