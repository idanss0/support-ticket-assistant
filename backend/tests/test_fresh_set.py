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


def test_one_failing_ticket_does_not_end_the_run(monkeypatch, caplog):
    """Any error (not only ModelError) is logged for that ticket, retried once, and the run goes on."""
    import logging
    from types import SimpleNamespace
    from app import main

    calls = {"F02": 0}

    class P:
        def analyze(self, text, language, version):
            if "boom" in text:
                calls["F02"] += 1
                raise ValueError("odd model output")
            return SimpleNamespace(category="other", urgency="low", answer_status="answered", search_query="q",
                                   sources=[], retrieved=[], answer="a", model="m", triage=None, reason="")

    items = [{"id": "F01", "language": "en", "text": "fine"}, {"id": "F02", "language": "en", "text": "boom"},
             {"id": "F03", "language": "en", "text": "fine too"}]
    tmp = KB / "_test_run_set.json"
    tmp.write_text(json.dumps(items), encoding="utf-8")
    try:
        monkeypatch.setattr(main, "pipeline", P())
        monkeypatch.setenv("SEED_GAP_SECONDS", "0")
        with caplog.at_level(logging.INFO, logger=main.log.name):
            main._analyze_set(tmp.name, "fresh")
    finally:
        tmp.unlink()
    logged = [json.loads(r.getMessage().split("ANALYSIS_JSON ", 1)[1])["id"]
              for r in caplog.records if "ANALYSIS_JSON" in r.getMessage()]
    assert logged == ["F01", "F03"] and calls["F02"] == 2
    assert any("fresh tickets analyzed: 2 (failed: F02)" in r.getMessage() for r in caplog.records)


def test_startup_runs_wait_for_the_warm_up(monkeypatch):
    """The first fresh ticket's seconds must not include embedding the manuals: warm-up runs first."""
    from app import main
    order = []
    monkeypatch.setattr(main, "_warm_index", lambda: order.append("warm"))
    monkeypatch.setattr(main, "_startup_runs", lambda: order.append("runs"))
    main._warm_then_runs()
    assert order == ["warm", "runs"]


def test_from_log_keeps_the_first_fresh_run_and_warns(tmp_path, capsys):
    import importlib.util
    import sys
    spec = importlib.util.spec_from_file_location("eval_script", DATA.parents[1] / "scripts" / "eval.py")
    ev = importlib.util.module_from_spec(spec)
    sys.modules["eval_script"] = ev
    spec.loader.exec_module(ev)
    first = {"id": "F01", "fresh": True, "category": "first", "seconds": 3.0, "model": "m1"}
    again = {"id": "F01", "fresh": True, "category": "second", "seconds": 4.0, "model": "m2"}
    log = tmp_path / "logs.txt"
    log.write_text("\n".join(f"INFO:api:ANALYSIS_JSON {json.dumps(r)}" for r in (first, again)), encoding="utf-8")
    found = {}
    real_score = ev.score
    try:
        ev.score = lambda t, got: found.setdefault(t["id"], got) or got
        rows, model = ev.run_from_log([{"id": "F01"}], log, "fresh")
    finally:
        ev.score = real_score
    assert found["F01"]["category"] == "first" and model == "m1"
    assert "appear more than once" in capsys.readouterr().err


def test_f06_complaint_flag_is_scored_from_the_log():
    """F06's confirmed label says "possibly reportable"; the score reads the level from the logged triage."""
    import importlib.util
    import sys
    spec = importlib.util.spec_from_file_location("eval_script2", DATA.parents[1] / "scripts" / "eval.py")
    ev = importlib.util.module_from_spec(spec)
    sys.modules["eval_script2"] = ev
    spec.loader.exec_module(ev)
    f06 = next(t for t in json.loads((DATA / "fresh_tickets.json").read_text(encoding="utf-8")) if t["id"] == "F06")
    assert f06["expected"]["complaint"] == "potentially_reportable"
    hit = ev.score(f06, {"category": "analysis_reports", "triage": {"complaint": {"level": "potentially_reportable"}}})
    miss = ev.score(f06, {"category": "analysis_reports", "triage": {"complaint": {"level": "none"}}})
    assert hit["complaint_ok"] is True and miss["complaint_ok"] is False
    assert ev.summary([hit, miss])["complaint_ok"] == (0.5, 2)
