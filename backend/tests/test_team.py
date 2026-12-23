"""Team manager screen (app/team.py): live queues for the manager."""
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app import main
from app.team import build, complaint_queue, risk_state, sla_risk, trends, workload
from app.tickets import ComplaintAI, ComplaintDecision, Event, StatusChange, Ticket

NOW = datetime(2026, 12, 23, 10, 0, tzinfo=timezone.utc)


def tk(tid, urgency="high", status="new", age_min=60, demo=False, first_response_min=None, history=None, **kw):
    created = NOW - timedelta(minutes=age_min)
    fr = created + timedelta(minutes=first_response_min) if first_response_min is not None else None
    hist = history or ([StatusChange(status="new", at=created)] +
                       ([StatusChange(status=status, at=fr)] if fr and status != "new" else []))
    return Ticket(id=tid, text="x", subject=f"s {tid}", language="he", status=status, urgency=urgency, demo=demo,
                  created_at=created, updated_at=created, first_response_at=fr, status_history=hist, **kw)


# ---------- SLA at risk ----------

def test_fresh_ticket_is_not_at_risk():
    # high: response target 4h; 60 min used
    assert risk_state(tk("T1", age_min=60), NOW) is None


def test_close_to_the_target_is_at_risk():
    r = risk_state(tk("T1", age_min=4 * 60 - 30), NOW)  # 30 min left of 240 (<= 25%)
    assert r["state"] == "at_risk" and r["part"] == "response" and r["left_min"] == 30


def test_over_the_target_is_breached_with_negative_time_left():
    r = risk_state(tk("T1", age_min=5 * 60), NOW)
    assert r["state"] == "breached" and r["left_min"] == -60


def test_missed_response_stays_breached_and_shows_the_resolution_clock():
    # responded after 5h (missed the 4h target); resolution target 24h, 6h used: far from the target
    t = tk("T1", status="open", age_min=6 * 60, first_response_min=5 * 60)
    r = risk_state(t, NOW)
    assert r["state"] == "breached" and r["part"] == "resolution" and r["response_missed"]
    assert r["response_over_min"] == 60  # answered after 5h against a 4h target
    assert r["left_min"] == 24 * 60 - 6 * 60


def test_pending_resolved_and_unclassified_are_left_out():
    assert risk_state(tk("T1", status="pending", age_min=600, first_response_min=10), NOW) is None
    assert risk_state(tk("T2", status="resolved", age_min=600, first_response_min=10,
                         resolved_at=NOW - timedelta(minutes=1)), NOW) is None
    assert risk_state(tk("T3", urgency=None, age_min=6000), NOW) is None


def test_queue_is_sorted_by_time_left_and_counted():
    items = [tk("T1", age_min=4 * 60 - 20), tk("T2", age_min=9 * 60), tk("T3", age_min=30), tk("T4", age_min=5 * 60)]
    q = sla_risk(items, NOW)
    assert [x["id"] for x in q["items"]] == ["T2", "T4", "T1"]
    assert (q["breached"], q["at_risk"]) == (2, 1)


def test_demo_switch():
    items = [tk("T1", age_min=9 * 60), tk("D001", age_min=9 * 60, demo=True)]
    assert [x["id"] for x in build(items, NOW, [], demo=False)["sla_risk"]["items"]] == ["T1"]
    assert len(build(items, NOW, [], demo=True)["sla_risk"]["items"]) == 2


def test_team_endpoint_shape():
    c = TestClient(main.app)
    r = c.get("/team?demo=0")
    assert r.status_code == 200
    d = r.json()
    assert {"breached", "at_risk", "items"} <= set(d["sla_risk"])
    assert c.get("/team?demo=x").status_code == 422


def test_screen_is_routed_and_in_the_nav():
    from pathlib import Path
    fe = Path(__file__).resolve().parents[2] / "frontend"
    app, html = (fe / "app.js").read_text(encoding="utf-8"), (fe / "index.html").read_text(encoding="utf-8")
    assert 'else if (name === "team") viewTeam(root);' in app
    assert 'href="#/team" data-nav="team"' in html


# ---------- complaint decision queue ----------

def flagged(tid, level="possible_complaint", flag_age_min=120, analyzed_age_min=5, decided=False, **kw):
    t = tk(tid, status="open", age_min=flag_age_min + 10, first_response_min=5, **kw)
    t.complaint_ai = ComplaintAI(level=level, at=NOW - timedelta(minutes=analyzed_age_min))
    t.events = [Event(at=NOW - timedelta(minutes=flag_age_min), type="complaint_flag", text="x")]
    if decided:
        t.complaint_decisions = [ComplaintDecision(decision="not_complaint", rationale="r" * 20, by="noa", at=NOW)]
    return t


def test_complaint_queue_lists_undecided_flags_oldest_first():
    items = [flagged("T1", flag_age_min=60), flagged("T2", level="potentially_reportable", flag_age_min=3000),
             flagged("T3", decided=True), tk("T4")]
    q = complaint_queue(items, NOW)
    assert [x["id"] for x in q["items"]] == ["T2", "T1"]
    assert (q["total"], q["reportable"]) == (2, 1)
    assert q["items"][0]["age_min"] == 3000


def test_flag_age_comes_from_the_first_flag_not_the_last_analysis():
    t = flagged("T1", flag_age_min=2000, analyzed_age_min=5)
    t.events.append(Event(at=NOW - timedelta(minutes=30), type="complaint_flag", text="raised"))
    assert complaint_queue([t], NOW)["items"][0]["age_min"] == 2000
    t.events = []  # flagged before the history line existed: falls back to the analysis time
    assert complaint_queue([t], NOW)["items"][0]["age_min"] == 5


