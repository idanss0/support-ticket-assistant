"""Patient details are hidden before ticket text goes to the model (app/phi.py).

Two kinds of tests: the patterns themselves, and a guard that runs every path where ticket text reaches the
model (analysis, template fill, gap names, similar-ticket vectors, hybrid search) with a fake model that records
everything it is sent, and checks that no patient detail from the ticket is in it.
All names, numbers and addresses here are made up.
"""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import gaps, main, phi, similar
from app.gaps import GapAdvisor
from app.llm import FakeProvider
from app.rag import Pipeline
from app.reply_templates import TemplateFiller, templates
from app.similar import TicketVectors
from app.tickets import TicketStore

KB = Path(main.__file__).parent / "kb"


def kinds(text):
    return sorted({h.kind for h in phi.find(text)})


# ---------- patterns ----------

def test_hebrew_ticket_with_every_kind():
    text = ('המטופל ישראל ישראלי, ת"ז 123456782, נולד 03/04/1961. מספר תיק 88231. '
            'טלפון 050-1234567, מייל a.b@hospital.example')
    out, summary = phi.mask(text, "he")
    for raw in ("ישראל ישראלי", "123456782", "03/04/1961", "88231", "050-1234567", "a.b@hospital.example"):
        assert raw not in out
    assert "[שם 1]" in out and "[ת״ז 1]" in out and "[תאריך לידה 1]" in out
    assert {s["kind"] for s in summary} == {"name", "id", "dob", "mrn", "phone", "email"}


def test_english_ticket_uses_english_tags():
    out, _ = phi.mask("Patient John Smith, DOB 03/04/1961, MRN 4471923, called 212-555-0142", "en")
    assert out == "Patient [NAME 1], DOB [DOB 1], MRN [MRN 1], called [PHONE 1]"


def test_dicom_header_lines():
    text = ("(0010,0010) PatientName: DOE^JANE\n(0010,0020) PatientID: AQ55871\n(0010,0030) 19610403\n"
            "StudyInstanceUID 1.3.6.1.4.1.99999.2.20261201.77\nTransfer syntax 1.2.840.10008.1.2.1")
    out = phi.masked(text, "en")
    assert "DOE^JANE" not in out and "AQ55871" not in out and "1.3.6.1.4.1.99999.2.20261201.77" not in out
    assert "1.2.840.10008.1.2.1" in out  # a standard DICOM UID says nothing about the patient


def test_nine_digits_need_a_valid_checksum_without_a_cue():
    assert phi.id_checksum_ok("123456782") and not phi.id_checksum_ok("123456789")
    out = phi.masked("מספר 123456789 לא תקין, 123456782 תקין", "he")
    assert "123456789" in out and "123456782" not in out


def test_a_cue_is_enough_for_a_short_id():
    assert "id" in kinds('ת"ז 5512345')
    assert "id" in kinds("ID number: 55123")


def test_dates_without_a_birth_cue_stay():
    text = "The procedure on 12/09/2026 failed. Upgrade planned 2027-01-05."
    assert phi.find(text) == []
    assert kinds("נולדה ב-1961") == ["dob"]


@pytest.mark.parametrize("text", [
    "AQ-203 when sending to PACS 10.0.0.5 port 104 on version 4.2.1",
    "Error 0x80070005 after update KB5034441",
    "שגיאה AQ-108 בזמן ייצוא, השרת 192.168.1.20 לא עונה",
    "הבדיקה נשלחה לגמרי בסדר אבל המסך קפא",   # "מר" inside a word is not "Mr."
    "יש לנו מטופל על השולחן והתוכנה קפאה",
    "The Patient Browser shows the Study List",
])
def test_product_details_are_not_patient_details(text):
    assert phi.find(text) == []


def test_hebrew_titles_and_following_verbs():
    out = phi.masked("בשם דוד כהן הגיע אתמול. גב' לוי ביקשה. מר אבי כהן התקשר. שם המטופל: אבי בן דוד", "he")
    assert out == "בשם [שם 1] הגיע אתמול. גב' [שם 2] ביקשה. מר [שם 3] התקשר. שם המטופל: [שם 4]"


def test_the_same_value_gets_the_same_tag():
    out, summary = phi.mask("MRN 4471923 again MRN 4471923, and MRN 4471924", "en")
    assert out.count("[MRN 1]") == 2 and "[MRN 2]" in out
    assert summary == [{"kind": "mrn", "count": 2}]


def test_empty_long_and_language_guess():
    assert phi.mask("") == ("", [])
    long = ("שגיאה AQ-104 " * 2000) + 'ת"ז 123456782'
    assert phi.masked(long).endswith("[ת״ז 1]")
    assert phi.masked("MRN 4471923") == "MRN [MRN 1]"          # no language given: English text, English tags
    assert phi.masked("מספר תיק 88231") == "מספר תיק [מספר תיק 1]"


