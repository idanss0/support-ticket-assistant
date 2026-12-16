from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health():
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_seeded_inbox():
    r = client.get("/tickets")
    assert r.status_code == 200
    ids = {t["id"] for t in r.json()}
    assert {"T01", "T20"} <= ids
    # expected answers from the evaluation set must not leak into the app
    assert "expected" not in client.get("/tickets/T01").json()


def test_create_ticket_shape():
    r = client.post("/tickets", json={"text": "ArteriQ shows AQ-104 Association rejected", "channel": "email"})
    assert r.status_code == 200
    body = r.json()
    assert set(body) >= {"id", "category", "urgency", "answer", "sources", "status"}
    assert body["status"] == "new" and body["language"] == "en"
    detail = client.get(f"/tickets/{body['id']}").json()
    assert detail["related"]["results"][0]["title"].startswith("AQ-104")


def test_ticket_rejects_empty():
    assert client.post("/tickets", json={"text": ""}).status_code == 422


def test_update_feedback_escalate():
    tid = client.post("/tickets", json={"text": "האם התוכנה עומדת בדרישות GDPR?"}).json()["id"]
    r = client.patch(f"/tickets/{tid}", json={"answer": "טיוטה", "status": "open"})
    assert r.json()["answer_by"] == "agent" and r.json()["status"] == "open"
    assert client.post(f"/tickets/{tid}/feedback", json={"helpful": False}).json()["feedback"]["helpful"] is False
    r = client.post(f"/tickets/{tid}/escalate", json={"reason": "not_in_docs", "note": "אין במדריך"})
    assert r.json()["status"] == "escalated" and r.json()["escalation"]["tier"] == 2
    assert client.post(f"/tickets/{tid}/escalate", json={"reason": "hack"}).status_code == 422
    assert client.patch(f"/tickets/{tid}", json={"status": "deleted"}).status_code == 422


def test_missing_ticket():
    assert client.get("/tickets/T999").status_code == 404


def test_kb_search_error_code_and_hebrew():
    r = client.get("/kb/search", params={"q": "AQ-203"}).json()
    assert r["results"][0]["title"].startswith("AQ-203") and r["results"][0]["page"] == 12
    r = client.get("/kb/search", params={"q": "שכחתי סיסמה"}).json()
    assert r["glossary_terms"] and r["results"][0]["section"].startswith("6.")


def test_kb_search_validation():
    assert client.get("/kb/search", params={"q": "a"}).status_code == 422
    assert client.get("/kb/search", params={"q": "x" * 400}).status_code == 422


def test_kb_docs_and_pages():
    docs = client.get("/kb/docs").json()
    assert {d["id"] for d in docs} == {"guide", "release_notes"}
    p = client.get("/kb/pages/guide/14").json()
    assert "11.1" in p["text"]
    assert client.get("/kb/pages/guide/99").status_code == 404
    assert client.get("/kb/pages/nope/1").status_code == 404


def test_stats_counts_unclassified():
    s = client.get("/stats").json()
    assert s["by_category"]["unclassified"] >= 20
    assert sum(s["by_status"].values()) == s["total"]
