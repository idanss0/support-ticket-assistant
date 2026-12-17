"""Resolution and work notes (docs/wiki/decisions.md): a ticket can't be resolved without a documented resolution,
work notes are internal and only added, and reopening keeps the old resolution in the history."""
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app import main
from app.demo import RESOLUTION_TEXT, generate, resolution_for
from app.similar import resolution_of
from app.tickets import RESOLUTION_CODES, TicketStore

client = TestClient(main.app)
GOOD = {"status": "resolved", "resolution": "Restarted the DICOM listener and re-sent the study.",
        "resolution_code": "config_change"}


@pytest.fixture()
def api(monkeypatch):
    s = TicketStore()
    monkeypatch.setattr(main, "store", s)
    return client


def _new(api, text="ArteriQ shows AQ-104 Association rejected from PACS", **kw):
    body = {"text": text, "product_version": "4.2.3", "opened_by": "dana", **kw}
    r = api.post("/tickets", json=body)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_codes_and_labels_match():
    assert list(main.RESOLUTION_HE) == RESOLUTION_CODES
    assert client.get("/meta").json()["resolution_codes"] == main.RESOLUTION_HE
    assert set(RESOLUTION_TEXT) == set(RESOLUTION_CODES)


@pytest.mark.parametrize("bad", [
    {"status": "resolved"},
    {"status": "resolved", "resolution_code": "config_change"},
    {"status": "resolved", "resolution": "Fixed it.", "resolution_code": "config_change"},   # too short
    {"status": "resolved", "resolution": "   " * 20, "resolution_code": "config_change"},   # blank
    {"status": "resolved", "resolution": "Restarted the listener on the station."},          # no code
])
def test_resolve_without_resolution_is_refused(api, bad):
    tid = _new(api)
    r = api.patch(f"/tickets/{tid}", json={**bad, "answer": "should not be saved either"})
    assert r.status_code == 400
    assert "פתרון" in r.json()["detail"]
    t = api.get(f"/tickets/{tid}").json()
    assert t["status"] == "new" and t["answer"] == "" and t["resolution_code"] is None


def test_unknown_code_is_422(api):
    tid = _new(api)
    assert api.patch(f"/tickets/{tid}", json={**GOOD, "resolution_code": "magic"}).status_code == 422


def test_resolve_with_resolution(api):
    tid = _new(api, assigned_to="yossi")
    t = api.patch(f"/tickets/{tid}", json=GOOD).json()
    assert t["status"] == "resolved" and t["resolved_at"]
    assert t["resolution"] == GOOD["resolution"] and t["resolution_code"] == "config_change"
    assert t["resolved_by"] == "yossi"  # the handler by default
    assert t["events"][-1]["text"] == "סטטוס: נפתרה · שינוי הגדרות"
    # the inbox row carries the code
    row = next(x for x in api.get("/tickets").json() if x["id"] == tid)
    assert row["resolution_code"] == "config_change"


def test_resolved_by_must_be_an_active_agent(api):
    tid = _new(api)
    assert api.patch(f"/tickets/{tid}", json={**GOOD, "resolved_by": "nobody"}).status_code == 422
    t = api.patch(f"/tickets/{tid}", json={**GOOD, "resolved_by": "omer"}).json()
    assert t["resolved_by"] == "omer"


def test_correct_the_resolution_of_a_resolved_ticket(api):
    tid = _new(api)
    api.patch(f"/tickets/{tid}", json=GOOD)
    t = api.patch(f"/tickets/{tid}", json={"resolution": "Replaced the network cable to the PACS switch.",
                                          "resolution_code": "field_service"}).json()
    assert t["status"] == "resolved" and t["resolution_code"] == "field_service"
    assert t["events"][-1]["text"].startswith("הפתרון עודכן")
    assert api.patch(f"/tickets/{tid}", json={"resolution": "short"}).status_code == 400
    # a ticket closed before the field existed can get its resolution documented afterwards
    s = main.store
    old = s.create("Old ticket closed with no resolution", opened_by="dana")
    s.set_status(old, "resolved")
    t = api.patch(f"/tickets/{old.id}", json={"resolution": "Sent the customer the install guide.",
                                             "resolution_code": "docs_steps"}).json()
    assert t["resolution_code"] == "docs_steps"


def test_reopen_keeps_the_old_resolution_in_history(api):
    tid = _new(api)
    api.patch(f"/tickets/{tid}", json=GOOD)
    t = api.patch(f"/tickets/{tid}", json={"status": "open", "status_note": "The customer says it came back."}).json()
    assert t["status"] == "open" and t["resolved_at"] is None
    assert t["resolution"] == "" and t["resolution_code"] is None and t["resolved_by"] == ""
    assert any(e["type"] == "resolution_cleared" and GOOD["resolution"] in e["text"] for e in t["events"])
    assert t["events"][-1]["text"] == "סטטוס: בטיפול (נפתחה מחדש)"
    assert t["notes"][-1]["kind"] == "reopen" and t["notes"][-1]["text"] == "The customer says it came back."
    # the next close needs a new resolution
    assert api.patch(f"/tickets/{tid}", json={"status": "resolved"}).status_code == 400


def test_escalating_a_resolved_ticket_clears_its_resolution(api):
    tid = _new(api)
    api.patch(f"/tickets/{tid}", json=GOOD)
    t = api.post(f"/tickets/{tid}/escalate", json={"reason": "bug_suspected"}).json()
    assert t["status"] == "escalated" and t["resolution_code"] is None
    assert any(e["type"] == "resolution_cleared" for e in t["events"])


