"""The evaluation set: tickets that exist to test the model's answers, not customers waiting for help.

These are the 20 sample tickets (sample=True, T01-T20) and the held-out test tickets that were also added to the
inbox (app/kb/holdout_tickets.json, T21-T35 among them). Nobody answers them as a customer would expect, so their
SLA clocks run for days. The team screen (app/team.py) keeps them out of the SLA queue and the workload, and
says so on screen with their count and a link to them. The dashboard and the inbox still show them. A ticket
somebody opens by hand (for example T36) is a real ticket and counts as usual. See docs/wiki/decisions.md 20.
"""
import json
from pathlib import Path

_HOLDOUT = Path(__file__).parent / "kb" / "holdout_tickets.json"


def _holdout_ids() -> frozenset:
    try:
        return frozenset(x["id"] for x in json.loads(_HOLDOUT.read_text(encoding="utf-8")))
    except (OSError, ValueError, KeyError, TypeError):
        return frozenset()


HOLDOUT_IDS = _holdout_ids()


def is_evaluation(t) -> bool:
    return bool(t.sample) or (not t.demo and t.id in HOLDOUT_IDS)
