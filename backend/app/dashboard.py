"""Team manager dashboard: shared ticket filters and the numbers behind the dashboard screen.

See docs/DASHBOARD_SPEC.md. Every number except "open now" counts the tickets opened in the date range.
Days follow Israel time. The SLA rules are in app/sla.py.
"""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Iterable, Optional
from zoneinfo import ZoneInfo

from . import complaints
from .evaluation import is_evaluation
from .sla import ticket_sla
from .versions import vkey

IL = ZoneInfo("Asia/Jerusalem")
OPEN_STATUSES = ("new", "open", "pending", "escalated")
ACTIVE_STATUSES = ("new", "open", "pending")
URGENCIES = ("critical", "high", "medium", "low")
GROUNDED = ("answered", "partial")


@dataclass
class Filters:
    status: Optional[str] = None       # a status, or "active" (new + open + pending), or "open_now" (+ escalated)
    urgency: Optional[str] = None
    category: Optional[str] = None     # a category or "unclassified"
    assigned_to: Optional[str] = None  # an agent id or "none"
    opened_by: Optional[str] = None
    site: Optional[str] = None
    version: Optional[str] = None      # a product version, or "unknown" (no version on the ticket)
    channel: Optional[str] = None
    language: Optional[str] = None
    answer_status: Optional[str] = None
    escalated: Optional[bool] = None   # True: was handed to Tier 2
    sla: Optional[str] = None          # "breached" or "met"
    date_from: Optional[date] = None   # created on or after (Israel day)
    date_to: Optional[date] = None     # created on or before (Israel day)
    resolved_from: Optional[date] = None
    resolved_to: Optional[date] = None
    demo: bool = True                  # include the demo history
    q: str = ""
    resolution: Optional[str] = None   # a resolution code, or "none" (resolved without a documented resolution)
    complaint: Optional[str] = None    # flagged | awaiting | reportable | decided (app/complaints.py)
    reply: Optional[str] = None        # what became of the model's draft: as_is | edited | discarded (app/reply_outcome.py)
    evaluation: Optional[bool] = None  # True: only the evaluation set, False: without it (app/evaluation.py)


def il_day(dt: datetime) -> date:
    return dt.astimezone(IL).date()


def day_start(d: date) -> datetime:
    return datetime.combine(d, time.min, tzinfo=IL)


def sla_of(t, now: datetime) -> dict:
    return ticket_sla(t.urgency, t.created_at, t.first_response_at, t.resolved_at, t.status_history, now)


def matches(t, f: Filters, now: datetime, dates: bool = True) -> bool:
    """dates=False ignores the created-date range (used for "open now")."""
    if not f.demo and t.demo:
        return False
    if f.status:
        if f.status == "active":
            if t.status not in ACTIVE_STATUSES:
                return False
        elif f.status == "open_now":
            if t.status not in OPEN_STATUSES:
                return False
        elif t.status != f.status:
            return False
    if f.urgency and (t.urgency or "unclassified") != f.urgency:
        return False
    if f.category and (t.category or "unclassified") != f.category:
        return False
    if f.assigned_to and t.assigned_to != ("" if f.assigned_to == "none" else f.assigned_to):
        return False
    if f.opened_by and t.opened_by != f.opened_by:
        return False
    if f.site and t.requester_site != f.site:
        return False
    if f.version and (t.product_version or "unknown") != f.version:
        return False
    if f.channel and t.channel != f.channel:
        return False
    if f.language and t.language != f.language:
        return False
    if f.answer_status and t.answer_status != f.answer_status:
        return False
    if f.resolution and (t.resolution_code or "none") != f.resolution:
        return False
    if f.escalated is not None and (t.escalation is not None) != f.escalated:
        return False
    if f.complaint and not complaints.matches(t, f.complaint):
        return False
    if f.reply and (t.reply_outcome.outcome if t.reply_outcome else None) != f.reply:
        return False
    if f.evaluation is not None and is_evaluation(t) != f.evaluation:
        return False
    if dates:
        d = il_day(t.created_at)
        if (f.date_from and d < f.date_from) or (f.date_to and d > f.date_to):
            return False
    if f.resolved_from or f.resolved_to:
        if not t.resolved_at:
            return False
        d = il_day(t.resolved_at)
        if (f.resolved_from and d < f.resolved_from) or (f.resolved_to and d > f.resolved_to):
            return False
    if f.sla and sla_of(t, now)["overall"] != f.sla:
        return False
    if f.q and f.q.lower() not in " ".join((t.text, t.id, t.requester, t.requester_phone, t.requester_email,
                                            t.requester_site)).lower():
        return False
    return True


REPLY_OUTCOMES = ("as_is", "edited", "discarded")


