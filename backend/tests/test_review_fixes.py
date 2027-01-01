"""Fixes from the Jan 1 2027 code review (backend)."""
from pathlib import Path

from fastapi.testclient import TestClient

from app import main
from app.evaluation import is_evaluation
from app.tickets import TicketStore

client = TestClient(main.app)
SEEDS = Path(main.__file__).parent / "kb" / "seed_tickets.json"


def _new_ticket(**kw):
    body = {"text": "AQ-104 on the modality worklist", "product_version": "4.2.3", "opened_by": "dana", **kw}
    r = client.post("/tickets", json=body)
    assert r.status_code == 200, r.text
    return r.json()


# ---------- 20: new ids never take a held-out evaluation id ----------

def test_first_real_ticket_on_a_fresh_store_skips_the_holdout_ids():
    s = TicketStore()
    s.load(SEEDS)  # no database: the 20 samples only, T21-T35 are not in the store
    assert "T21" not in {t.id for t in s.list()}
    t = s.create("A real customer ticket about the worklist", opened_by="dana", product_version="4.2.3")
    assert t.id == "T36" and not is_evaluation(t)


def test_next_id_after_a_database_load_skips_the_holdout_ids():
    class OnlySamples:
        def load_tickets(self):
            s = TicketStore()
            s.seed(SEEDS)
            return [t.model_dump() for t in s.list()]

        def upsert_tickets(self, rows):
            pass

    s = TicketStore(OnlySamples())
    s.load(SEEDS)
    assert s.storage == "database"
    assert s.create("Another real customer ticket", opened_by="dana", product_version="4.2.3").id == "T36"


# ---------- whitespace-only text ----------

def test_whitespace_only_text_is_a_422_and_uses_no_id():
    before = main.store._next
    r = client.post("/tickets", json={"text": "     \n\t   ", "product_version": "4.2.3", "opened_by": "dana"})
    assert r.status_code == 422
    assert main.store._next == before


# ---------- 17: PATCH cannot set "escalated" without an escalation record ----------

def test_patch_refuses_status_escalated_and_points_to_the_escalate_endpoint():
    tid = _new_ticket()["id"]
    r = client.patch(f"/tickets/{tid}", json={"status": "escalated"})
    assert r.status_code == 422
    assert "/escalate" in r.text
    t = client.get(f"/tickets/{tid}").json()
    assert t["status"] == "new" and t["escalation"] is None
    r = client.post(f"/tickets/{tid}/escalate", json={"reason": "bug_suspected"})
    assert r.json()["status"] == "escalated" and r.json()["escalation"]["tier"] == 2


# ---------- 21: the code's complaint flag is saved even with the model off ----------

class _FakeDB:
    """upsert_tickets keeps the last row per id; fail_next makes the next write raise once."""

    def __init__(self):
        self.rows, self.writes, self.fail_next = {}, 0, 0

    def upsert_tickets(self, rows):
        self.writes += 1
        if self.fail_next:
            self.fail_next -= 1
            raise ConnectionError("server closed the connection unexpectedly (host db.example:5432)")
        for r in rows:
            self.rows[r["id"]] = dict(r)


def _store_with(db, monkeypatch):
    s = TicketStore(db)
    for t in main.store.list():
        s._tickets[t.id] = t
    s._next = main.store._next
    monkeypatch.setattr(main, "store", s)
    return s


def test_complaint_flag_from_create_is_written_with_the_model_off(monkeypatch):
    assert main.pipeline is None  # the tests run with no key
    db = _FakeDB()
    _store_with(db, monkeypatch)
    t = _new_ticket(text="The wrong patient's images were shown and the patient was injured")
    assert t["complaint_ai"]["level"] != "none"
    assert db.rows[t["id"]]["complaint_ai"]["level"] == t["complaint_ai"]["level"]
    assert any(e["type"] == "complaint_flag" for e in db.rows[t["id"]]["events"])


# ---------- 26: a failed write is retried, and reported until it goes through ----------

def test_a_failed_ticket_write_is_retried_on_the_next_write(monkeypatch):
    db = _FakeDB()
    s = _store_with(db, monkeypatch)
    db.fail_next = 1
    lost = s.create("This ticket's first write fails", opened_by="dana", product_version="4.2.3").model_dump()
    assert lost["id"] not in db.rows and s.db_error
    assert client.get("/health").json()["storage_error"] is True
    client.patch("/tickets/T02", json={"subject": "Any later write 1"})
    assert db.rows[lost["id"]]["text"] == "This ticket's first write fails"
    assert db.rows["T02"]["subject"] == "Any later write 1"
    assert s.db_error == "" and client.get("/health").json()["storage_error"] is False


def test_the_error_stays_while_the_retry_keeps_failing(monkeypatch):
    db = _FakeDB()
    s = _store_with(db, monkeypatch)
    db.fail_next = 2  # the ticket's own write, then its retry on the next write
    lost = s.create("This ticket waits for two writes", opened_by="dana", product_version="4.2.3").model_dump()
    client.patch("/tickets/T04", json={"subject": "Any later write 2"})  # the retry fails, the patch is written
    assert db.rows["T04"]["subject"] == "Any later write 2" and lost["id"] not in db.rows
    assert s.db_error  # still one ticket missing from the database
    client.patch("/tickets/T04", json={"subject": "Any later write 3"})
    assert lost["id"] in db.rows and s.db_error == ""


def test_a_failed_escalation_write_is_redone_with_its_record(monkeypatch):
    calls = []

    class DB(_FakeDB):
        def add_escalation(self, row, tier, reason, note, at):
            self.writes += 1
            if self.fail_next:
                self.fail_next -= 1
                raise ConnectionError("connection lost")
            calls.append((row["id"], reason))
            self.rows[row["id"]] = dict(row)

    db = DB()
    s = _store_with(db, monkeypatch)
    tid = _new_ticket()["id"]
    db.fail_next = 1
    client.post(f"/tickets/{tid}/escalate", json={"reason": "bug_suspected"})
    assert calls == [] and s.db_error
    client.patch(f"/tickets/{tid}", json={"subject": "Any later write"})
    assert calls == [(tid, "bug_suspected")] and db.rows[tid]["status"] == "escalated" and s.db_error == ""


# ---------- 27: /health says whether storage failed, never the error text ----------

def test_health_hides_the_database_error_text(monkeypatch):
    db = _FakeDB()
    s = _store_with(db, monkeypatch)
    db.fail_next = 1
    s.create("A ticket whose write fails", opened_by="dana", product_version="4.2.3")
    assert "db.example" in s.db_error  # the detail is kept for the log
    h = client.get("/health").json()
    assert h["storage_error"] is True and "db.example" not in str(h) and "5432" not in str(h)
