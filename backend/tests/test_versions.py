"""Product version on tickets (app/versions.py): required on a new ticket, picked from the settings list, filled in
for tickets saved before the field existed, filterable in the inbox and broken down on the dashboard."""
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app import main
from app.admin import gate, registry
from app.demo import generate
from app import tickets as tickets_mod
from app.tickets import TicketStore
from app.versions import DEFAULT_VERSIONS, guess_version, site_lag_days, version_at

client = TestClient(main.app)
KEY = "test-admin-code-123"
H = {"X-Admin-Key": KEY}
NOW = datetime(2026, 12, 17, 10, 0, tzinfo=timezone.utc)
NEW = {"text": "Verify to PACS fails with AQ-104", "requester_site": "Riverside Heart Institute",
       "opened_by": "dana", "product_version": "4.2.1"}


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    monkeypatch.setenv("ADMIN_KEY", KEY)
    gate._fails.clear()
    registry._reset_memory()
    yield
    gate._fails.clear()
    registry._reset_memory()


# ---------- the upgrade history ----------

def test_history_is_fixed_per_site_and_only_moves_forward():
    site = "Riverside Heart Institute"
    assert site_lag_days(site) == site_lag_days(" riverside heart institute ")
    assert 10 <= site_lag_days(site) < 190
    seen = [version_at(site, datetime(2025, 10, 1, tzinfo=timezone.utc))]
    for month in range(1, 13):
        seen.append(version_at(site, datetime(2026, month, 15, tzinfo=timezone.utc)))
    assert seen[0] == "4.1.2" and all(v in DEFAULT_VERSIONS for v in seen)
    order = [DEFAULT_VERSIONS.index(v) for v in seen]
    assert order == sorted(order)


def test_no_site_is_on_a_version_before_it_came_out():
    for site in ("A", "B", "Harbor Point Medical", "מרכז רפואי"):
        assert version_at(site, datetime(2026, 3, 15, tzinfo=timezone.utc)) == "4.1.2"  # 4.2.0 came out Mar 10


def test_ticket_that_says_3x_stays_unknown():
    when = datetime(2026, 12, 1, tzinfo=timezone.utc)
    assert guess_version("X", "We plan to upgrade from version 3.8 to 4.2 next week", when) == ""
    assert guess_version("X", "אנחנו בגרסה 3.9 ורוצים לשדרג", when) == ""
    assert guess_version("X", "After the upgrade to 4.2 the worklist is empty", when) in DEFAULT_VERSIONS


def test_backfill_fills_old_tickets_once():
    s = TicketStore()
    s.load(main.Path(main.__file__).parent / "kb" / "seed_tickets.json")
    for t in s.list():
        t.product_version = ""
    n = s.backfill_versions()
    by_id = {t.id: t for t in s.list()}
    assert by_id["T12"].product_version == ""  # "upgrade from version 3.8"
    assert n == len(by_id) - 1
    assert all(t.product_version in DEFAULT_VERSIONS for tid, t in by_id.items() if tid != "T12")
    assert s.backfill_versions() == 0
    first = {tid: t.product_version for tid, t in by_id.items()}
    for t in s.list():
        t.product_version = ""
    s.backfill_versions()
    assert {t.id: t.product_version for t in s.list()} == first  # same answer every start


def test_demo_tickets_have_versions():
    ts = generate(NOW)
    assert all(t.product_version in DEFAULT_VERSIONS for t in ts)
    assert len({t.product_version for t in ts}) >= 4


# ---------- the API ----------

def test_create_requires_a_version_from_the_list():
    for bad in ({}, {"product_version": ""}, {"product_version": "  "}, {"product_version": "9.9.9"},
                {"product_version": "4.2"}, {"product_version": "4.2.3; drop table tickets"},
                {"product_version": "x" * 50}):
        body = {k: v for k, v in NEW.items() if k != "product_version"} | bad
        assert client.post("/tickets", json=body).status_code == 422, bad
    t = client.post("/tickets", json={**NEW, "product_version": " 4.2.1 "}).json()
    assert t["product_version"] == "4.2.1"
    assert any(r["id"] == t["id"] and r["product_version"] == "4.2.1" for r in client.get("/tickets").json())


def test_version_can_be_changed_and_is_logged():
    tid = client.post("/tickets", json=NEW).json()["id"]
    assert client.patch(f"/tickets/{tid}", json={"product_version": "5.0.0"}).status_code == 422
    before = client.get(f"/tickets/{tid}").json()["product_version"]
    t = client.patch(f"/tickets/{tid}", json={"product_version": "4.2.3"}).json()
    assert t["product_version"] == "4.2.3" and t["events"][-1]["type"] == "version"
    assert t["events"][-1]["text"] == f"הגרסה שונתה מ-{before} ל-4.2.3"
    n = len(t["events"])
    t = client.patch(f"/tickets/{tid}", json={"product_version": "4.2.3"}).json()
    assert len(t["events"]) == n  # unchanged: no new event
    t = client.patch(f"/tickets/{tid}", json={"status": "open"}).json()
    assert t["product_version"] == "4.2.3"  # other changes keep the version


