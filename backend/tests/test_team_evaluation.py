"""Team screen: the evaluation set is left out of SLA and workload, openly; a few demo tickets sit near their target."""
from datetime import timedelta

from fastapi.testclient import TestClient

from app import main
from app.evaluation import HOLDOUT_IDS, is_evaluation
from app.team import (DEMO_AT_RISK_USED, build, demo_at_risk_shifts, risk_state, sla_risk, workload)
from app.tickets import Event, StatusChange, TicketStore
from tests.test_team import NOW, tk

AGENTS = [{"id": "dana", "name": "דנה", "tier": 1, "active": True}]


# ---------- which tickets are the evaluation set ----------

def test_samples_and_holdout_tickets_are_the_evaluation_set():
    assert {"T21", "T35"} <= HOLDOUT_IDS and "T36" not in HOLDOUT_IDS
    assert is_evaluation(tk("T01", sample=True))
    assert is_evaluation(tk("T21"))
    assert not is_evaluation(tk("T36"))           # opened by hand: a real ticket
    assert not is_evaluation(tk("T37"))
    assert not is_evaluation(tk("T21", demo=True))  # a demo ticket never is, whatever its id


def test_sla_queue_leaves_the_evaluation_set_out_and_counts_it():
    items = [tk("T01", age_min=9 * 60, sample=True), tk("T21", age_min=9 * 60), tk("T36", age_min=9 * 60),
             tk("T22", age_min=30), tk("T23", status="resolved", age_min=900, first_response_min=10,
                                       resolved_at=NOW - timedelta(minutes=5))]
    q = sla_risk(items, NOW)
    assert [x["id"] for x in q["items"]] == ["T36"] and q["breached"] == 1
    lo = q["evaluation_left_out"]
    assert (lo["count"], lo["breached"]) == (3, 2)  # T01, T21 over; T22 still fresh; T23 resolved
    assert lo["drill"] == {"status": "open_now", "evaluation": "1"}


def test_workload_leaves_the_evaluation_set_out():
    items = [tk("T01", assigned_to="dana", sample=True), tk("T21", assigned_to="dana"),
             tk("T36", assigned_to="dana")]
    w = workload(items, NOW, AGENTS)
    assert w["open"] == 1 and w["agents"][0]["open"] == 1
    assert w["agents"][0]["drill_open"]["evaluation"] == "0"
    assert w["evaluation_left_out"]["count"] == 2


def test_evaluation_drills_match_the_inbox():
    c = TestClient(main.app)
    d = c.get("/team?demo=1").json()
    lo = d["sla_risk"]["evaluation_left_out"]
    q = "&".join(f"{k}={v}" for k, v in lo["drill"].items())
    rows = c.get(f"/tickets?{q}&demo=1").json()
    assert len(rows) == lo["count"] and all(r["evaluation"] for r in rows)
    assert lo == d["workload"]["evaluation_left_out"]
    left = c.get("/tickets?status=open_now&evaluation=0&demo=1").json()
    assert not any(r["evaluation"] for r in left)
    assert c.get("/tickets?evaluation=2").status_code == 422


def test_ticket_page_says_whether_it_is_an_evaluation_ticket():
    c = TestClient(main.app)
    rows = c.get("/tickets?demo=0").json()
    sample = next(r for r in rows if r["sample"])
    assert c.get(f"/tickets/{sample['id']}").json()["evaluation"] is True


# ---------- demo tickets near their target ----------

def demo_open(tid, urgency="medium", age_min=120, fr_min=30, **kw):
    t = tk(tid, urgency=urgency, status="open", age_min=age_min, demo=True, first_response_min=fr_min, **kw)
    t.events = [Event(type="created", at=t.created_at, by="", text="x"), Event(type="status", at=t.first_response_at, by="", text="x")]
    t.updated_at = t.first_response_at
    return t


def place(store, now):
    return store.place_demo_at_risk(demo_at_risk_shifts(store.list(), now))


def store_of(*tickets):
    s = TicketStore()
    for t in tickets:
        s._tickets[t.id] = t
    return s


