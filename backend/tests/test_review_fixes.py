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


# ---------- 19: per-minute limits on model-backed endpoints, and a clear daily-cap message ----------

class _FakePipeline:
    def __init__(self, error=None):
        self.error, self.retrieves, self.analyses = error, 0, 0

    def retrieve(self, q, extra_keyword_query="", k=6):
        self.retrieves += 1
        return []

    def analyze(self, text, language, version):
        self.analyses += 1
        raise self.error


def test_auto_search_falls_back_to_keywords_over_the_per_minute_limit(monkeypatch):
    p = _FakePipeline()
    monkeypatch.setattr(main, "pipeline", p)
    monkeypatch.setattr(main, "_search_limit", main._PerMinute(2))
    modes = [client.get("/kb/search", params={"q": "AQ-104 association rejected"}).json()["mode"] for _ in range(4)]
    assert modes == ["hybrid", "hybrid", "keyword", "keyword"] and p.retrieves == 2
    r = client.get("/kb/search", params={"q": "AQ-104 association rejected"})
    assert r.status_code == 200 and r.json()["results"]  # keyword results, no error


def test_reanalyze_is_limited_per_minute_with_a_hebrew_429(monkeypatch):
    from app.llm import ModelError
    tid = _new_ticket()["id"]
    p = _FakePipeline(ModelError("HTTP 503: overloaded"))
    monkeypatch.setattr(main, "pipeline", p)
    monkeypatch.setattr(main, "_reanalyze_limit", main._PerMinute(2))
    assert [client.post(f"/tickets/{tid}/analyze").status_code for _ in range(2)] == [200, 200]
    r = client.post(f"/tickets/{tid}/analyze")
    assert r.status_code == 429 and r.json()["detail"] == main.REANALYZE_LIMIT_HE and p.analyses == 2


def test_daily_cap_gives_its_own_message(monkeypatch):
    from app.llm import GeminiProvider, ModelCapReached, ModelError
    g = GeminiProvider("not-a-real-key")
    g.max_per_day = 0
    try:
        g._count_call()
        raise AssertionError("no cap error")
    except ModelCapReached as e:
        assert isinstance(e, ModelError)  # every existing `except ModelError` still catches it
    tid = _new_ticket()["id"]
    monkeypatch.setattr(main, "pipeline", _FakePipeline(ModelCapReached("daily model call cap reached")))
    monkeypatch.setattr(main, "_reanalyze_limit", main._PerMinute(5))
    t = client.post(f"/tickets/{tid}/analyze").json()
    assert t["analysis_error"] == main.MODEL_CAP_HE and "מחר" in t["analysis_error"]
    monkeypatch.setattr(main, "pipeline", _FakePipeline(ModelError("HTTP 503: overloaded")))
    assert client.post(f"/tickets/{tid}/analyze").json()["analysis_error"] == main.MODEL_BUSY_HE


# ---------- 16: the demo history moves with the clock ----------

class _DemoDB:
    """Keeps ticket rows plus the feedback and escalation rows, and loads them back the way db.py does."""

    def __init__(self):
        self.rows, self.feedback, self.escalations = {}, {}, {}

    def load_tickets(self):
        return [r | {"feedback": self.feedback.get(i, {}), "escalation": self.escalations.get(i)}
                for i, r in self.rows.items()]

    def upsert_tickets(self, rows):
        for r in rows:
            self.rows[r["id"]] = dict(r)

    def insert_demo(self, rows, feedback, escalations):
        self.upsert_tickets(rows)
        self.feedback.update({i: {"helpful": h, "comment": ""} for i, h, _ in feedback})
        self.escalations.update({i: {"tier": tier, "reason": r, "note": n, "at": at} for i, tier, r, n, at in escalations})


def _start(db, at):
    """What main.py does with the demo history on a start, with the clock at `at`."""
    from app.demo import generate
    from app.team import demo_at_risk_shifts
    s = TicketStore(db)
    s.load(SEEDS)
    s.add_demo(generate(at))
    s.shift_demo_to(at)
    s.place_demo_at_risk(demo_at_risk_shifts(s.list(), at))
    return s


def _numbers(s, at):
    from app import complaints
    from app.dashboard import Filters, build
    demo = [t for t in s.list() if t.demo]
    d = build(demo, Filters(), at, main._agents_out())
    return d["total"], d["kpis"]["sla_pct"], d["kpis"]["open_now"], sum(1 for t in demo if complaints.flagged(t))


def test_demo_history_keeps_the_default_30_days_full_after_a_restart_weeks_later():
    from datetime import datetime, timedelta, timezone
    seeded = datetime(2026, 12, 17, 10, 0, tzinfo=timezone.utc)
    later = seeded + timedelta(days=20)
    db = _DemoDB()
    first = _numbers(_start(db, seeded), seeded)
    assert first[3] > 0 and first[0] > 0  # flagged complaints: the same count after the move (checked below)
    # without the shift the stored history ages: far fewer tickets in the default 30 days
    aged = TicketStore(_DemoDB())
    aged.db.rows, aged.db.feedback, aged.db.escalations = dict(db.rows), db.feedback, db.escalations
    aged.load(SEEDS)
    assert _numbers(aged, later)[0] < first[0] * 0.6
    # a restart 20 days later loads the saved rows and moves them: the same numbers as on the day it was seeded
    again = _start(db, later)
    assert _numbers(again, later) == first
    newest = max(t.updated_at for t in again.list() if t.demo)
    assert newest <= later and later - newest < timedelta(days=1)
    assert max(r["updated_at"] for r in db.rows.values() if r["demo"]) == newest  # saved, not only in memory
