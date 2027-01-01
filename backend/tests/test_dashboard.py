"""Dashboard (docs/DASHBOARD_SPEC.md): status history, demo history, filters and the /dashboard numbers."""
import re
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app import main
from app.dashboard import Filters, build, il_day, matches
from app.demo import SITES, generate
from app.admin import DEFAULT_AGENTS as AGENTS
from app.tickets import MAX_TICKETS, Ticket, TicketStore

NOW = datetime(2026, 12, 17, 10, 0, tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def demo():
    return generate(NOW)


# ---------- status history ----------

def test_set_status_tracks_first_response_and_resolution():
    s = TicketStore()
    t = s.create("המערכת איטית מאוד", opened_by="dana")
    assert [h.status for h in t.status_history] == ["new"] and t.first_response_at is None
    s.set_status(t, "pending")
    first = t.first_response_at
    assert first is not None
    s.set_status(t, "resolved")
    assert t.resolved_at is not None
    s.set_status(t, "open")  # reopened: no resolution time, first response stays
    assert t.resolved_at is None and t.first_response_at == first
    assert [h.status for h in t.status_history] == ["new", "pending", "resolved", "open"]


def test_escalation_counts_as_first_response():
    s = TicketStore()
    t = s.create("Workstation freezes on export", opened_by="dana")
    s.add_escalation(t, "bug_suspected", "", "x")
    assert t.status == "escalated" and t.first_response_at == t.escalation.at


def test_older_tickets_get_a_history():
    s = TicketStore()
    c, u = NOW - timedelta(days=2), NOW - timedelta(days=1)
    for tid, status in (("T90", "resolved"), ("T91", "new")):
        s._tickets[tid] = Ticket(id=tid, text="x", subject="x", language="en", status=status, created_at=c, updated_at=u)
    assert s.backfill_status_history() == 2
    done, new = s.get("T90"), s.get("T91")
    assert [(h.status, h.at) for h in done.status_history] == [("new", c), ("resolved", u)]
    assert done.first_response_at == u and done.resolved_at == u
    assert [h.status for h in new.status_history] == ["new"] and new.first_response_at is None
    assert s.backfill_status_history() == 0


# ---------- demo history ----------

def test_demo_history_shape(demo):
    assert len(demo) == 400 and len({t.id for t in demo}) == 400
    assert all(re.fullmatch(r"D\d{3}", t.id) and t.demo and not t.sample for t in demo)
    assert min(t.created_at for t in demo) >= NOW - timedelta(days=181)
    assert max(t.created_at for t in demo) <= NOW
    statuses = {t.status for t in demo}
    assert {"resolved", "open"} <= statuses
    assert any(t.escalation for t in demo) and any(t.feedback.helpful is not None for t in demo)
    assert any(h.status == "pending" for t in demo for h in t.status_history)


def test_demo_history_is_fictional_and_never_from_the_model(demo):
    sites = {s[0] for s in SITES}
    for t in demo:
        assert t.model == "demo" and t.analyzed_at is not None
        assert t.answer.startswith(("תשובת דמו", "Demo answer"))
        assert t.requester_site in sites
        assert t.requester_email.endswith(".example")
        assert re.fullmatch(r"0\d-000-\d{4}|555-01\d\d", t.requester_phone)
        assert t.opened_by in {"dana", "yossi", "maya"}
        if t.escalation:
            assert t.assigned_to in {"omer", "lior"}
        if t.category == "clinical_question":
            assert t.answer_status == "clinical"
        # the history is in time order and nothing is in the future
        ats = [h.at for h in t.status_history]
        assert ats == sorted(ats) and ats[-1] <= NOW and t.status == t.status_history[-1].status


def test_demo_history_is_the_same_every_time(demo):
    again = generate(NOW)
    assert [(t.id, t.status, t.urgency, t.created_at) for t in again] == [(t.id, t.status, t.urgency, t.created_at) for t in demo]


def test_demo_tickets_are_added_once_and_skip_the_ticket_limit(demo):
    s = TicketStore()
    assert s.add_demo(demo) == 400 and s.add_demo(demo) == 0
    s.create("still room for real tickets", opened_by="dana")  # 401 tickets in all, under the cap of real ones
    assert MAX_TICKETS < 401


# ---------- dashboard numbers ----------

def test_dashboard_numbers(demo):
    d = build(demo, Filters(date_from=il_day(NOW) - timedelta(days=89), date_to=il_day(NOW)), NOW, AGENTS)
    assert d["total"] == sum(p["opened"] for p in d["series"]["points"])
    assert d["series"]["unit"] == "week"
    k = d["kpis"]
    assert k["open_now"] == sum(1 for t in demo if t.status in ("new", "open", "pending", "escalated"))
    assert 0 < k["sla_pct"] < 100 and k["avg_first_response_min"] > 0
    assert sum(u["count"] for u in d["by_urgency"]) == d["total"]
    assert len(d["top_sites"]) == 8
    assert sum(a["total"] for a in d["agents"]) == d["total"]
    ai = d["ai"]
    assert ai["analyzed"] == d["total"] and 0 < ai["helpful_pct"] <= 100
    r = ai["routing"]
    assert r["closed"] == sum(r[k] for k in ("suggested_and_escalated", "suggested_not_escalated",
                                             "escalated_not_suggested", "neither"))


def test_short_range_is_daily_and_filters_apply(demo):
    f = Filters(date_from=il_day(NOW) - timedelta(days=6), date_to=il_day(NOW), assigned_to="dana")
    d = build(demo, f, NOW, AGENTS)
    assert d["series"]["unit"] == "day" and len(d["series"]["points"]) == 7
    others = [a for a in d["agents"] if a["id"] != "dana"]
    assert all(a["total"] == 0 for a in others)


def test_breached_filter_matches_the_kpi(demo):
    f = Filters(date_from=il_day(NOW) - timedelta(days=29), date_to=il_day(NOW))
    d = build(demo, f, NOW, AGENTS)
    breached = [t for t in demo if matches(t, Filters(**{**f.__dict__, "sla": "breached"}), NOW)]
    assert len(breached) == d["kpis"]["sla_breached"]


# ---------- API ----------

client = TestClient(main.app)


def test_dashboard_api_and_demo_switch(monkeypatch, demo):
    s = TicketStore()
    s.add_demo(demo)
    s.create("A real ticket from today", opened_by="maya")
    monkeypatch.setattr(main, "store", s)
    # the real ticket is created "today", so the range must end today, not on a fixed date (broke on 2027-01-01)
    today = il_day(datetime.now(timezone.utc)).isoformat()
    full = client.get("/dashboard", params={"from": "2026-07-01", "to": today}).json()
    real = client.get("/dashboard", params={"from": "2026-07-01", "to": today, "demo": "0"}).json()
    assert full["total"] > 300 and real["total"] == 1
    assert {"kpis", "series", "by_urgency", "by_category", "top_sites", "agents", "ai"} <= set(full)

    rows = client.get("/tickets", params={"demo": "0"}).json()
    assert [r["id"] for r in rows] and not any(r["demo"] for r in rows)
    site = full["top_sites"][0]["key"]
    by_site = client.get("/tickets", params={"site": site, "escalated": "1"}).json()
    assert by_site and all(r["requester_site"] == site and r["demo"] for r in by_site)
    assert client.get("/tickets", params={"sla": "nope"}).status_code == 422
    assert site in client.get("/meta").json()["sites"]
    assert client.get("/stats", params={"demo": "0"}).json()["total"] == 1


def test_demo_tickets_never_go_to_the_model(monkeypatch, demo):
    s = TicketStore()
    s.add_demo(demo[:3])
    monkeypatch.setattr(main, "store", s)
    monkeypatch.setattr(main, "pipeline", object())  # any call into it would fail
    assert client.post("/tickets/D001/analyze").status_code == 400
    assert client.get("/tickets/D001").status_code == 200