def _reply_summary(in_range: list, f: "Filters", drill) -> dict:
    """AI reliability: of the resolved tickets in range whose draft was judged (app/reply_outcome.py), how many
    went out as the model wrote them, were edited or were discarded, overall and by category and by version."""
    judged = [t for t in in_range if t.reply_outcome is not None]

    def counts(items: list) -> dict:
        c = _count(t.reply_outcome.outcome for t in items)
        n = len(items)
        return {"judged": n, **{k: c.get(k, 0) for k in REPLY_OUTCOMES},
                **{f"{k}_pct": _pct(c.get(k, 0), n) for k in REPLY_OUTCOMES}}

    def grouped(key, field: str, order) -> list[dict]:
        groups: dict[str, list] = {}
        for t in judged:
            groups.setdefault(key(t), []).append(t)
        rows = [{"key": k, **counts(v), **{f"drill_{o}": drill(**{field: k, "reply": o}) for o in REPLY_OUTCOMES}}
                for k, v in groups.items()]
        return sorted(rows, key=order)

    # resolved tickets with a model draft that closed before outcomes were recorded: not judged, shown as a count
    resolved = [t for t in in_range if t.status == "resolved" and t.answer_status and t.answer_status != "clinical"]
    return {**counts(judged), "not_judged": sum(1 for t in resolved if t.reply_outcome is None),
            **{f"drill_{o}": drill(reply=o) for o in REPLY_OUTCOMES},
            "by_category": grouped(lambda t: t.category or "unclassified", "category", lambda r: (-r["judged"], r["key"])),
            "by_version": grouped(lambda t: t.product_version or "unknown", "version",
                                  lambda r: (r["key"] == "unknown", vkey(r["key"]) if r["key"] != "unknown" else ()))}


def _complaint_summary(in_range: list, drill) -> dict:
    """Possible regulatory complaints in range (app/complaints.py): how many the AI flagged, how many still wait for
    a Tier 2 decision, how many were decided as reportable; and how often the people agreed with the flag."""
    flagged = [t for t in in_range if complaints.flagged(t)]
    decided_flagged = [t for t in flagged if t.complaint_decisions]
    confirmed = sum(1 for t in decided_flagged if complaints.last_decision(t) != "not_complaint")
    missed = sum(1 for t in in_range if not complaints.flagged(t) and complaints.last_decision(t) in (
        "complaint_reportable", "complaint_not_reportable"))
    return {
        "flagged": len(flagged), "drill_flagged": drill(complaint="flagged"),
        "awaiting": sum(1 for t in flagged if not t.complaint_decisions), "drill_awaiting": drill(complaint="awaiting"),
        "reportable": sum(1 for t in in_range if complaints.state_of(t) == "reportable"),
        "drill_reportable": drill(complaint="reportable"),
        "decided_flagged": len(decided_flagged), "confirmed": confirmed,
        "confirmed_pct": _pct(confirmed, len(decided_flagged)),
        "missed": missed,  # decided as a complaint by a person though the AI did not flag it
    }


DRILL_FIELDS = ("status", "urgency", "category", "assigned_to", "opened_by", "site", "version", "channel", "language",
                "answer_status", "escalated", "sla", "date_from", "date_to", "resolved_from", "resolved_to", "resolution",
                "complaint", "reply", "evaluation")
QUERY_NAMES = {"date_from": "from", "date_to": "to"}


def params_of(f: Filters) -> dict:
    """The inbox query (GET /tickets) that lists exactly the tickets these filters match. The demo switch and the
    search box are the inbox's own, so they are left out."""
    out = {}
    for k in DRILL_FIELDS:
        v = getattr(f, k)
        if v is None or v == "":
            continue
        if isinstance(v, bool):
            v = "1" if v else "0"
        elif isinstance(v, date):
            v = v.isoformat()
        out[QUERY_NAMES.get(k, k)] = v
    return out


def with_(f: Filters, **over) -> Filters:
    return Filters(**{**f.__dict__, **over})


def _pct(part: int, whole: int) -> Optional[float]:
    return round(100 * part / whole, 1) if whole else None


def _avg(values: list[float]) -> Optional[float]:
    return round(sum(values) / len(values), 1) if values else None


def _count(items: Iterable[str]) -> dict:
    out: dict[str, int] = {}
    for k in items:
        out[k] = out.get(k, 0) + 1
    return out


def _sla_summary(tickets, now) -> dict:
    met = breached = 0
    resp = []
    for t in tickets:
        s = sla_of(t, now)
        met += s["overall"] == "met"
        breached += s["overall"] == "breached"
        if s["response_min"] is not None:
            resp.append(s["response_min"])
    return {"met": met, "breached": breached, "pct": _pct(met, met + breached), "avg_first_response_min": _avg(resp)}


