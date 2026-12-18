"""Possible regulatory complaints (app/complaints.py): the level from the facts, the code's warning words, the flag
after an analysis, the Tier 2 decision, the close that waits for it, the inbox filter and the demo history."""
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app import complaints, main
from app.complaints import assess, level_of, warning_words
from app.demo import generate
from app.llm import FakeProvider
from app.rag import Pipeline
from app.tickets import TicketStore

NOW = datetime(2026, 12, 17, 10, 0, tzinfo=timezone.utc)


# ---------- the level ----------

@pytest.mark.parametrize("alleges,impact,wrong,words,level", [
    (False, "none", False, [], "none"),
    (True, "none", False, [], "possible_complaint"),
    (True, "delay", False, [], "possible_complaint"),
    (True, "possible_harm", False, [], "potentially_reportable"),
    (True, "reported_harm", False, [], "potentially_reportable"),
    (True, "none", True, [], "potentially_reportable"),     # measurements that may be wrong
    (False, "possible_harm", False, [], "none"),            # a patient question, nothing alleged against ArteriQ
    (False, "reported_harm", False, [], "possible_complaint"),
    (False, "none", False, ["נפגע"], "possible_complaint"),  # the code's net raises, never lowers
    (False, "none", True, [], "none"),
])
def test_level(alleges, impact, wrong, words, level):
    assert level_of(alleges, impact, wrong, words) == level


def test_warning_words_hebrew_and_english():
    assert warning_words("המטופל נפגע וחזרנו על הצילום") == ["נפגע", "חזרנו על הצילום"]
    assert warning_words("we had to re-acquire, images of another patient's study") == ["re-acquire", "another patient's"]
    assert warning_words("Images arrive fine, PACS is slow") == []
    assert warning_words("") == []
    assert warning_words("harmless warning in the log") == []


def test_assess_cleans_bad_model_output():
    c = assess({"alleges_deficiency": "yes", "patient_impact": "catastrophic", "complaint_evidence": "x"}, "text")
    assert c == {"level": "none", "alleges_deficiency": False, "patient_impact": "none", "evidence": "",
                 "warning_words": []}
    c = assess({"alleges_deficiency": True, "patient_impact": "delay", "complaint_evidence": " a  b " * 200}, "")
    assert c["level"] == "possible_complaint" and len(c["evidence"]) <= 300


# ---------- through the API ----------

class Complaining(FakeProvider):
    """The fake model, reporting a deficiency with possible harm on tickets that say "wrong".
    The evidence quote is the first ten words of the text the model got."""
    def generate_json(self, system, user, schema):
        out = super().generate_json(system, user, schema)
        if "alleges_deficiency" in schema.get("properties", {}):
            ticket = user.split("<ticket>\n", 1)[-1]
            if "wrong" in ticket.lower() or "שגוי" in ticket:
                out.update(alleges_deficiency=True, patient_impact="possible_harm",
                           complaint_evidence=" ".join(ticket.split()[:10]))
        return out


@pytest.fixture()
def api(monkeypatch, tmp_path):
    monkeypatch.setattr("app.rag.CACHE_DIR", tmp_path)
    s = TicketStore(None)
    s.seed(main.Path(main.__file__).parent / "kb" / "seed_tickets.json")
    s.add_demo(generate(NOW))
    monkeypatch.setattr(main, "store", s)
    monkeypatch.setattr(main, "pipeline", Pipeline(Complaining()))
    return TestClient(main.app)


def _new(c, text):
    r = c.post("/tickets", json={"text": text, "opened_by": "dana", "product_version": "4.2.1"})
    assert r.status_code == 200, r.text
    return r.json()


RESOLVE = {"status": "resolved", "resolution": "נבדק עם האתר ותוקן לפי המדריך, הלקוח אישר.", "resolution_code": "docs_steps"}