def test_version_set_on_a_ticket_with_no_version_is_logged_as_set():
    tid = client.post("/tickets", json=NEW).json()["id"]
    t = main.store.get(tid)
    t.product_version = ""  # a ticket saved before the field existed
    main.store.save(t)
    t = client.patch(f"/tickets/{tid}", json={"product_version": "4.2.2"}).json()
    assert t["product_version"] == "4.2.2" and t["events"][-1]["text"] == "הגרסה נקבעה: 4.2.2"


def test_version_patch_rejects_empty_and_junk():
    tid = client.post("/tickets", json=NEW).json()["id"]
    for bad in ["", "   ", "<b>4.2.2</b>", "x" * 21]:
        assert client.patch(f"/tickets/{tid}", json={"product_version": bad}).status_code == 422
    assert client.get(f"/tickets/{tid}").json()["product_version"] == "4.2.1"


def test_meta_lists_versions_and_each_sites_latest():
    site = "Version Test Site"
    client.post("/tickets", json={**NEW, "requester_site": site, "product_version": "4.2.0"})
    client.post("/tickets", json={**NEW, "requester_site": site, "product_version": "4.2.2"})
    m = client.get("/meta").json()
    assert m["versions"] == DEFAULT_VERSIONS
    assert m["site_versions"][site] == "4.2.2"


def test_versions_setting():
    s = client.get("/settings").json()
    assert s["versions"] == DEFAULT_VERSIONS
    assert client.put("/settings", json={"versions": ["4.3.0"]}).status_code == 401
    for bad in ([], ["4.2"], ["v4.2.3"], ["4.2.3", ""], ["1.2.3"] * 31, ["<b>1.0.0</b>"]):
        assert client.put("/settings", json={"versions": bad}, headers=H).status_code == 422, bad
    r = client.put("/settings", json={"versions": ["4.3.0", "4.2.3", "4.10.0", "4.2.3", " 4.2.2 "]}, headers=H)
    assert r.status_code == 200 and r.json()["versions"] == ["4.2.2", "4.2.3", "4.3.0", "4.10.0"]
    assert r.json()["sla"]["critical"]["response_min"] == 60  # SLA untouched
    assert client.get("/meta").json()["versions"] == ["4.2.2", "4.2.3", "4.3.0", "4.10.0"]
    # a version taken off the list can no longer be picked, and old tickets keep it
    assert client.post("/tickets", json={**NEW, "product_version": "4.2.1"}).status_code == 422
    assert client.post("/tickets", json={**NEW, "product_version": "4.10.0"}).status_code == 200
    assert client.get("/tickets", params={"version": "4.2.1"}).json()


@pytest.fixture()
def api(monkeypatch):
    # the store stamps new tickets with tickets.now(): pin it too, or the ticket below lands outside the
    # dashboard range once the real date passes NOW (it failed from 2026-12-18)
    monkeypatch.setattr(tickets_mod, "now", lambda: NOW)
    s = TicketStore()
    s.add_demo(generate(NOW))
    s.create("A real ticket from today with no version", opened_by="maya")
    monkeypatch.setattr(main, "store", s)
    monkeypatch.setattr(main, "now", lambda: NOW)
    return client


def test_inbox_filter_and_dashboard_breakdown(api):
    d = api.get("/dashboard", params={"from": "2026-06-20", "to": "2026-12-17"}).json()
    keys = [i["key"] for i in d["by_version"]]
    assert keys[-1] == "unknown" and keys[:-1] == sorted(keys[:-1], key=lambda v: tuple(map(int, v.split("."))))
    assert sum(i["count"] for i in d["by_version"]) == d["total"]
    for i in d["by_version"]:
        assert i["drill"]["version"] == i["key"]
        assert len(api.get("/tickets", params=i["drill"]).json()) == i["count"]
    # under a version filter, other versions have no link
    d = api.get("/dashboard", params={"from": "2026-06-20", "to": "2026-12-17", "version": "4.2.2"}).json()
    assert [i["key"] for i in d["by_version"]] == ["4.2.2"]
    assert d["kpis"]["drill_escalated"]["version"] == "4.2.2"
    assert api.get("/tickets", params={"version": "9.9.9"}).json() == []
    assert api.get("/tickets", params={"version": "x" * 21}).status_code == 422