def _left_out(in_range: list, all_tickets: list, f: Filters, now: datetime) -> dict:
    """The evaluation tickets that SLA, first response and open-now leave out, with the inbox query behind each."""
    in_range_ev = [t for t in in_range if is_evaluation(t)]
    f_open = with_(f, date_from=None, date_to=None, status="open_now", evaluation=True)
    return {"in_range": len(in_range_ev), "drill_in_range": params_of(with_(f, evaluation=True)),
            "open_now": sum(1 for t in all_tickets if matches(t, f_open, now)), "drill_open_now": params_of(f_open)}


def series(all_tickets, f: Filters, start: date, end: date, now: datetime) -> dict:
    """Opened (by created day) and resolved (by resolution day) per day, or per week past 31 days.
    Weeks start on Sunday (Israel)."""
    days = (end - start).days + 1
    unit = "day" if days <= 31 else "week"
    if unit == "week":
        first = start - timedelta(days=(start.weekday() + 1) % 7)
    else:
        first = start
    step = timedelta(days=1 if unit == "day" else 7)
    buckets = []
    b = first
    while b <= end:
        buckets.append({"start": b.isoformat(), "end": min(b + step - timedelta(days=1), end).isoformat(),
                        "opened": 0, "resolved": 0})
        b += step

    def idx(d: date) -> Optional[int]:
        if d < start or d > end:
            return None
        return (d - first).days // step.days

    no_dates = Filters(**{**f.__dict__, "date_from": None, "date_to": None})
    for t in all_tickets:
        if not matches(t, no_dates, now, dates=False):
            continue
        i = idx(il_day(t.created_at))
        if i is not None:
            buckets[i]["opened"] += 1
        if t.resolved_at:
            i = idx(il_day(t.resolved_at))
            if i is not None:
                buckets[i]["resolved"] += 1
    if buckets:
        buckets[0]["start"] = max(date.fromisoformat(buckets[0]["start"]), start).isoformat()
    return {"unit": unit, "points": buckets}


