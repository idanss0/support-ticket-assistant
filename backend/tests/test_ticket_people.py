"""The evaluation tickets that are also real inbox tickets (T01-T35) carry full fictional requester details."""
import json
from pathlib import Path

from app.demo import SITES
from app.tickets import registry
from app.validate import clean_email, clean_phone

DATA = Path(__file__).resolve().parents[2] / "data" / "tickets"
KNOWN_SITES = {s[0] for s in SITES}


def _tickets():
    out = json.loads((DATA / "sample_tickets.json").read_text(encoding="utf-8"))
    out += [t for t in json.loads((DATA / "holdout_tickets.json").read_text(encoding="utf-8"))
            if t["id"].startswith("T")]
    return out


def test_t01_to_t35_have_requester_details():
    ids = [t["id"] for t in _tickets()]
    assert ids == [f"T{i:02d}" for i in range(1, 36)]
    for t in _tickets():
        r = t.get("requester") or {}
        assert r.get("name") and r.get("site") and r.get("phone"), t["id"]
        assert r["site"] in KNOWN_SITES, t["id"]
        assert clean_phone(r["phone"]) == r["phone"], t["id"]
        if t["id"] != "T20":  # T20 has no email on purpose (sample set)
            assert r.get("email", "").endswith(".example"), t["id"]
            assert clean_email(r["email"]) == r["email"], t["id"]


def test_held_out_agents_are_known():
    ids = set(registry.ids())
    for t in _tickets():
        if t["id"] >= "T21":
            assert t["opened_by"] in ids and t["assigned_to"] in ids, t["id"]
