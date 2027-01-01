"""Patient details are hidden before ticket text goes to the model (app/phi.py).

Two kinds of tests: the patterns themselves, and a guard that runs every path where ticket text reaches the
model (analysis, template fill, gap names, similar-ticket vectors, hybrid search) with a fake model that records
everything it is sent, and checks that no patient detail from the ticket is in it.
All names, numbers and addresses here are made up.
"""
import json
import re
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


# ---------- gaps found in review (Jan 2027): each of these leaked before ----------

def _fully_masked(text, raw_parts):
    out = phi.masked(text)
    for raw in raw_parts:
        assert raw not in out, (text, out)
    return out


@pytest.mark.parametrize("text,raw", [
    ("Patient name: John Smith", ["John", "Smith"]),
    ("Patient Name: John Smith", ["John", "Smith"]),
    ("PATIENT NAME: JOHN SMITH", ["JOHN", "SMITH"]),
    ("Patient's name: John Smith", ["John", "Smith"]),
    ("Pt name: John Smith", ["John", "Smith"]),
    ("Mr. Cohen called about the export", ["Cohen"]),
    ("MR. COHEN", ["COHEN"]),
    ("mr. avi cohen said the study is missing", ["avi", "cohen"]),
    ("Patient name: john Smith", ["john", "Smith"]),
])
def test_english_name_cues_in_any_case(text, raw):
    _fully_masked(text, raw)


def test_english_name_cue_keeps_the_words_after_the_name():
    assert phi.masked("mr. avi cohen said hi", "en") == "mr. [NAME 1] said hi"
    assert phi.masked("PATIENT NAME: JOHN SMITH DOB 1961", "en") == "PATIENT NAME: [NAME 1] DOB [DOB 1]"
    assert phi.masked("Patient name: John Smith\nDOB 1961", "en") == "Patient name: [NAME 1]\nDOB [DOB 1]"


@pytest.mark.parametrize("text,raw", [
    ("Patient: John Smith", ["John", "Smith"]),
    ("patient: Smith, John", ["Smith", "John"]),
    ("Patient name - John Smith", ["John", "Smith"]),
    ("Patient name = John Smith", ["John", "Smith"]),
    ("PATIENT: SMITH, JOHN", ["SMITH", "JOHN"]),
])
def test_separators_after_an_english_cue(text, raw):
    _fully_masked(text, raw)


@pytest.mark.parametrize("text,raw", [
    ("שם המטופל: \u200fאבי כהן", ["אבי", "כהן"]),
    ("שם המטופל:\u200fאבי כהן", ["אבי", "כהן"]),
    ("המטופל\u200f דוד כהן, הבדיקה לא נשלחה", ["דוד", "כהן"]),
    ("המטופל: אבי\u200f כהן, הבדיקה לא נשלחה", ["אבי", "כהן"]),
    ("Patient name:\u200f John Smith", ["John", "Smith"]),
    ('ת"ז:\u200f 123456782', ["123456782"]),
])
def test_direction_marks_do_not_stop_masking(text, raw):
    _fully_masked(text, raw)


def test_the_same_name_with_and_without_marks_gets_one_tag():
    assert phi.masked("בשם אבי כהן, ושוב בשם אבי\u200f כהן", "he").count("[שם 1]") == 2


def test_niqqud_inside_a_hebrew_name():
    assert phi.masked("שם המטופל: מִשְׁה כֹּהֵן", "he") == "שם המטופל: [שם 1]"
    assert phi.masked("מר כֹּהֵן התקשר", "he") == "מר [שם 1] התקשר"


@pytest.mark.parametrize("text,digits", [
    ('ת"ז: 039-337-423', "039337423"),
    ("ID 123-45-6782", "123456782"),
    ("מספר זהות 1234 5678 2", "123456782"),
    ("ת.ז: 12345678-2", "123456782"),
    ("03933742-3", "039337423"),
])
def test_ids_written_with_separators(text, digits):
    out = phi.masked(text)
    assert re.search(r"\[(?:ID|ת״ז) 1\]", out) and not re.search(r"\d", re.sub(r"\[[^\]]*\]", "", out)), out
    assert phi.id_checksum_ok(digits)


def test_separated_id_shapes_that_stay():
    assert phi.find("version 4.2.1 on 12345678-9") == []   # 8 digits and a dash, but the check digit is wrong
    assert phi.find("Event ID 10016 in the log") == []      # a bare "ID" needs 9 digits
    assert phi.masked("ID number: 55123 and 12 units", "en") == "ID number: [ID 1] and 12 units"
    assert phi.masked('ת"ז 123456782 2023', "he") == 'ת"ז [ת״ז 1] 2023'


@pytest.mark.parametrize("text,raw", [
    ("patient name: José García", ["Jos", "Garc"]),
    ("patient name: McDonald", ["Donald", "Mc"]),
    ("patient name: DeShawn Jones", ["Shawn", "Jones"]),
    ("Patient name: Zoë Müller", ["Zo", "ller"]),
    ("named O'Brien", ["Brien"]),
    ("Patient name: O'Brien-Smith", ["Brien", "Smith"]),
])
def test_accented_and_inner_capital_names(text, raw):
    out = _fully_masked(text, raw)
    assert out.endswith("[NAME 1]"), out                    # one whole tag, no letters left after it


@pytest.mark.parametrize("text", [
    "a patient name is written in Hebrew letters",
    "patient name field shows garbage",
    "Patient name: unknown",
    "Patient: Male, 65",
    "Patient: PACS error",
    "patient: CT scan",
    "took 300 ms. Then it froze",
    "The MS. Word export",
    "the file was renamed Backup",
    "script name: Backup",
    "mr cohen",                                              # lower case with no dot is not a title
])
def test_case_insensitive_cues_do_not_mask_ordinary_words(text):
    assert phi.find(text) == []


def test_the_fresh_set_mask_is_unchanged():
    """An evaluation run on the fresh set is pending; only F11 (a phone) and F12 (a patient) are masked, as before."""
    data = json.loads((KB / "fresh_tickets.json").read_text(encoding="utf-8"))
    hits = {t["id"]: phi.masked(t["text"], t["language"]) for t in data if phi.find(t["text"])}
    assert list(hits) == ["F11", "F12"]
    assert "תתקשרו [טלפון 1] (רונית)" in hits["F11"]
    assert "Patient [NAME 1], DOB [DOB 1]." in hits["F12"]