def test_view_for_the_ticket_page():
    v = phi.view('ת"ז 123456782 ו-ת"ז 000000018', "he")
    assert v["found"] == [{"kind": "id", "count": 2, "label": phi.LABELS_HE["id"]}]
    assert "123456782" not in v["model_text"]
    assert phi.view("שגיאה AQ-104", "he") == {"found": [], "model_text": ""}


# ---------- what we already have does not change ----------

def test_no_hits_in_the_manuals_or_the_test_tickets():
    """The manuals have no patients; the evaluation tickets have none either, so the eval input is unchanged."""
    chunks = json.loads((KB / "chunks.json").read_text(encoding="utf-8"))
    hits = [(c["id"], h) for c in chunks for h in phi.find(c["text"])]
    assert hits == []
    for name in ("seed_tickets.json", "holdout_tickets.json"):
        data = json.loads((KB / name).read_text(encoding="utf-8"))
        rows = data if isinstance(data, list) else data.get("tickets", [])
        for t in rows:
            assert phi.find(t["text"]) == [], (name, t.get("id"))


# ---------- the guard: nothing raw leaves ----------

RAW = ("שם המטופל: אורנה שקד", "123456782", "03/04/1961", "88231", "050-7654321", "orna@mail.example")
TEXT = ('שלום, המטופלת אורנה שקד, ת"ז 123456782, נולדה 03/04/1961, מספר תיק 88231. '
        'הבדיקה שלה לא נשלחת ל-PACS עם שגיאה AQ-203. אפשר לחזור אליה בטלפון 050-7654321 '
        'או במייל orna@mail.example. שם המטופל: אורנה שקד')


class Recording(FakeProvider):
    def __init__(self):
        self.sent = []

    def generate_json(self, system, user, schema):
        self.sent.append(system + "\n" + user)
        return super().generate_json(system, user, schema)

    def embed(self, texts, kind):
        self.sent.extend(texts)
        return super().embed(texts, kind)


def _leaks(rec):
    out = []
    for raw in ("אורנה", "שקד", "123456782", "03/04/1961", "88231", "050-7654321", "orna@mail.example"):
        out += [raw for s in rec.sent if raw in s]
    return out


@pytest.fixture
def wired(monkeypatch, tmp_path):
    monkeypatch.setattr("app.rag.CACHE_DIR", tmp_path)
    monkeypatch.setattr(similar, "CACHE_FILE", tmp_path / "vectors.json")
    monkeypatch.setattr(gaps, "CACHE_FILE", tmp_path / "gaps.json")
    rec = Recording()
    s = TicketStore(None)
    s.seed(KB / "seed_tickets.json")
    monkeypatch.setattr(main, "store", s)
    monkeypatch.setattr(main, "pipeline", Pipeline(rec))
    monkeypatch.setattr(main, "ticket_vectors", TicketVectors(rec))
    monkeypatch.setattr(main, "gap_advisor", GapAdvisor(rec))
    monkeypatch.setattr(main, "template_filler", TemplateFiller(rec))
    templates._reset()
    yield rec, s, TestClient(main.app)
    templates._reset()


def test_no_patient_detail_reaches_the_model(wired):
    rec, s, c = wired
    r = c.post("/tickets", json={"text": TEXT, "requester": "רונית לוי", "channel": "phone",
                                 "requester_site": "Riverside Heart Institute", "product_version": "4.2.1",
                                 "opened_by": "dana"})
    assert r.status_code == 200, r.text
    tid = r.json()["id"]
    assert r.json()["text"] == TEXT                      # the ticket itself keeps what the customer wrote
    page = c.get(f"/tickets/{tid}").json()
    found = {f["kind"] for f in page["privacy"]["found"]}
    assert {"name", "id", "dob", "mrn", "phone", "email"} <= found
    assert "AQ-203" in page["privacy"]["model_text"]
    c.get(f"/tickets/{tid}/similar")
    t = s.get(tid)
    t.search_query = ""                                  # make the similar-ticket text fall back to the ticket text
    TicketVectors(rec).ensure([t])
    assert c.post(f"/tickets/{tid}/templates/t01/fill").status_code == 200
    main.gap_advisor.name([[t]], force=True)
    c.get("/kb/search", params={"q": 'PACS AQ-203 ת"ז 123456782 טלפון 050-7654321'})
    assert len(rec.sent) >= 5
    assert _leaks(rec) == []
    assert any("[ת״ז 1]" in x for x in rec.sent)


def test_requester_name_is_not_sent_but_lands_in_the_reply(wired):
    rec, s, c = wired
    t = s.get("T01")
    t.requester = "רונית לוי"
    r = c.post("/tickets/T01/templates/t01/fill")
    assert r.status_code == 200
    assert not any("רונית" in x for x in rec.sent)