def test_pending_with_what_we_wait_for(api):
    tid = _new(api, assigned_to="maya")
    t = api.patch(f"/tickets/{tid}", json={"status": "pending", "status_note": "ביקשנו צילום מסך של השגיאה"}).json()
    assert t["status"] == "pending"
    n = t["notes"][-1]
    assert n["kind"] == "waiting" and n["by"] == "maya" and n["text"] == "ביקשנו צילום מסך של השגיאה"
    # no note: nothing added
    t = api.patch(f"/tickets/{tid}", json={"status": "open", "status_note": "  "}).json()
    assert len(t["notes"]) == 1


def test_work_notes(api):
    tid = _new(api)
    t = api.post(f"/tickets/{tid}/notes", json={"by": "dana", "text": "  התקשרתי, הלקוח לא זמין עד 14:00  "}).json()
    assert t["notes"] == [{"at": t["notes"][0]["at"], "by": "dana", "text": "התקשרתי, הלקוח לא זמין עד 14:00",
                           "kind": "note"}]
    t = api.post(f"/tickets/{tid}/notes", json={"by": "dana", "text": "Second note in English."}).json()
    assert [n["text"] for n in t["notes"]] == ["התקשרתי, הלקוח לא זמין עד 14:00", "Second note in English."]
    assert t["answer"] == ""  # notes never reach the customer answer


@pytest.mark.parametrize("body", [
    {"by": "dana", "text": ""}, {"by": "dana", "text": "   "}, {"by": "", "text": "x"},
    {"by": "nobody", "text": "x"}, {"by": "dana", "text": "x" * 2001}, {"text": "no author"},
])
def test_bad_notes_are_refused(api, body):
    tid = _new(api)
    assert api.post(f"/tickets/{tid}/notes", json=body).status_code == 422
    assert api.get(f"/tickets/{tid}").json()["notes"] == []


def test_note_on_missing_ticket(api):
    assert api.post("/tickets/T999/notes", json={"by": "dana", "text": "x"}).status_code == 404


def test_note_text_is_kept_as_text(api):
    tid = _new(api)
    evil = "<img src=x onerror=alert(1)> ' or 1=1 --"
    t = api.post(f"/tickets/{tid}/notes", json={"by": "dana", "text": evil}).json()
    assert t["notes"][0]["text"] == evil


def test_similar_card_prefers_the_documented_resolution(api):
    tid = _new(api)
    t = main.store.get(tid)
    t.answer, t.answer_by = "Customer answer text.", "agent"
    assert resolution_of(t)["kind"] == "agent"
    api.patch(f"/tickets/{tid}", json=GOOD)
    r = resolution_of(main.store.get(tid))
    assert r == {"kind": "documented", "text": GOOD["resolution"], "code": "config_change", "by": "dana"}


def test_demo_resolutions_are_fixed_and_cover_every_resolved_ticket():
    now = datetime(2026, 12, 17, 10, 0, tzinfo=timezone.utc)
    a, b = generate(now), generate(now)
    resolved = [t for t in a if t.status == "resolved"]
    assert resolved and all(t.resolution_code in RESOLUTION_CODES and t.resolution and t.resolved_by for t in resolved)
    assert all(not t.resolution_code for t in a if t.status != "resolved")
    assert [(t.resolution_code, t.resolution) for t in a] == [(t.resolution_code, t.resolution) for t in b]
    assert all(t.resolution_code == "referred" for t in resolved if t.category == "clinical_question")
    assert len({t.resolution_code for t in resolved}) >= 6
    # the backfill for demo history saved earlier gives the same result as a fresh generate
    s = TicketStore()
    old = generate(now)
    for t in old:
        t.resolution, t.resolution_code, t.resolved_by = "", None, ""
    s.add_demo(old)
    assert s.fill_demo_resolutions(resolution_for) == len(resolved)
    assert [(t.id, t.resolution_code) for t in sorted(s.list(), key=lambda t: t.id)] == \
           [(t.id, t.resolution_code) for t in sorted(a, key=lambda t: t.id)]
    assert s.fill_demo_resolutions(resolution_for) == 0


def test_notes_are_capped_per_ticket(api):
    tid = _new(api)
    t = main.store.get(tid)
    for i in range(main.MAX_NOTES):
        main.store.add_note(t, "dana", f"note {i}", save=False)
    assert api.post(f"/tickets/{tid}/notes", json={"by": "dana", "text": "one too many"}).status_code == 409
    r = api.patch(f"/tickets/{tid}", json={"status": "pending", "status_note": "waiting for logs"})
    assert r.status_code == 409
    assert api.get(f"/tickets/{tid}").json()["status"] == "new"


def test_demo_resolutions_fit_the_category():
    from app.demo import CLOSE_MIX, HARDWARE
    for t in generate(datetime(2026, 12, 17, tzinfo=timezone.utc)):
        if t.status != "resolved":
            continue
        code = t.resolution_code
        if t.category == "clinical_question":
            assert code == "referred"
        if code == "field_service":
            assert t.category in HARDWARE
        if t.escalation is None and t.answer_status not in ("needs_more_info", "clinical"):
            assert code in CLOSE_MIX[t.category], (t.id, t.category, code)