def build(all_tickets: list, f: Filters, now: datetime, agents: list[dict]) -> dict:
    """Every clickable number comes with "drill": the inbox query that lists exactly the tickets behind it.
    tests/test_drill.py checks that GET /tickets with each drill returns that many tickets."""
    today = il_day(now)
    start = f.date_from or today - timedelta(days=29)
    end = f.date_to or today
    # the complaint filter is the inbox's own: the dashboard shows the complaint numbers as a card instead
    f = with_(f, date_from=start, date_to=end, complaint=None)
    in_range = [t for t in all_tickets if matches(t, f, now)]
    # "Open now" ignores the date range and the status filter: it is a status of its own.
    f_open = with_(f, date_from=None, date_to=None, status="open_now")
    # SLA, first response and open-now leave the evaluation set out, as the team screen does (app/evaluation.py),
    # unless the evaluation filter is set on purpose. The other numbers still count those tickets: they did come
    # in, and they hold the model's real answers (demo answers are written ahead, without the model).
    ops = f.evaluation is None
    f_open = with_(f_open, evaluation=False) if ops else f_open
    f_ops = with_(f, evaluation=False) if ops else f
    open_now = [t for t in all_tickets if matches(t, f_open, now)]
    in_ops = [t for t in in_range if matches(t, f_ops, now)]
    sla = _sla_summary(in_ops, now)
    escalated = sum(1 for t in in_range if t.escalation is not None)

    def drill(**over) -> Optional[dict]:
        """None when the clicked value clashes with a dashboard filter (say a row for Yossi while the
        dashboard shows Dana): the number is 0 there and there is nothing to open."""
        for k, v in over.items():
            current = getattr(f, k)
            if k not in ("date_from", "date_to") and current not in (None, "") and v != current:
                return None
        return params_of(with_(f, **over))

    by_urgency = _count(t.urgency or "unclassified" for t in in_range)
    by_category = sorted(_count(t.category or "unclassified" for t in in_range).items(), key=lambda kv: -kv[1])
    sites = sorted(_count(t.requester_site for t in in_range if t.requester_site).items(), key=lambda kv: -kv[1])
    # oldest version first, tickets without a version ("unknown") last
    by_version = sorted(_count(t.product_version or "unknown" for t in in_range).items(),
                        key=lambda kv: (kv[0] == "unknown", vkey(kv[0]) if kv[0] != "unknown" else ()))

    # How the resolved tickets in range were resolved; "none" = closed before the resolution was required.
    # Under a status filter other than "resolved" there is nothing resolved to break down.
    by_resolution = sorted(_count(t.resolution_code or "none" for t in in_range if t.status == "resolved").items(),
                           key=lambda kv: (kv[0] == "none", -kv[1])) if f.status in (None, "resolved") else []

    agent_rows = []
    for a in agents:
        mine = [t for t in in_range if t.assigned_to == a["id"]]
        s = _sla_summary([t for t in in_ops if t.assigned_to == a["id"]], now)
        # Under a status filter other than "resolved" there is nothing resolved to show, and no link.
        can_resolve = f.status in (None, "resolved")
        agent_rows.append({"id": a["id"], "name": a["name"], "tier": a["tier"],
                           "total": len(mine), "drill_total": drill(assigned_to=a["id"]),
                           "open_now": sum(1 for t in open_now if t.assigned_to == a["id"]),
                           "drill_open": None if f.assigned_to not in (None, a["id"]) else params_of(with_(f_open, assigned_to=a["id"])),
                           "resolved": sum(1 for t in mine if t.status == "resolved") if can_resolve else 0,
                           "drill_resolved": drill(assigned_to=a["id"], status="resolved") if can_resolve and f.status is None
                           else drill(assigned_to=a["id"]) if can_resolve else None,
                           "sla_pct": s["pct"], "breached": s["breached"],
                           "avg_first_response_min": s["avg_first_response_min"]})

    analyzed = [t for t in in_range if t.answer_status]
    coverage = _count(t.answer_status for t in analyzed)
    rated = [t for t in in_range if t.feedback.helpful is not None]
    closed = [t for t in analyzed if t.status == "resolved" or t.escalation is not None]
    routed = {"suggested_and_escalated": 0, "suggested_not_escalated": 0, "escalated_not_suggested": 0,
              "neither": 0}
    for t in closed:
        sug, esc = t.escalation_suggested is not None, t.escalation is not None
        key = ("suggested_and_escalated" if esc else "suggested_not_escalated") if sug else \
              ("escalated_not_suggested" if esc else "neither")
        routed[key] += 1
    agree = routed["suggested_and_escalated"] + routed["neither"]
    nid = sorted(_count(t.category or "unclassified" for t in analyzed if t.answer_status == "not_in_docs").items(),
                 key=lambda kv: -kv[1])

    pts = series(all_tickets, f, start, end, now)
    for p in pts["points"]:
        p["drill_opened"] = drill(date_from=date.fromisoformat(p["start"]), date_to=date.fromisoformat(p["end"]))
        p["drill_resolved"] = drill(date_from=None, date_to=None, resolved_from=date.fromisoformat(p["start"]),
                                    resolved_to=date.fromisoformat(p["end"]))

    return {
        "range": {"from": start.isoformat(), "to": end.isoformat()},
        "total": len(in_range),
        "drill_total": drill(),
        "kpis": {
            "open_now": len(open_now), "drill_open_now": params_of(f_open),
            "sla_pct": sla["pct"], "sla_met": sla["met"], "sla_breached": sla["breached"],
            "drill_sla_breached": drill(sla="breached", **({"evaluation": False} if ops else {})),
            "avg_first_response_min": sla["avg_first_response_min"],
            "escalation_pct": _pct(escalated, len(in_range)), "escalated": escalated,
            "drill_escalated": drill(escalated=True),
        },
        "series": pts,
        "by_urgency": [{"key": k, "count": by_urgency.get(k, 0), "drill": drill(urgency=k)}
                       for k in (*URGENCIES, "unclassified") if by_urgency.get(k, 0) or k != "unclassified"],
        "by_category": [{"key": k, "count": n, "drill": drill(category=k)} for k, n in by_category],
        "top_sites": [{"key": k, "count": n, "drill": drill(site=k)} for k, n in sites[:8]],
        "by_version": [{"key": k, "count": n, "drill": drill(version=k)} for k, n in by_version],
        "by_resolution": [{"key": k, "count": n, "drill": drill(status="resolved", resolution=k)} for k, n in by_resolution],
        "agents": agent_rows,
        "evaluation_left_out": _left_out(in_range, all_tickets, f, now) if ops else None,
        "complaints": _complaint_summary(in_range, drill),
        "ai": {
            "analyzed": len(analyzed),
            "coverage": coverage,
            "grounded_pct": _pct(sum(coverage.get(k, 0) for k in GROUNDED), len(analyzed)),
            "not_in_docs_pct": _pct(coverage.get("not_in_docs", 0), len(analyzed)),
            "not_in_docs": coverage.get("not_in_docs", 0),
            "drill_not_in_docs": drill(answer_status="not_in_docs"),
            "rated": len(rated),
            "helpful_pct": _pct(sum(1 for t in rated if t.feedback.helpful), len(rated)),
            "routing": {**routed, "closed": len(closed), "agreement_pct": _pct(agree, len(closed))},
            "replies": _reply_summary(in_range, f, drill),
            "not_in_docs_by_category": [{"key": k, "count": n, "drill": drill(answer_status="not_in_docs", category=k)}
                                        for k, n in nid[:5]],
        },
    }
