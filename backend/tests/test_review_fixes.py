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
