"""The labeled complaint set (data/tickets/complaint_tickets.json): fictional tickets in Hebrew and English, each
with the facts a correct model would extract and the level the procedure expects. This checks the code's half of
the decision: given correct facts plus the warning-word net, the level matches, and no reportable ticket is missed.
How well Gemini extracts the facts is measured live by scripts/eval_complaints.py, not here."""
import json
from collections import Counter
from pathlib import Path

import pytest

from app.complaints import level_of, warning_words

_DATA = Path(__file__).resolve().parents[2] / "data" / "tickets"
SET = json.loads((_DATA / "complaint_tickets.json").read_text("utf-8"))
# held out: written before tuning the prompt on SET's results; only the code's half is checked here
HOLDOUT = json.loads((_DATA / "complaint_holdout.json").read_text("utf-8"))


def _level(case, facts=None):
    f = facts if facts is not None else case["facts"]
    return level_of(f["alleges_deficiency"], f["patient_impact"], f["measurements_may_be_wrong"],
                    warning_words(case["text"]), f["clinical_data_affected"])


def test_the_set_is_balanced():
    levels = Counter(c["level"] for c in SET)
    assert levels["potentially_reportable"] >= 5 and levels["possible_complaint"] >= 5 and levels["none"] >= 5
    assert {c["language"] for c in SET} == {"he", "en"}
    assert len({c["id"] for c in SET}) == len(SET)


@pytest.mark.parametrize("case", SET + HOLDOUT, ids=[c["id"] for c in SET + HOLDOUT])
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
    assert set(caught) == {"C02", "C03", "C04", "C05", "C22"}   # wrong patient, repeat imaging, a reported complication


def test_flag_rate_on_the_set():
    rates = Counter(_level(c) for c in SET)
    flagged = rates["possible_complaint"] + rates["potentially_reportable"]
    assert flagged == sum(1 for c in SET if c["level"] != "none")


def test_the_set_the_backend_runs_is_the_labeled_set_without_the_answers():
    kb = json.loads((Path(__file__).resolve().parents[1] / "app" / "kb" / "complaint_eval_tickets.json").read_text("utf-8"))
    assert [(k["id"], k["text"], k["language"]) for k in kb] == [(c["id"], c["text"], c["language"]) for c in SET + HOLDOUT]
    assert all(set(k) == {"id", "language", "text"} for k in kb)   # no expected level or facts in the app


def test_the_start_run_logs_one_line_a_ticket(monkeypatch, caplog):
    import logging
    from app import main
    from app.llm import FakeProvider
    from app.rag import Pipeline
    monkeypatch.setattr(main, "pipeline", Pipeline(FakeProvider()))
    monkeypatch.setenv("SEED_GAP_SECONDS", "0")
    with caplog.at_level(logging.INFO):
        main._classify_complaint_set()
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("COMPLAINT_JSON ")]
    assert len(lines) == len(SET) + len(HOLDOUT)
    rec = json.loads(lines[0].split(" ", 1)[1])
    assert rec["id"] == SET[0]["id"] and "level" in rec["complaint"] and "clinical_data_affected" in rec["facts"]
