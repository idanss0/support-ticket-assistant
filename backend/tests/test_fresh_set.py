"""The fresh set F01-F15: written after the last fix, run once on the final version (ANALYZE_FRESH_ON_START=1).
Its expected answers stay in data/tickets/; the app gets the text only."""
import json
from pathlib import Path

from app import phi

KB = Path(__file__).resolve().parents[1] / "app" / "kb"
DATA = Path(__file__).resolve().parents[2] / "data" / "tickets"


def test_the_app_gets_the_text_only():
    kb = json.loads((KB / "fresh_tickets.json").read_text(encoding="utf-8"))
    data = json.loads((DATA / "fresh_tickets.json").read_text(encoding="utf-8"))
    assert [t["id"] for t in kb] == [t["id"] for t in data] == [f"F{n:02d}" for n in range(1, 16)]
    assert all(set(t) == {"id", "language", "text"} for t in kb)
    assert [t["text"] for t in kb] == [t["text"] for t in data]


def test_every_ticket_has_what_the_score_needs():
    for t in json.loads((DATA / "fresh_tickets.json").read_text(encoding="utf-8")):
        e = t["expected"]
        assert e["urgency"] in ("low", "medium", "high", "critical"), t["id"]
        assert e["category"] in e["acceptable_categories"], t["id"]
        assert e["category"] == "clinical_question" or e["acceptable_answer_status"], t["id"]


def test_patient_details_in_the_fresh_set_are_masked():
    """F11 has a phone number, F12 a patient name and date of birth. (F05's name has no name word before it,
    the known limit in phi.py, so it is not tested here.)"""
    kb = {t["id"]: t for t in json.loads((KB / "fresh_tickets.json").read_text(encoding="utf-8"))}
    assert "052-7781934" not in phi.masked(kb["F11"]["text"], "he")
    f12 = phi.masked(kb["F12"]["text"], "en")
    assert "Rachel Okafor" not in f12 and "14/02/1961" not in f12
