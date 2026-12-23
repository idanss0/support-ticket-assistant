"""Team manager tools (the "ניהול צוות" screen): what needs the manager's action now.

The dashboard (app/dashboard.py) answers "how did we do in a date range". This screen answers "what do I act on
this morning": queues of live tickets, each row linking to its ticket. See docs/wiki/decisions.md 20.

- sla_risk: open tickets whose SLA clock is already over or close to it, the closest first.
- workload: per agent, the open tickets now: how many, how old, how many over SLA or close to it.
- trends: tickets opened per site and per product version in the last 8 weeks, with a rise flag.
- complaint_queue: tickets flagged as a possible complaint that no Tier 2 agent has decided yet, oldest flag first.
"""
from datetime import date, datetime, timedelta
from typing import Optional

from . import complaints
from .dashboard import OPEN_STATUSES, Filters, il_day, params_of
from .evaluation import is_evaluation
from .versions import vkey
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
    resp = c["response"]
    missed = resp["state"] == "breached"
    return {"state": state, "part": c["next"], "left_min": left, "target_min": part["target_min"],
            "response_missed": missed,
            # how far past its target the first response came (or, with none yet, how far past it is now)
            "response_over_min": max(0, resp["used_min"] - resp["target_min"]) if missed else None}


# Demo tickets near their target, re-placed on every server start (TicketStore.place_demo_at_risk), so the
# "at risk" count is never empty only because the demo history has aged. They drift as time passes: the first
# one crosses its target within hours, so a restart (or a deploy) just before a demo resets them.
DEMO_AT_RISK_USED = (0.80, 0.87, 0.93)   # share of the running part's target already used


def demo_at_risk_shifts(tickets: list, now: datetime) -> list[tuple]:
    """(ticket, delta): how far to move every time on a few open demo tickets so that each has used the share
    above of its resolution target. Candidates: open demo tickets whose first response was in time, never
    paused (no pending step), lowest id first, so the same tickets are chosen on every start. A ticket whose
    last recorded step would land after now is skipped."""
    out = []
    shares = list(DEMO_AT_RISK_USED)
    for t in sorted((x for x in tickets if x.demo and x.status == "open" and x.urgency in TARGETS
                     and x.first_response_at and not x.escalation), key=lambda x: x.id):
        if not shares:
            break
        if any(s.status == "pending" for s in t.status_history):
            continue
        c = clock(t, now)
        if not c or c["response"]["state"] != "met":
            continue
        target = TARGETS[t.urgency][1]
        used = shares[0] * target
        delta = (now - timedelta(minutes=used)) - t.created_at
        last = max([t.updated_at, t.first_response_at] + [s.at for s in t.status_history] + [e.at for e in t.events])
        if last + delta > now:
            continue
        shares.pop(0)
        out.append((t, delta))
    return out


def _row(t, r: dict) -> dict:
    return {"id": t.id, "subject": t.subject, "status": t.status, "urgency": t.urgency, "category": t.category,
            "requester_site": t.requester_site, "assigned_to": t.assigned_to, "demo": t.demo,
            "created_at": t.created_at.isoformat(), **r}


def left_out(tickets: list, now: datetime) -> dict:
    """The open evaluation tickets that the SLA queue and the workload leave out (app/evaluation.py), with the
    inbox query behind the count, so the screen can say what it does not count and open those tickets."""
    ev = [t for t in tickets if t.status in OPEN_STATUSES and is_evaluation(t)]
    return {"count": len(ev), "breached": sum(1 for t in ev if (clock(t, now) or {}).get("overall") == "breached"),
            "drill": params_of(Filters(status="open_now", evaluation=True))}


def sla_risk(tickets: list, now: datetime) -> dict:
    """Open tickets over their SLA or close to it, the least time left first (most overdue at the top).
    The evaluation set is left out and counted on its own (left_out)."""
    rows = []
    for t in tickets:
        r = None if is_evaluation(t) else risk_state(t, now)
        if r:
            rows.append(_row(t, r))
    # over SLA first (a missed first response counts even while the resolution clock still has time), then the
    # least time left
    rows.sort(key=lambda x: (x["state"] != "breached", x["left_min"], x["id"]))
    return {"breached": sum(1 for x in rows if x["state"] == "breached"),
            "at_risk": sum(1 for x in rows if x["state"] == "at_risk"),
            "risk_share": RISK_SHARE, "items": rows, "evaluation_left_out": left_out(tickets, now)}


def _age_min(t, now: datetime) -> float:
    return max(0.0, (now - t.created_at).total_seconds() / 60)