def test_flag_after_analysis_and_close_waits_for_a_decision(api):
    t = _new(api, "QCA shows a wrong diameter, 45% instead of 70%, report already sent to the physician")
    assert t["complaint_ai"]["level"] == "potentially_reportable"
    assert t["complaint_ai"]["evidence"].startswith("QCA shows a wrong")
    assert any(e["type"] == "complaint_flag" for e in t["events"])
    r = api.patch(f"/tickets/{t['id']}", json=RESOLVE)
    assert r.status_code == 400 and "דרג 2" in r.json()["detail"]
    assert api.get(f"/tickets/{t['id']}").json()["status"] != "resolved"   # nothing in the request was applied

    d = api.post(f"/tickets/{t['id']}/complaint-decision",
                 json={"decision": "complaint_reportable", "by": "omer",
                       "rationale": "מדידה שגויה שנשלחה לרופא, עלולה להשפיע על החלטה טיפולית."})
    assert d.status_code == 200, d.text
    assert d.json()["complaint_decisions"][-1]["decision"] == "complaint_reportable"
    assert api.patch(f"/tickets/{t['id']}", json=RESOLVE).status_code == 200


def test_an_unflagged_ticket_closes_as_before(api):
    t = _new(api, "How do I change the report logo?")
    assert t["complaint_ai"]["level"] == "none"
    assert not any(e["type"] == "complaint_flag" for e in t["events"])
    assert api.patch(f"/tickets/{t['id']}", json=RESOLVE).status_code == 200


def test_who_can_decide(api):
    tid = _new(api, "The measurement is wrong on every study")["id"]
    body = {"decision": "not_complaint", "rationale": "הבעיה בהגדרת הכיול באתר, לא במוצר. הודרכו."}
    assert api.post(f"/tickets/{tid}/complaint-decision", json={**body, "by": "dana"}).status_code == 403  # Tier 1
    assert api.post(f"/tickets/{tid}/complaint-decision", json={**body, "by": "nobody"}).status_code == 422
    assert api.post(f"/tickets/{tid}/complaint-decision", json={**body, "by": "lior", "rationale": "קצר"}).status_code == 400
    assert api.post(f"/tickets/{tid}/complaint-decision", json={**body, "by": "lior", "decision": "maybe"}).status_code == 422
    assert api.post(f"/tickets/{tid}/complaint-decision", json={**body, "by": "lior", "rationale": "x" * 2001}).status_code == 422
    assert api.post("/tickets/T999/complaint-decision", json={**body, "by": "lior"}).status_code == 404
    assert api.post("/tickets/D001/complaint-decision", json={**body, "by": "lior"}).status_code == 400  # demo


def test_decisions_are_added_and_the_last_counts(api):
    tid = _new(api, "Wrong patient name shown on the images after import")["id"]
    for d in ("complaint_not_reportable", "complaint_reportable"):
        r = api.post(f"/tickets/{tid}/complaint-decision",
                     json={"decision": d, "by": "lior", "rationale": "נבדק מול הנוהל והתיעוד של האתר, ראה הערות."})
        assert r.status_code == 200
    t = api.get(f"/tickets/{tid}").json()
    assert [x["decision"] for x in t["complaint_decisions"]] == ["complaint_not_reportable", "complaint_reportable"]
    texts = [e["text"] for e in t["events"] if e["type"] == "complaint_decision"]
    assert texts[0].startswith("החלטת תלונה:") and texts[1].startswith("החלטת התלונה עודכנה:")
    assert complaints.state_of(main.store.get(tid)) == "reportable"


def test_a_person_can_record_a_complaint_the_flag_missed(api):
    tid = _new(api, "The export button does nothing")["id"]
    assert api.get(f"/tickets/{tid}").json()["complaint_ai"]["level"] == "none"
    r = api.post(f"/tickets/{tid}/complaint-decision",
                 json={"decision": "complaint_not_reportable", "by": "omer", "rationale": "תקלה במוצר, אין השפעה על מטופל."})
    assert r.status_code == 200


