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
    r = client.post("/tickets", json={"text": "ArteriQ shows AQ-104 Association rejected", "channel": "email", "product_version": "4.2.3", "opened_by": "dana"})
    assert r.status_code == 200
    body = r.json()
    assert set(body) >= {"id", "category", "urgency", "answer", "sources", "status"}
    assert body["status"] == "new" and body["language"] == "en"
    detail = client.get(f"/tickets/{body['id']}").json()
    assert detail["related"]["results"][0]["title"].startswith("AQ-104")


def test_ticket_rejects_empty():
    assert client.post("/tickets", json={"text": ""}).status_code == 422


def test_update_feedback_escalate():
    tid = client.post("/tickets", json={"text": "האם התוכנה עומדת בדרישות GDPR?", "product_version": "4.2.3", "opened_by": "dana"}).json()["id"]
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
    # a Hebrew query finds the Hebrew customer guide by its own words, and the English guide through the glossary
    r = client.get("/kb/search", params={"q": "שכחתי סיסמה"}).json()
    assert r["glossary_terms"] and r["results"][0]["doc_id"] == "he_signin"
    assert r["results"][0]["language"] == "he" and r["results"][0]["customer_ok"] is True
    r = client.get("/kb/search", params={"q": "שכחתי סיסמה", "lang": "en"}).json()
    assert r["results"][0]["section"].startswith("6.") and r["results"][0]["language"] == "en"


def test_kb_search_validation():
    assert client.get("/kb/search", params={"q": "a"}).status_code == 422
    assert client.get("/kb/search", params={"q": "x" * 400}).status_code == 422


def test_kb_docs_and_pages():
    docs = client.get("/kb/docs").json()
    assert {d["id"] for d in docs} == {"guide", "release_notes", "it_guide", "articles",
                                       "he_update", "he_license", "he_signin", "he_images", "he_disk"}
    p = client.get("/kb/pages/guide/14").json()
    assert "11.1" in p["text"]
    assert client.get("/kb/pages/guide/99").status_code == 404
    assert client.get("/kb/pages/nope/1").status_code == 404


def test_stats_counts_unclassified():
    s = client.get("/stats").json()
    assert s["by_category"]["unclassified"] >= 20
    assert sum(s["by_status"].values()) == s["total"]


# ---------- requester contact details and agents ----------

NEW = {"text": "Verify to PACS fails with AQ-104", "requester": "  Karen Doyle ", "requester_phone": "+1 (617) 555-0142",
       "requester_email": "K.Doyle@Riverside-Heart.example", "requester_site": "Riverside Heart Institute",
       "channel": "phone", "opened_by": "dana", "assigned_to": "omer", "product_version": "4.2.2"}


def test_meta_lists_agents():
    agents = client.get("/meta").json()["agents"]
    assert {a["id"] for a in agents} == {"dana", "yossi", "maya", "omer", "lior"}
    assert all(a["name"] and a["tier"] in (1, 2) for a in agents)


def test_create_with_requester_and_agents():
    t = client.post("/tickets", json=NEW).json()
    assert t["requester"] == "Karen Doyle" and t["requester_phone"] == "+1 (617) 555-0142"
    assert t["requester_email"] == "k.doyle@riverside-heart.example"
    assert t["requester_site"] == "Riverside Heart Institute"
    assert t["opened_by"] == "dana" and t["assigned_to"] == "omer"
    assert "דנה כהן" in t["events"][0]["text"]
    row = next(r for r in client.get("/tickets").json() if r["id"] == t["id"])
    assert row["opened_by"] == "dana" and row["assigned_to"] == "omer" and row["requester"] == "Karen Doyle"


def test_create_requires_opener_and_defaults_handler():
    for missing in ({}, {"opened_by": ""}, {"opened_by": "  "}, {"assigned_to": "omer"}):
        r = client.post("/tickets", json={"text": "ArteriQ is slow today", "product_version": "4.2.3", **missing})
        assert r.status_code == 422, missing
    t = client.post("/tickets", json={"text": "ArteriQ is slow today", "product_version": "4.2.3", "opened_by": "yossi"}).json()
    assert t["requester"] == "" and t["opened_by"] == "yossi" and t["assigned_to"] == "yossi"
    t = client.post("/tickets", json={"text": "ArteriQ is slow today", "product_version": "4.2.3", "opened_by": "yossi", "assigned_to": ""}).json()
    assert t["assigned_to"] == "yossi"
    t = client.post("/tickets", json={"text": "ArteriQ is slow today", "product_version": "4.2.3", "opened_by": "yossi", "assigned_to": "lior"}).json()
    assert t["assigned_to"] == "lior"


