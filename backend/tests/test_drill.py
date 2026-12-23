"""Every number on the dashboard opens the inbox with its own query ("drill"). The inbox must then list exactly
that many tickets. The same goes for the inbox's own cards: a card's number is what the list shows after pressing it.
"""
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app import main
from app.demo import generate
from app.reply_outcome import demo_outcome_for
from app.tickets import TicketStore

NOW = datetime(2026, 12, 17, 10, 0, tzinfo=timezone.utc)
client = TestClient(main.app)

# Dashboard filter sets to try: the default 30 days, longer ranges, and each kind of filter.
DASHBOARDS = [
    {},
    {"from": "2026-07-01", "to": "2026-12-17"},
    {"from": "2026-09-01", "to": "2026-12-17", "assigned_to": "dana"},
    {"from": "2026-06-20", "to": "2026-12-17", "urgency": "critical"},
    {"from": "2026-09-01", "to": "2026-12-17", "status": "resolved"},
    {"from": "2026-09-01", "to": "2026-12-17", "status": "new"},
    {"from": "2026-09-01", "to": "2026-12-17", "channel": "phone", "language": "he"},
    {"from": "2026-11-18", "to": "2026-12-17", "category": "performance"},
    {"from": "2026-06-20", "to": "2026-12-17", "version": "4.2.1"},
    {"from": "2026-06-20", "to": "2026-12-17", "version": "unknown"},
    {"from": "2026-07-01", "to": "2026-12-17", "resolution": "tier2_fix"},
    {"from": "2026-06-20", "to": "2026-12-17", "complaint": "reportable"},  # ignored by the dashboard
    {"from": "2026-06-20", "to": "2026-12-17", "category": "installation_update", "version": "4.1.2"},
]


@pytest.fixture()
def api(monkeypatch):
    s = TicketStore()
    s.add_demo(generate(NOW))
    s.fill_demo_reply_outcomes(demo_outcome_for)
    s.create("A real ticket from today", opened_by="maya")
    old = s.create("A real ticket closed before resolutions were required", opened_by="maya")
    s.set_status(old, "resolved", NOW)  # resolved, no resolution code ("none" in the breakdown)
    monkeypatch.setattr(main, "store", s)
    monkeypatch.setattr(main, "now", lambda: NOW)
    return client


def _numbers(d: dict):
    """(what it is, the number shown, its drill) for every clickable number on the dashboard."""
    k = d["kpis"]
    yield "total", d["total"], d["drill_total"]
    yield "open now", k["open_now"], k["drill_open_now"]
    yield "sla breached", k["sla_breached"], k["drill_sla_breached"]
    yield "escalated", k["escalated"], k["drill_escalated"]
    for p in d["series"]["points"]:
        yield f"opened {p['start']}", p["opened"], p["drill_opened"]
        yield f"resolved {p['start']}", p["resolved"], p["drill_resolved"]
    for group in ("by_urgency", "by_category", "top_sites", "by_version", "by_resolution"):
        for i in d[group]:
            yield f"{group} {i['key']}", i["count"], i["drill"]
    for a in d["agents"]:
        yield f"{a['id']} total", a["total"], a["drill_total"]
        yield f"{a['id']} open", a["open_now"], a["drill_open"]
        yield f"{a['id']} resolved", a["resolved"], a["drill_resolved"]
    c = d["complaints"]
    yield "complaints flagged", c["flagged"], c["drill_flagged"]
    yield "complaints awaiting", c["awaiting"], c["drill_awaiting"]
    yield "complaints reportable", c["reportable"], c["drill_reportable"]
    yield "not in docs", d["ai"]["not_in_docs"], d["ai"]["drill_not_in_docs"]
    for i in d["ai"]["not_in_docs_by_category"]:
        yield f"not in docs {i['key']}", i["count"], i["drill"]
    r = d["ai"]["replies"]
    for o in ("as_is", "edited", "discarded"):
        yield f"replies {o}", r[o], r[f"drill_{o}"]
        for group in ("by_category", "by_version"):
            for i in r[group]:
                yield f"replies {group} {i['key']} {o}", i[o], i[f"drill_{o}"]


@pytest.mark.parametrize("demo", ["1", "0"])
@pytest.mark.parametrize("dash", DASHBOARDS)
def test_every_dashboard_number_matches_its_inbox_list(api, dash, demo):
    d = api.get("/dashboard", params={**dash, "demo": demo}).json()
    checked = 0
    for what, shown, drill in _numbers(d):
        if drill is None:  # clashes with a dashboard filter: nothing to open, and the number must be 0
            assert shown == 0, what
            continue
        rows = api.get("/tickets", params={**drill, "demo": demo}).json()
        assert len(rows) == shown, f"{what}: dashboard shows {shown}, inbox lists {len(rows)} ({drill})"
        checked += 1
    assert checked > 10


def test_drill_keeps_the_dashboard_filters(api):
    d = api.get("/dashboard", params={"from": "2026-09-01", "to": "2026-12-17", "site": "Harbor Point Medical"}).json()
    assert d["kpis"]["drill_escalated"] == {"site": "Harbor Point Medical", "escalated": "1",
                                            "from": "2026-09-01", "to": "2026-12-17"}
    # "open now" leaves out the dates and the status filter, and keeps the rest; it also leaves out the
    # evaluation set, like the team screen (app/evaluation.py).
    assert d["kpis"]["drill_open_now"] == {"status": "open_now", "site": "Harbor Point Medical", "evaluation": "0"}


INBOX_FILTERS = [
    {},
    {"from": "2026-11-18", "to": "2026-12-17"},          # left over from a dashboard click
    {"from": "2026-11-18", "to": "2026-12-17", "sla": "breached"},
    {"site": "Harbor Point Medical", "escalated": "1"},
    {"assigned_to": "omer", "urgency": "high"},
]
CARDS = {"active": ("new", "open", "pending"), "new": ("new",), "escalated": ("escalated",),
         "resolved": ("resolved",)}


@pytest.mark.parametrize("demo", ["1", "0"])
@pytest.mark.parametrize("f", INBOX_FILTERS)
def test_inbox_cards_match_the_list_they_open(api, f, demo):
    s = api.get("/stats", params={**f, "demo": demo}).json()
    for status, parts in CARDS.items():
        shown = sum(s["by_status"].get(p, 0) for p in parts)
        rows = api.get("/tickets", params={**f, "status": status, "demo": demo}).json()
        assert len(rows) == shown, f"card {status} shows {shown}, list has {len(rows)} under {f}"
    rows = api.get("/tickets", params={**f, "category": "unclassified", "demo": demo}).json()
    assert len(rows) == s["by_category"].get("unclassified", 0)