def test_reanalysis_keeps_the_decisions(api):
    tid = _new(api, "Wrong diameter on QCA")["id"]
    api.post(f"/tickets/{tid}/complaint-decision",
             json={"decision": "complaint_not_reportable", "by": "omer", "rationale": "נבדק, הכיול באתר היה שגוי."})
    r = api.post(f"/tickets/{tid}/analyze")
    assert r.status_code == 200
    assert len(r.json()["complaint_decisions"]) == 1
    flags = [e for e in r.json()["events"] if e["type"] == "complaint_flag"]
    assert len(flags) == 1   # the same level again adds no second history line


def test_inbox_filter(api):
    a = _new(api, "Wrong values in the LV report")["id"]
    b = _new(api, "Wrong scale on the printed report")["id"]
    _new(api, "How do I add a user?")
    api.post(f"/tickets/{b}/complaint-decision",
             json={"decision": "complaint_reportable", "by": "omer", "rationale": "מדידה שגויה שהודפסה לתיק המטופל."})

    def ids(v):
        return {r["id"] for r in api.get("/tickets", params={"complaint": v, "demo": "0"}).json()}
    assert ids("flagged") == {a, b}
    assert ids("awaiting") == {a}
    assert ids("reportable") == {b}
    assert ids("decided") == {b}
    rows = {r["id"]: r for r in api.get("/tickets", params={"demo": "0"}).json()}
    assert rows[a]["complaint"] == "awaiting" and rows[b]["complaint"] == "reportable"
    assert api.get("/tickets", params={"complaint": "maybe"}).status_code == 422


def test_dashboard_card(api):
    d = api.get("/dashboard", params={"from": "2026-06-20", "to": "2026-12-17"}).json()["complaints"]
    assert d["flagged"] > 0 and d["awaiting"] > 0 and d["reportable"] > 0
    assert 0 <= d["confirmed"] <= d["decided_flagged"] <= d["flagged"]
    assert d["drill_awaiting"]["complaint"] == "awaiting"


def test_demo_history_is_consistent():
    ts = generate(NOW)
    assert [t.complaint_ai for t in ts] == [t.complaint_ai for t in generate(NOW)]   # fixed seed
    for t in ts:
        assert t.complaint_ai is not None
        if t.status == "resolved" and complaints.flagged(t):
            assert t.complaint_decisions, t.id   # a flagged ticket is never closed without a decision
        for d in t.complaint_decisions:
            assert d.by in ("omer", "lior") and t.analyzed_at <= d.at
            assert t.resolved_at is None or d.at <= t.resolved_at


def test_hebrew_ticket_with_patient_details_still_gets_flagged(api):
    """The model sees the masked text (app/phi.py); the flag and the warning words still work on it."""
    t = _new(api, 'המטופל דוד כהן, ת"ז 123456782: הערך שגוי בדוח וחזרנו על הצילום')
    c = t["complaint_ai"]
    assert c["level"] == "potentially_reportable" and "חזרנו על הצילום" in c["warning_words"]
    assert "123456782" not in c["evidence"] and "דוד כהן" not in c["evidence"]


def test_warning_words_flag_even_without_the_model(monkeypatch, tmp_path):
    """No model (or a failed call): the code's net still flags a ticket that says a patient was hurt."""
    s = TicketStore(None)
    monkeypatch.setattr(main, "store", s)
    monkeypatch.setattr(main, "pipeline", None)
    c = TestClient(main.app)
    t = _new(c, "התוכנה קרסה באמצע וחזרנו על הצילום")
    assert t["complaint_ai"]["level"] == "possible_complaint"
    assert t["complaint_ai"]["warning_words"] == ["חזרנו על הצילום"]
    assert sum(e["type"] == "complaint_flag" for e in t["events"]) == 1
    assert c.patch(f"/tickets/{t['id']}", json=RESOLVE).status_code == 400
    quiet = _new(c, "How do I change the report logo?")
    assert quiet["complaint_ai"]["level"] == "none"