def test_requester_validation():
    for bad in ({"requester_phone": "abc123"}, {"requester_phone": "12345"}, {"requester_phone": "1" * 16},
                {"requester_email": "not-an-email"}, {"requester_email": "a@b"}, {"requester_email": "a b@c.com"}, {"requester_email": "a@b.com?bcc=x@y.com"}, {"requester_email": "a@b..com"},
                {"opened_by": "mallory"}, {"assigned_to": "root"}, {"requester": "x" * 121}):
        assert client.post("/tickets", json={**NEW, **bad}).status_code == 422, bad
    ok = client.post("/tickets", json={**NEW, "requester_phone": "050-000-1234", "requester_email": ""})
    assert ok.status_code == 200


def test_inbox_filters_by_agent_and_contact():
    tid = client.post("/tickets", json={**NEW, "assigned_to": "lior", "product_version": "4.2.3", "opened_by": "maya"}).json()["id"]
    by_lior = client.get("/tickets", params={"assigned_to": "lior"}).json()
    assert tid in {r["id"] for r in by_lior} and all(r["assigned_to"] == "lior" for r in by_lior)
    by_maya = client.get("/tickets", params={"opened_by": "maya"}).json()
    assert tid in {r["id"] for r in by_maya} and all(r["opened_by"] == "maya" for r in by_maya)
    unassigned = client.get("/tickets", params={"assigned_to": "none"}).json()
    assert unassigned and all(r["assigned_to"] == "" for r in unassigned)
    assert tid in {r["id"] for r in client.get("/tickets", params={"q": "555-0142"}).json()}
    assert tid in {r["id"] for r in client.get("/tickets", params={"q": "k.doyle@"}).json()}


def test_assign_and_edit_requester():
    tid = client.post("/tickets", json={**NEW, "assigned_to": ""}).json()["id"]
    t = client.patch(f"/tickets/{tid}", json={"assigned_to": "yossi"}).json()
    assert t["assigned_to"] == "yossi" and "יוסי מזרחי" in t["events"][-1]["text"]
    t = client.patch(f"/tickets/{tid}", json={"assigned_to": ""}).json()
    assert t["assigned_to"] == "" and t["events"][-1]["type"] == "assigned"
    t = client.patch(f"/tickets/{tid}", json={"requester_phone": "03-000-1111", "requester_email": "a.b@site.example"}).json()
    assert t["requester_phone"] == "03-000-1111" and t["requester_email"] == "a.b@site.example"
    assert t["requester"] == "Karen Doyle" and t["opened_by"] == "dana"  # untouched fields stay
    assert client.patch(f"/tickets/{tid}", json={"assigned_to": "nobody"}).status_code == 422
    assert client.patch(f"/tickets/{tid}", json={"requester_email": "bad"}).status_code == 422
    assert client.patch(f"/tickets/{tid}", json={"opened_by": "maya"}).json()["opened_by"] == "dana"  # not editable


def test_sample_tickets_have_people():
    rows = {r["id"]: r for r in client.get("/tickets").json()}
    samples = [rows[f"T{i:02d}"] for i in range(1, 21)]
    assert all(r["requester"] and r["opened_by"] for r in samples)
    assert any(r["assigned_to"] == "" for r in samples)  # some are still waiting for an agent
    t01 = client.get("/tickets/T01").json()
    assert t01["requester_phone"] and t01["requester_email"].endswith(".example")


def test_inbox_open_group_and_unclassified():
    """The "open" card counts new + open + pending, so status=active must return exactly those."""
    rows = client.get("/tickets").json()
    active = client.get("/tickets", params={"status": "active"}).json()
    assert {r["id"] for r in active} == {r["id"] for r in rows if r["status"] in ("new", "open", "pending")}
    s = client.get("/stats").json()["by_status"]
    assert len(active) == s.get("new", 0) + s.get("open", 0) + s.get("pending", 0)
    unclassified = client.get("/tickets", params={"category": "unclassified"}).json()
    assert unclassified and all(not r["category"] for r in unclassified)
    assert len(unclassified) == client.get("/stats").json()["by_category"]["unclassified"]
