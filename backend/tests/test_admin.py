"""Admin screens: agents and settings (app/admin.py). Changes need the admin code (ADMIN_KEY)."""
import pytest
from fastapi.testclient import TestClient

from app import sla
from app.admin import AdminGate, gate, registry
from app.main import app

client = TestClient(app)
KEY = "test-admin-code-123"
H = {"X-Admin-Key": KEY}


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    monkeypatch.setenv("ADMIN_KEY", KEY)
    gate._fails.clear()
    registry._reset_memory()
    yield
    gate._fails.clear()
    registry._reset_memory()


def test_reading_needs_no_code():
    agents = client.get("/agents").json()
    assert [a["id"] for a in agents][:5] == ["dana", "yossi", "maya", "omer", "lior"]
    assert all("open_tickets" in a and a["active"] for a in agents)
    s = client.get("/settings").json()
    assert s["sla"]["critical"] == {"response_min": 60, "resolution_min": 480}


@pytest.mark.parametrize("headers, code", [({}, 401), ({"X-Admin-Key": "wrong-code-0000"}, 401),
                                           ({"X-Admin-Key": ""}, 401)])
def test_changes_refused_without_the_right_code(headers, code):
    assert client.post("/agents", json={"name": "רון לוי", "tier": 1}, headers=headers).status_code == code
    assert client.patch("/agents/dana", json={"active": False}, headers=headers).status_code == code
    assert client.put("/settings", json={"sla": None}, headers=headers).status_code == code
    assert client.post("/admin/check", headers=headers).status_code == code
    assert registry.get("dana").active and len(registry.agents()) == 5


@pytest.mark.parametrize("value", ["", "   ", "short"])
def test_no_key_on_the_server_refuses_everything(monkeypatch, value):
    monkeypatch.setenv("ADMIN_KEY", value)
    r = client.post("/agents", json={"name": "רון לוי", "tier": 1}, headers={"X-Admin-Key": value})
    assert r.status_code == 503
    assert client.get("/health").json()["admin_key_set"] is False


def test_wrong_codes_lock_out_the_caller():
    for _ in range(AdminGate.MAX_FAILS):
        assert client.post("/admin/check", headers={"X-Admin-Key": "guess-0000"}).status_code == 401
    # locked now, even with the right code
    assert client.post("/admin/check", headers=H).status_code == 429


def test_lockout_is_per_caller():
    for _ in range(AdminGate.MAX_FAILS):
        client.post("/admin/check", headers={"X-Admin-Key": "guess-0000", "X-Forwarded-For": "198.51.100.7"})
    assert client.post("/admin/check", headers={**H, "X-Forwarded-For": "198.51.100.7"}).status_code == 429
    assert client.post("/admin/check", headers={**H, "X-Forwarded-For": "198.51.100.8"}).status_code == 200


def test_add_and_edit_an_agent():
    r = client.post("/agents", json={"name": "  רון   לוי ", "tier": 2, "email": "Ron.Levi@arteriq-support.example"},
                    headers=H)
    assert r.status_code == 200
    a = r.json()
    assert a["id"] == "a06" and a["name"] == "רון לוי" and a["email"] == "ron.levi@arteriq-support.example"
    assert any(m["id"] == "a06" for m in client.get("/meta").json()["agents"])
    r = client.patch("/agents/a06", json={"tier": 1, "name": "רון לוי-כהן"}, headers=H)
    assert r.json()["tier"] == 1 and r.json()["name"] == "רון לוי-כהן"
    # the new agent can open a ticket
    t = client.post("/tickets", json={"text": "AQ-104 Association rejected", "product_version": "4.2.3", "opened_by": "a06"})
    assert t.status_code == 200 and t.json()["assigned_to"] == "a06"


@pytest.mark.parametrize("body", [{"name": "", "tier": 1}, {"name": "x", "tier": 1}, {"name": "רון", "tier": 3},
                                  {"name": "רון", "tier": 1, "email": "not-an-email"}, {"name": "א" * 61, "tier": 1},
                                  {"tier": 1}])
def test_bad_agent_is_refused(body):
    assert client.post("/agents", json=body, headers=H).status_code == 422


def test_inactive_agent_keeps_history_but_takes_no_new_tickets():
    t = client.post("/tickets", json={"text": "AQ-104 Association rejected", "product_version": "4.2.3", "opened_by": "yossi"}).json()
    r = client.patch("/agents/yossi", json={"active": False}, headers=H)
    assert r.status_code == 200 and r.json()["active"] is False
    # still listed (names in old tickets and the dashboard), marked inactive
    assert next(a for a in client.get("/agents").json() if a["id"] == "yossi")["active"] is False
    assert any(a["id"] == "yossi" for a in client.get("/dashboard").json()["agents"])
    assert client.get(f"/tickets/{t['id']}").json()["assigned_to"] == "yossi"
    # but can't open or receive a ticket
    assert client.post("/tickets", json={"text": "AQ-104 Association rejected", "product_version": "4.2.3", "opened_by": "yossi"}).status_code == 422
    assert client.patch(f"/tickets/{t['id']}", json={"assigned_to": "omer"}).status_code == 200
    assert client.patch(f"/tickets/{t['id']}", json={"assigned_to": "yossi"}).status_code == 422
    # and can come back
    assert client.patch("/agents/yossi", json={"active": True}, headers=H).json()["active"] is True


def test_last_active_agent_stays():
    for aid in ("dana", "yossi", "maya", "omer"):
        assert client.patch(f"/agents/{aid}", json={"active": False}, headers=H).status_code == 200
    assert client.patch("/agents/lior", json={"active": False}, headers=H).status_code == 409


def test_unknown_agent():
    assert client.patch("/agents/nobody", json={"active": False}, headers=H).status_code == 404


SLA = {"critical": {"response_min": 30, "resolution_min": 240}, "high": {"response_min": 120, "resolution_min": 720},
       "medium": {"response_min": 480, "resolution_min": 4320}, "low": {"response_min": 1440, "resolution_min": 7200}}


def test_sla_change_reaches_the_dashboard():
    before = client.get("/dashboard").json()["kpis"]
    r = client.put("/settings", json={"sla": SLA}, headers=H)
    assert r.status_code == 200 and r.json()["sla"]["critical"]["response_min"] == 30
    assert sla.TARGETS["critical"] == (30, 240)
    assert client.get("/settings").json()["sla"] == SLA
    after = client.get("/dashboard").json()["kpis"]
    # tighter targets can only keep or add breaches
    assert after["sla_breached"] >= before["sla_breached"]


@pytest.mark.parametrize("sla_body", [
    {k: v for k, v in SLA.items() if k != "low"},                                  # missing urgency
    {**SLA, "critical": {"response_min": 300, "resolution_min": 60}},              # response longer than resolution
    {**SLA, "critical": {"response_min": 1, "resolution_min": 60}},                # under 5 minutes
    {**SLA, "low": {"response_min": 60, "resolution_min": 99999999}},              # over 30 days
    {**SLA, "urgent": {"response_min": 60, "resolution_min": 120}},                # unknown urgency
])
def test_bad_sla_is_refused(sla_body):
    assert client.put("/settings", json={"sla": sla_body}, headers=H).status_code == 422
    assert sla.TARGETS == sla.DEFAULT_TARGETS


def test_admin_check():
    assert client.post("/admin/check", headers=H).json() == {"ok": True}
    assert client.get("/health").json()["admin_key_set"] is True
