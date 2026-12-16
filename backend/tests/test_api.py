from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health():
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_ticket_stub_shape():
    r = client.post("/tickets", json={"text": "ArteriQ shows AQ-104 Association rejected"})
    assert r.status_code == 200
    body = r.json()
    assert set(body) >= {"category", "urgency", "answer", "sources"}
    assert body["urgency"] in {"low", "medium", "high", "critical"}


def test_ticket_rejects_empty():
    r = client.post("/tickets", json={"text": ""})
    assert r.status_code == 422