def test_complaint_queue_matches_the_inbox_awaiting_filter():
    c = TestClient(main.app)
    team, inbox = c.get("/team?demo=1").json(), c.get("/tickets?complaint=awaiting&demo=1").json()
    assert {x["id"] for x in team["complaints"]["items"]} == {x["id"] for x in inbox}


# ---------- workload per agent ----------

AG = [{"id": "dana", "name": "דנה", "tier": 1, "active": True}, {"id": "noa", "name": "נועה", "tier": 2, "active": True},
      {"id": "old", "name": "ותיק", "tier": 1, "active": False}]


def test_workload_counts_open_tickets_per_agent():
    items = [tk("T1", assigned_to="dana", age_min=60), tk("T2", assigned_to="dana", age_min=5 * 60),
             tk("T3", assigned_to="dana", status="pending", age_min=180, first_response_min=10),
             tk("T4", assigned_to="noa", status="resolved", age_min=60, first_response_min=5,
                resolved_at=NOW - timedelta(minutes=1)),
             tk("T5", age_min=4 * 60 - 20), flagged("T6", assigned_to="noa")]
    w = workload(items, NOW, AG)
    dana = next(r for r in w["agents"] if r["id"] == "dana")
    assert (dana["open"], dana["pending"], dana["breached"], dana["at_risk"]) == (3, 1, 1, 0)
    assert dana["avg_age_min"] == round((60 + 300 + 180) / 3) and dana["oldest_age_min"] == 300
    noa = next(r for r in w["agents"] if r["id"] == "noa")
    assert noa["open"] == 1 and noa["complaints"] == 1  # the resolved one is not on her desk
    assert w["unassigned"]["open"] == 1 and w["unassigned"]["at_risk"] == 1
    assert [r["id"] for r in w["agents"]] == ["dana", "noa"]  # inactive with nothing open is left out
    assert w["open"] == 5


def test_inactive_agent_with_open_tickets_stays_visible():
    w = workload([tk("T1", assigned_to="old")], NOW, AG)
    assert any(r["id"] == "old" and r["open"] == 1 for r in w["agents"])


def test_workload_drills_list_the_same_tickets():
    c = TestClient(main.app)
    w = c.get("/team?demo=1").json()["workload"]
    for r in w["agents"] + [w["unassigned"]]:
        q = "&".join(f"{k}={v}" for k, v in r["drill_open"].items())
        assert len(c.get(f"/tickets?{q}&demo=1").json()) == r["open"]
        q = "&".join(f"{k}={v}" for k, v in r["drill_breached"].items())
        assert len(c.get(f"/tickets?{q}&demo=1").json()) == r["breached"]


# ---------- trends by site and version ----------

def opened(tid, days_ago, site="מרכז רפואי הדרים", version="4.2.1"):
    return tk(tid, age_min=days_ago * 1440 + 30, requester_site=site, product_version=version)


def test_trend_windows_count_and_flag_a_rise():
    items = [opened(f"A{i}", 7 * w + 1) for w in range(1, 5) for i in range(1)]  # one a week for 4 weeks
    items += [opened(f"B{i}", 1) for i in range(4)]                              # four in the newest week
    items += [opened(f"C{i}", 3, site="Riverside Heart Institute", version="4.1.2") for i in range(2)]
    d = trends(items, NOW)
    assert len(d["weeks"]) == 8 and d["weeks"][-1]["to"] == "2026-12-23"
    s = {r["key"]: r for r in d["sites"]}
    h = s["מרכז רפואי הדרים"]
    assert h["weeks"][-5:] == [1, 1, 1, 1, 4] and h["base_avg"] == 1.0 and h["rising"] and h["change_pct"] == 300
    assert not s["Riverside Heart Institute"]["rising"]  # 2 is below the minimum of 3
    assert d["sites"][0]["key"] == "מרכז רפואי הדרים"     # rising first
    assert [r["key"] for r in d["versions"]] == ["4.2.1", "4.1.2"]


def test_trend_ignores_old_tickets_and_puts_unknown_version_last():
    d = trends([opened("A1", 80), opened("A2", 2, version=""), opened("A3", 2, version="4.2.3")], NOW)
    assert [r["key"] for r in d["versions"]] == ["4.2.3", "unknown"]
    assert sum(sum(r["weeks"]) for r in d["sites"]) == 2


def test_trend_drill_opens_the_newest_week():
    d = trends([opened("A1", 1)], NOW)
    assert d["sites"][0]["drill"] == {"site": "מרכז רפואי הדרים", "from": "2026-12-17", "to": "2026-12-23"}


def test_missed_response_is_listed_with_the_breaches_and_unanswered_counts_up():
    late = tk("T1", status="open", age_min=6 * 60, first_response_min=5 * 60)   # 18h left on resolution
    soon = tk("T2", age_min=4 * 60 - 20)                                         # 20 min left on response
    waiting = tk("T3", age_min=5 * 60)                                           # no response yet, 1h over
    q = sla_risk([soon, late, waiting], NOW)
    assert [x["id"] for x in q["items"]] == ["T3", "T1", "T2"]
    assert q["items"][0]["response_over_min"] == 60 and q["items"][2]["response_over_min"] is None
