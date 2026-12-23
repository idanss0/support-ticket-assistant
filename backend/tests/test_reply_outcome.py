"""AI reliability (app/reply_outcome.py): what became of the model's draft when the ticket was resolved."""
from datetime import datetime, timezone

from fastapi.testclient import TestClient

from app import main
from app.demo import generate
from app.reply_outcome import demo_outcome_for, outcome_of, similarity
from app.tickets import Ticket, TicketStore

NOW = datetime(2026, 12, 23, 10, 0, tzinfo=timezone.utc)
DRAFT = "כדי לפתור את הבעיה יש לפתוח את מסך ההגדרות, לבחור DICOM ולוודא שה-AE Title תואם (מדריך משתמש, עמ' 12)."


def tk(answer=DRAFT, answer_by="model", model_answer=DRAFT, status="answered", **kw):
    return Ticket(id="T50", text="x", subject="x", language="he", answer=answer, answer_by=answer_by,
                  model_answer=model_answer, answer_status=status, created_at=NOW, updated_at=NOW, **kw)


def test_unchanged_draft_is_as_is():
    o = outcome_of(tk(), NOW)
    assert (o.outcome, o.similarity) == ("as_is", 1.0)


def test_only_whitespace_changed_is_as_is():
    o = outcome_of(tk(answer=DRAFT.replace(" ", "  ") + "\n", answer_by="agent"), NOW)
    assert o.outcome == "as_is"


def test_small_edit_is_edited_and_rewrite_is_discarded():
    edited = outcome_of(tk(answer="שלום רב, " + DRAFT + " אם זה לא עוזר נחזור אליכם.", answer_by="agent"), NOW)
    assert edited.outcome == "edited" and 0.5 <= edited.similarity < 1
    rewritten = outcome_of(tk(answer="Please restart the workstation and call us back tomorrow morning.",
                              answer_by="agent"), NOW)
    assert rewritten.outcome == "discarded" and rewritten.similarity < 0.5


def test_deleted_draft_is_discarded():
    assert outcome_of(tk(answer="", answer_by="none"), NOW).outcome == "discarded"


def test_no_draft_or_clinical_is_not_judged():
    assert outcome_of(tk(answer="", answer_by="none", model_answer=""), NOW) is None
    assert outcome_of(tk(status="clinical"), NOW) is None


def test_older_ticket_without_model_answer_uses_its_unedited_answer():
    assert outcome_of(tk(model_answer=""), NOW).outcome == "as_is"


def test_similarity_edges():
    assert similarity("", "x") == 0.0 and similarity("a b", "a  b") == 1.0
    assert 0 <= similarity("א" * 50000, "ב" * 50000) <= 1  # very long input stays bounded (MAX_COMPARE)


def test_demo_outcomes_are_stable_and_varied():
    tickets = generate(NOW)
    first = {t.id: demo_outcome_for(t) for t in tickets}
    again = {t.id: demo_outcome_for(t) for t in generate(NOW)}
    assert {k: v and v.outcome for k, v in first.items()} == {k: v and v.outcome for k, v in again.items()}
    judged = [v.outcome for v in first.values() if v]
    assert {"as_is", "edited", "discarded"} == set(judged)
    assert all(first[t.id] is None for t in tickets if t.status != "resolved" or t.answer_status == "clinical")


def test_fill_runs_once():
    s = TicketStore()
    s.add_demo(generate(NOW))
    n = s.fill_demo_reply_outcomes(demo_outcome_for)
    assert n > 100 and s.fill_demo_reply_outcomes(demo_outcome_for) == 0


def test_resolving_records_the_outcome_and_model_answer_survives_an_edit(monkeypatch):
    s = TicketStore()
    monkeypatch.setattr(main, "store", s)
    c = TestClient(main.app)
    t = s.create("התמונות לא מגיעות מה-PACS", opened_by="dana")
    t.model_answer, t.answer, t.answer_by, t.answer_status = DRAFT, DRAFT, "model", "answered"
    t.urgency, t.category = "medium", "dicom_images"
    r = c.patch(f"/tickets/{t.id}", json={"answer": "שלום, " + DRAFT})
    assert r.status_code == 200 and r.json()["model_answer"] == DRAFT and r.json()["answer_by"] == "agent"
    r = c.patch(f"/tickets/{t.id}", json={"status": "resolved", "resolution": "עדכון AE Title פתר",
                                          "resolution_code": "docs_steps"})
    assert r.status_code == 200, r.text
    assert r.json()["reply_outcome"]["outcome"] == "edited"
    assert [x["id"] for x in c.get("/tickets?reply=edited&demo=0").json()] == [t.id]
    assert c.get("/tickets?reply=bogus").status_code == 422
    d = c.get("/dashboard?demo=0").json()["ai"]["replies"]
    assert (d["judged"], d["edited"], d["edited_pct"]) == (1, 1, 100.0)
    assert d["by_category"][0]["key"] == "dicom_images"