def workload(tickets: list, now: datetime, agents: list[dict]) -> dict:
    """One row per agent with open tickets or active, plus a row for open tickets nobody owns. "Open" is every
    status but resolved (pending included: the ticket is still on the agent's desk, though its clock is paused).
    Each count carries the inbox query behind it, like the dashboard's numbers (app/dashboard.py)."""
    open_ = [t for t in tickets if t.status in OPEN_STATUSES and not is_evaluation(t)]

    def row(aid: str, name: str, tier: Optional[int], active: bool) -> dict:
        mine = [t for t in open_ if t.assigned_to == aid]
        risk = [risk_state(t, now) for t in mine]
        ages = [_age_min(t, now) for t in mine]
        key = aid or "none"
        return {"id": aid, "name": name, "tier": tier, "active": active, "open": len(mine),
                "drill_open": params_of(Filters(status="open_now", assigned_to=key, evaluation=False)),
                "pending": sum(1 for t in mine if t.status == "pending"),
                "escalated": sum(1 for t in mine if t.status == "escalated"),
                "avg_age_min": round(sum(ages) / len(ages)) if ages else None,
                "oldest_age_min": round(max(ages)) if ages else None,
                # over SLA, pending included, so the number matches its inbox list (sla=breached)
                "breached": sum(1 for t in mine if (clock(t, now) or {}).get("overall") == "breached"),
                "drill_breached": params_of(Filters(status="open_now", assigned_to=key, sla="breached",
                                                   evaluation=False)),
                "at_risk": sum(1 for r in risk if r and r["state"] == "at_risk"),
                "complaints": sum(1 for t in mine if complaints.state_of(t) == "awaiting")}

    rows = [row(a["id"], a["name"], a["tier"], a.get("active", True)) for a in agents]
    rows = [r for r in rows if r["active"] or r["open"]]
    rows.sort(key=lambda r: (-r["open"], r["name"]))
    known = {a["id"] for a in agents}
    unassigned = row("", "", None, True)
    # tickets assigned to an id no longer in the agents list count as unassigned here: nobody can act on them
    stray = [t for t in open_ if t.assigned_to and t.assigned_to not in known]
    return {"open": len(open_), "agents": rows, "unassigned": unassigned, "unknown_agent": len(stray),
            "evaluation_left_out": left_out(tickets, now)}


WEEKS = 8           # rolling 7-day windows, the newest ends today (Israel day)
BASE_WEEKS = 4      # the rise is measured against the average of the 4 windows before the newest
RISE_MIN = 3        # at least 3 tickets in the newest window
RISE_RATIO = 1.5    # and at least 1.5 times the average before it (and 2 more than it)


def _windows(today: date) -> list[tuple[date, date]]:
    """Oldest first. Rolling windows rather than calendar weeks, so the newest is always a full 7 days."""
    return [(today - timedelta(days=7 * i + 6), today - timedelta(days=7 * i)) for i in range(WEEKS - 1, -1, -1)]


def _trend_rows(tickets: list, key, wins: list, field: str) -> list[dict]:
    first = wins[0][0]
    counts: dict[str, list[int]] = {}
    for t in tickets:
        k = key(t)
        d = il_day(t.created_at)
        if d < first or d > wins[-1][1]:
            continue
        i = (d - first).days // 7
        counts.setdefault(k, [0] * WEEKS)[i] += 1
    rows = []
    for k, c in counts.items():
        base = sum(c[-1 - BASE_WEEKS:-1]) / BASE_WEEKS
        last = c[-1]
        rising = last >= RISE_MIN and last >= RISE_RATIO * base and last - base >= 2
        lo, hi = wins[-1]
        rows.append({"key": k, "weeks": c, "last": last, "base_avg": round(base, 1), "rising": rising,
                     "change_pct": round(100 * (last - base) / base) if base else None,
                     "drill": params_of(Filters(**{field: k}, date_from=lo, date_to=hi))})
    return rows


def trends(tickets: list, now: datetime) -> dict:
    """Tickets opened per site and per product version, per rolling week. A rise in one version can be a bug
    before it spreads; it can also just mean more sites moved to that version, which the screen says."""
    wins = _windows(il_day(now))
    sites = _trend_rows([t for t in tickets if t.requester_site], lambda t: t.requester_site, wins, "site")
    sites.sort(key=lambda r: (not r["rising"], -r["last"], -sum(r["weeks"]), r["key"]))
    versions = _trend_rows(tickets, lambda t: t.product_version or "unknown", wins, "version")
    def newest_first(r):
        try:
            return (0, tuple(-x for x in vkey(r["key"])))
        except ValueError:  # "unknown" (no version on the ticket) last
            return (1, ())
    versions.sort(key=newest_first)
    return {"weeks": [{"from": a.isoformat(), "to": b.isoformat()} for a, b in wins],
            "rule": {"min": RISE_MIN, "ratio": RISE_RATIO, "base_weeks": BASE_WEEKS},
            "sites": sites[:10], "sites_total": len(sites), "versions": versions}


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
            "workload": workload(pool, now, agents), "trends": trends(pool, now), "complaints": complaint_queue(pool, now)}
