"""The labeled complaint set (data/tickets/complaint_tickets.json): fictional tickets in Hebrew and English, each
with the facts a correct model would extract and the level the procedure expects. This checks the code's half of
the decision: given correct facts plus the warning-word net, the level matches, and no reportable ticket is missed.
How well Gemini extracts the facts is measured live by scripts/eval_complaints.py, not here."""
import json
from collections import Counter
from pathlib import Path

import pytest

from app.complaints import level_of, warning_words

SET = json.loads((Path(__file__).resolve().parents[2] / "data" / "tickets" / "complaint_tickets.json").read_text("utf-8"))


def _level(case, facts=None):
    f = facts if facts is not None else case["facts"]
    return level_of(f["alleges_deficiency"], f["patient_impact"], f["measurements_may_be_wrong"],
                    warning_words(case["text"]), f["clinical_data_affected"])


def test_the_set_is_balanced():
    levels = Counter(c["level"] for c in SET)
    assert levels["potentially_reportable"] >= 5 and levels["possible_complaint"] >= 5 and levels["none"] >= 5
    assert {c["language"] for c in SET} == {"he", "en"}
    assert len({c["id"] for c in SET}) == len(SET)


@pytest.mark.parametrize("case", SET, ids=[c["id"] for c in SET])
def test_level_from_correct_facts(case):
    assert _level(case) == case["level"], case["why"]


def test_no_reportable_ticket_is_missed():
    missed = [c["id"] for c in SET if c["level"] == "potentially_reportable" and _level(c) == "none"]
    assert missed == []


def test_the_net_stays_quiet_on_tickets_that_are_not_complaints():
    loud = [(c["id"], warning_words(c["text"])) for c in SET if c["level"] == "none" and warning_words(c["text"])]
    assert loud == []


NOTHING = {"alleges_deficiency": False, "clinical_data_affected": False, "patient_impact": "none",
           "measurements_may_be_wrong": False}


def test_what_the_net_catches_when_the_model_says_nothing():
    """With a model that returns nothing (down, quota, bad output), only the warning words flag. This records how
    much of the reportable set they still catch, so a change to the words shows up as a number."""
    reportable = [c for c in SET if c["level"] == "potentially_reportable"]
    caught = [c["id"] for c in reportable if _level(c, NOTHING) != "none"]
    assert set(caught) == {"C02", "C03", "C04", "C05"}   # wrong patient, repeat imaging, a reported complication


def test_flag_rate_on_the_set():
    rates = Counter(_level(c) for c in SET)
    flagged = rates["possible_complaint"] + rates["potentially_reportable"]
    assert flagged == sum(1 for c in SET if c["level"] != "none")
