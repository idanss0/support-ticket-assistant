"""Team manager screen in three tabs (Dec 23): "דורש טיפול עכשיו" (SLA queue and complaints, the default),
"צוות" (workload), "מגמות" (trends), with three numbers above the tabs. Runs the tab code from frontend/app.js with
Node on the fake DOM of test_frontend_tabs.py; skipped where Node is not installed."""
import json
import re
import shutil
import subprocess

import pytest

from tests.test_frontend_tabs import APP, FAKE_DOM, H_SRC

SRC = re.search(r"const TICKET_TABS[\s\S]*?\nfunction nextTabIndex[\s\S]*?\n}\n", APP).group(0)
TEAM_SRC = re.search(r"const TEAM_TABS[\s\S]*?(?=\nasync function viewTeam)", APP).group(0)
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")

DATA = {"sla_risk": {"breached": 4, "at_risk": 2}, "complaints": {"total": 1}, "workload": {"open": 30},
        "trends": {"sites": [{"rising": True}, {"rising": False}], "versions": [{"rising": True}]}}


def run(body):
    out = subprocess.run(["node", "-e", FAKE_DOM + H_SRC + SRC + TEAM_SRC + "\n" + body], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


BUILD = f"""
const d = {json.dumps(DATA)};
const c = teamCounts(d);
const tabs = teamTabs({{ now: [h("section", {{}}, "sla"), h("section", {{}}, "complaints")], team: [h("section", {{}}, "load")],
  trends: [h("section", {{}}, "trends")] }}, c.tabs);
const [bar, ...panes] = tabs.nodes;
const snap = () => ({{ labels: bar.children.map((b) => b.textContent), hidden: panes.map((p) => p.hidden),
  selected: bar.children.map((b) => b.getAttribute("aria-selected")), saved: state.teamTab }});
"""


@needs_node
def test_counts_and_default_tab():
    s = run(BUILD + "process.stdout.write(JSON.stringify({ c, ...snap(), sizes: panes.map((p) => p.children.length) }));")
    assert s["c"] == {"breached": 4, "at_risk": 2, "complaints": 1, "tabs": {"now": 7, "team": None, "trends": 2}}
    assert s["labels"] == ["דורש טיפול עכשיו (7)", "צוות", "מגמות (2)"]
    assert s["hidden"] == [False, True, True] and s["selected"] == ["true", "false", "false"]
    assert s["sizes"] == [2, 1, 1]  # the act-now tab holds both queues


@needs_node
def test_tab_is_kept_across_a_reload_and_keyboard_follows_rtl():
    s = run(BUILD + """bar.children[2].fire('click');
      const again = teamTabs({ now: [], team: [], trends: [] }, c.tabs);
      const keys = [];
      for (const key of ["ArrowLeft", "ArrowRight", "Home"]) { bar.fire("keydown", { key }); keys.push(state.teamTab); }
      process.stdout.write(JSON.stringify({ reopened: again.nodes.slice(1).map((p) => p.hidden), keys }));""")
    assert s["reopened"] == [True, True, False]   # after a reassign the screen reloads on the same tab
    assert s["keys"] == ["now", "trends", "now"]  # from the last tab, left wraps to the first (RTL)


def test_unknown_saved_tab_falls_back_to_the_first():
    assert 'TEAM_TABS.some((x) => x.id === state.teamTab) ? state.teamTab : TEAM_TABS[0].id' in TEAM_SRC


@needs_node
def test_evaluation_set_is_named_next_to_the_counts():
    s = run("""
const lo = { count: 34, breached: 34, drill: { status: "open_now", evaluation: "1" } };
const note = evalNote(lo);
process.stdout.write(JSON.stringify({ text: note.textContent, none: evalNote({ count: 0 }), out: evalOut(lo),
  outNone: evalOut({ count: 0 }), cls: note.children[0].className }));""")
    assert "34 פניות הערכה פתוחות (34 מהן חורגות עכשיו מה-SLA) לא נספרות כאן" in s["text"] and "לפתוח אותן" in s["text"]
    assert s["none"] is None and s["out"] == " · בלי 34 פניות הערכה" and s["outNone"] == ""
    assert s["cls"] == "badge eval"


def test_evaluation_badge_and_chip_are_in_the_inbox_and_ticket_page():
    assert APP.count("evalBadge(t)") == 3  # inbox table row, inbox list row, ticket page header
    assert 'if (key === "evaluation") return' in APP and '"reply", "evaluation"]' in APP


@needs_node
def test_dashboard_says_which_numbers_leave_the_evaluation_set_out():
    s = run("""
const lo = { in_range: 36, open_now: 34, drill_in_range: { evaluation: "1" } };
process.stdout.write(JSON.stringify({ text: dashEvalNote(lo).textContent, none: dashEvalNote({ in_range: 0 }) }));""")
    assert "36 פניות הערכה בטווח (34 מהן פתוחות עכשיו) לא נספרות בפתוחות עכשיו, ב-SLA ובזמן התגובה הראשונה" in s["text"]
    assert "שאר המספרים כוללים אותן" in s["text"] and s["none"] is None
    assert "dashEvalNote(d.evaluation_left_out)" in APP


@needs_node
def test_breach_labels_say_now_or_the_range():
    s = run("""process.stdout.write(JSON.stringify([inRange({ from: "2026-11-24", to: "2026-12-23" }),
      inRange({ from: "2026-12-23", to: "2026-12-23" }), inRange({ from: "2026-12-17", to: "2026-12-23" })]));""")
    assert s == ["ב-30 ימים", "ביום אחד", "ב-7 ימים"]
    assert 'tile(c.breached, "חורגות עכשיו", "bad")' in APP and '"חורגות עכשיו", "בסיכון", "תלונות"]' in APP
    assert "חריגות ${inRange(d.range)}, מתוך" in APP



TIME_SRC = re.search(r"function fmtLeft[\s\S]*?\n}\n[\s\S]*?function timeCell[\s\S]*?\n}\n", APP).group(0)
SPAN_SRC = re.search(r"function fmtSpan[\s\S]*?\n}\n", APP).group(0)


@needs_node
def test_time_column_puts_a_missed_first_response_first():
    body = """
const cell = (x) => timeCell(x).textContent;
process.stdout.write(JSON.stringify([
  cell({ part: "resolution", response_missed: true, response_over_min: 452, left_min: 354 }),
  cell({ part: "resolution", response_missed: false, left_min: 186 }),
  cell({ part: "response", response_missed: true, response_over_min: 300, left_min: -300 }),
  timeCell({ part: "resolution", response_missed: true, response_over_min: 60, left_min: 90 }).className]));"""
    out = subprocess.run(["node", "-e", FAKE_DOM + H_SRC + SPAN_SRC + TIME_SRC + body], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    late, ok, unanswered, cls = json.loads(out.stdout)
    assert late.startswith("תגובה ראשונה חרגה ב-") and "לפתרון נותרו" in late
    assert ok.startswith("נותרו") and unanswered.startswith("חריגה של") and cls == "bad"
