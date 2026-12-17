"""Attachments on tickets and the separate subject on a new ticket (app/attachments.py, app/main.py)."""
import io
import zipfile

import pytest
from fastapi.testclient import TestClient

from app import attachments as att
from app import main
from app.main import app, model_text
from app.tickets import TicketStore

client = TestClient(app)


@pytest.fixture(autouse=True)
def fresh_store(monkeypatch):
    monkeypatch.setattr(main, "store", TicketStore())

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
PDF = b"%PDF-1.4\n%fake\n"


def zip_bytes(files: dict, encrypt_first: bool = False) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, d in files.items():
            z.writestr(n, d)
    data = bytearray(buf.getvalue())
    if encrypt_first:  # set the "encrypted" flag on the first local and central header
        data[6] |= 1
        cd = data.find(b"PK\x01\x02")
        data[cd + 8] |= 1
    return bytes(data)


def new_ticket(**extra) -> dict:
    body = {"text": "התמונות מהאנגיו לא מגיעות ל-ArteriQ מאז הבוקר", "requester": "דנה לוי", "requester_phone": "03-000-1111",
            "product_version": "4.2.3", "opened_by": "dana", **extra}
    r = client.post("/tickets", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def upload(tid: str, name: str, data: bytes, by: str = ""):
    return client.post(f"/tickets/{tid}/attachments", params={"name": name, "by": by}, content=data,
                       headers={"Content-Type": "application/octet-stream"})


# ---------- subject ----------

def test_subject_and_text_are_kept_apart():
    t = new_ticket(subject="  תמונות לא מגיעות   מהאנגיו ")
    assert t["subject"] == "תמונות לא מגיעות מהאנגיו"
    assert t["text"].startswith("התמונות")


def test_no_subject_is_made_from_the_first_line():
    t = new_ticket()
    assert t["subject"] == t["text"]


def test_subject_too_short_or_too_long_is_refused():
    assert client.post("/tickets", json={"text": "abcdefg", "subject": "ab", "product_version": "4.2.3",
                                         "opened_by": "dana"}).status_code == 422
    assert client.post("/tickets", json={"text": "abcdefg", "subject": "x" * 151, "product_version": "4.2.3",
                                         "opened_by": "dana"}).status_code == 422


def test_model_reads_the_subject_only_when_the_agent_wrote_one():
    own = main.store.get(new_ticket(subject="Images stopped arriving")["id"])
    assert model_text(own).startswith("Images stopped arriving\n\n")
    plain = main.store.get(new_ticket()["id"])
    assert model_text(plain) == plain.text


def test_subject_can_be_edited_and_the_history_keeps_the_old_one():
    t = new_ticket(subject="נושא ראשון")
    r = client.patch(f"/tickets/{t['id']}", json={"subject": "נושא מתוקן"})
    assert r.status_code == 200
    assert r.json()["subject"] == "נושא מתוקן"
    assert any("נושא ראשון" in e["text"] for e in r.json()["events"])
    assert client.patch(f"/tickets/{t['id']}", json={"subject": "<"}).status_code == 422


def test_hebrew_subject_does_not_change_an_english_ticket_language():
    t = new_ticket(subject="תמונות לא מגיעות", text="Images from the angio system stopped arriving this morning")
    assert t["language"] == "en"


# ---------- attachments: happy path ----------

def test_upload_list_download_and_delete_a_picture():
    t = new_ticket()
    r = upload(t["id"], "צילום מסך.png", PNG, by="yossi")
    assert r.status_code == 200, r.text
    a = r.json()["attachments"][0]
    assert (a["name"], a["kind"], a["type"], a["size"], a["by"]) == ("צילום מסך.png", "image", "image/png", len(PNG), "yossi")
    assert any("צורף קובץ" in e["text"] for e in r.json()["events"])
    d = client.get(f"/tickets/{t['id']}/attachments/{a['id']}")
    assert d.status_code == 200 and d.content == PNG
    assert d.headers["content-type"] == "image/png"
    assert d.headers["x-content-type-options"] == "nosniff"
    assert "sandbox" in d.headers["content-security-policy"]
    assert d.headers["content-disposition"].startswith("inline;")
    assert client.get(f"/tickets/{t['id']}/attachments/{a['id']}", params={"download": "1"}).headers[
        "content-disposition"].startswith("attachment;")
    r = client.delete(f"/tickets/{t['id']}/attachments/{a['id']}", params={"by": "yossi"})
    assert r.status_code == 200 and r.json()["attachments"] == []
    assert any("קובץ נמחק" in e["text"] for e in r.json()["events"])
    assert client.get(f"/tickets/{t['id']}/attachments/{a['id']}").status_code == 404


def test_other_allowed_types():
    t = new_ticket()
    docx = zip_bytes({"[Content_Types].xml": "<x/>", "word/document.xml": "<w/>"})
    logs = zip_bytes({"logs/app.log": "ok", "logs/dicom.txt": "ok"})
    mp4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 32
    for name, data, kind in [("guide.pdf", PDF, "pdf"), ("report.docx", docx, "office"), ("trace.log", "שגיאה 42\n".encode(), "text"),
                             ("logs.zip", logs, "zip"), ("screen.mp4", mp4, "video"), ("photo.JPG", b"\xff\xd8\xff\xe0" + b"0" * 20, "image")]:
        r = upload(t["id"], name, data)
        assert r.status_code == 200, (name, r.text)
        assert r.json()["attachments"][-1]["kind"] == kind
    non_image = r.json()["attachments"][0]
    assert client.get(f"/tickets/{t['id']}/attachments/{non_image['id']}").headers["content-disposition"].startswith("attachment;")


# ---------- attachments: refused ----------

@pytest.mark.parametrize("name,data", [
    ("virus.exe", b"MZ\x90\x00"),
    ("pic.svg", b"<svg onload=alert(1)>"),
    ("page.html", b"<script>alert(1)</script>"),
    ("fake.png", b"MZ\x90\x00 not a png"),
    ("fake.pdf", b"<html>"),
    ("macro.docx", zip_bytes({"[Content_Types].xml": "<x/>", "word/document.xml": "<w/>", "word/vbaProject.bin": "x"})),
    ("not-office.docx", zip_bytes({"a.txt": "x"})),
    ("tools.zip", zip_bytes({"readme.txt": "x", "bin/setup.EXE": "MZ"})),
    ("nested.zip", zip_bytes({"inner.zip": "PK"})),
    ("script.zip", zip_bytes({"run.ps1": "x"})),
    ("locked.zip", zip_bytes({"a.txt": "x"}, encrypt_first=True)),
    ("binary.txt", b"abc\x00def"),
    ("latin.log", "café".encode("latin-1")),
    ("old.doc", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"),
    ("noext", PNG),
    ("empty.png", b""),
])
def test_refused_files(name, data):
    t = new_ticket()
    r = upload(t["id"], name, data)
    assert r.status_code in (413, 415), (name, r.status_code, r.text)
    assert client.get(f"/tickets/{t['id']}").json()["attachments"] == []


def test_too_big_is_refused_before_it_is_kept():
    t = new_ticket()
    r = upload(t["id"], "big.log", b"a" * (att.MAX_FILE_BYTES + 1))
    assert r.status_code == 413


def test_ten_files_per_ticket():
    t = new_ticket()
    for i in range(att.MAX_PER_TICKET):
        assert upload(t["id"], f"n{i}.txt", b"note").status_code == 200
    r = upload(t["id"], "one-more.txt", b"note")
    assert r.status_code == 409


def test_total_cap(monkeypatch):
    t = new_ticket()
    monkeypatch.setattr(att, "MAX_TOTAL_BYTES", main.store.attachment_bytes() + 5)
    assert upload(t["id"], "a.txt", b"12345678").status_code == 507


def test_unknown_agent_and_wrong_ids():
    t = new_ticket()
    assert upload(t["id"], "a.txt", b"x", by="nobody").status_code == 422
    assert upload("T999", "a.txt", b"x").status_code == 404
    assert client.get(f"/tickets/{t['id']}/attachments/../../etc").status_code == 404
    assert client.get(f"/tickets/{t['id']}/attachments/fnotreal").status_code == 422
    other = new_ticket()
    a = upload(other["id"], "a.txt", b"x").json()["attachments"][0]
    assert client.get(f"/tickets/{t['id']}/attachments/{a['id']}").status_code == 404  # file of another ticket


# ---------- names ----------

@pytest.mark.parametrize("raw,clean", [
    ("../../etc/passwd.txt", "passwd.txt"),
    ("C:\\Users\\x\\shot.PNG", "shot.png"),
    ("a\u202egnp.exe", "agnp.exe"),
    ("  .hidden.log ", "hidden.log"),
    ('bad<>:"|?*.txt', "bad_______.txt"),
    ("x" * 300 + ".pdf", "x" * 116 + ".pdf"),
    ("", "file"),
])
def test_clean_name(raw, clean):
    assert att.clean_name(raw) == clean


def test_download_header_is_safe_for_any_name():
    t = new_ticket()
    a = upload(t["id"], 'דוח "חשוב"; a.txt', b"x").json()["attachments"][0]
    cd = client.get(f"/tickets/{t['id']}/attachments/{a['id']}").headers["content-disposition"]
    assert "\n" not in cd and cd.count('"') == 2
    assert "filename*=UTF-8''" in cd