def test_three_demo_tickets_end_up_at_risk_with_their_gaps_kept():
    old = [demo_open(f"D00{i}", age_min=120 + i) for i in range(1, 6)]
    gaps = {t.id: (t.first_response_at - t.created_at, t.updated_at - t.created_at) for t in old}
    s = store_of(*old)
    assert place(s, NOW) == ["D001", "D002", "D003"]
    at_risk = [t for t in s.list() if (risk_state(t, NOW) or {}).get("state") == "at_risk"]
    assert sorted(t.id for t in at_risk) == ["D001", "D002", "D003"]
    for t in s.list():
        assert t.updated_at <= NOW and all(x.at <= NOW for x in t.status_history + t.events)
        assert (t.first_response_at - t.created_at, t.updated_at - t.created_at) == gaps[t.id]
    used = sorted(round((NOW - s.get(i).created_at).total_seconds() / 60 / (72 * 60), 2) for i in ("D001", "D002", "D003"))
    assert used == sorted(DEMO_AT_RISK_USED)


def test_same_tickets_on_every_start_even_after_they_breach():
    s = store_of(*[demo_open(f"D00{i}") for i in range(1, 5)])
    first = place(s, NOW)
    later = NOW + timedelta(days=3)            # all three are over their target by now
    assert place(s, later) == first
    assert sum(1 for t in s.list() if (risk_state(t, later) or {}).get("state") == "at_risk") == 3


def test_real_paused_late_and_unanswered_tickets_are_not_moved():
    real = tk("T40", urgency="medium", status="open", age_min=120, first_response_min=30)
    paused = demo_open("D001", history=None)
    paused.status_history.append(StatusChange(status="pending", at=paused.created_at + timedelta(minutes=40)))
    late = demo_open("D002", urgency="high", age_min=600, fr_min=300)       # first response missed (4h target)
    new = tk("D003", urgency="medium", age_min=60, demo=True)              # no first response yet
    ok = demo_open("D009")
    s = store_of(real, paused, late, new, ok)
    before = {t.id: t.created_at for t in s.list()}
    assert place(s, NOW) == ["D009"]
    assert all(s.get(i).created_at == before[i] for i in ("T40", "D001", "D002", "D003"))


def test_build_counts_the_placed_demo_tickets():
    s = store_of(*[demo_open(f"D00{i}") for i in range(1, 5)])
    place(s, NOW)
    assert build(s.list(), NOW, AGENTS)["sla_risk"]["at_risk"] == 3


# ---------- the dashboard follows the same rule ----------

def test_dashboard_sla_and_open_now_match_the_team_screen():
    c = TestClient(main.app)
    d = c.get("/dashboard?demo=1").json()
    team = c.get("/team?demo=1").json()
    assert d["kpis"]["open_now"] == team["workload"]["open"]
    lo = d["evaluation_left_out"]
    assert lo["open_now"] == team["workload"]["evaluation_left_out"]["count"]
    for n, drill in ((lo["in_range"], lo["drill_in_range"]), (lo["open_now"], lo["drill_open_now"])):
        rows = c.get("/tickets", params={**drill, "demo": "1"}).json()
        assert len(rows) == n and all(r["evaluation"] for r in rows)
    q = c.get("/tickets", params={**d["kpis"]["drill_sla_breached"], "demo": "1"}).json()
    assert len(q) == d["kpis"]["sla_breached"] and not any(r["evaluation"] for r in q)


def test_dashboard_volume_and_ai_numbers_still_count_the_evaluation_set():
    c = TestClient(main.app)
    d = c.get("/dashboard?demo=0").json()
    assert d["evaluation_left_out"]["in_range"] > 0
    assert d["total"] >= d["evaluation_left_out"]["in_range"]   # the tickets that came in, all of them
    only = c.get("/dashboard?demo=0&evaluation=1").json()        # set on purpose: shown, not left out
    assert only["evaluation_left_out"] is None and only["total"] == d["evaluation_left_out"]["in_range"]
