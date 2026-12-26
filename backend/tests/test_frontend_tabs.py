"""Ticket page tabs (Dec 22): the ticket page splits into "פנייה ותשובה", "פעילות" and "עזרים".
The header, the requester card, the details panel and the banners (complaint, Tier 2, clinical question, resolution)
stay outside the tabs. Runs the tab code from frontend/app.js with Node on a small fake DOM; the Node tests are
skipped where Node is not installed."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
APP = (FRONTEND / "app.js").read_text(encoding="utf-8")
CSS = (FRONTEND / "style.css").read_text(encoding="utf-8")

H_SRC = re.search(r"const RTL_LETTERS[\s\S]*?\nfunction h\([\s\S]*?\n}\n", APP).group(0)
TABS_SRC = re.search(r"const TICKET_TABS[\s\S]*?(?=\n// A refresh after a change on the page)", APP).group(0)
STREAM_SRC = re.search(r"function activityStream\(t\) \{[\s\S]*?\n}\n", APP).group(0)
VIEW_SRC = re.search(r"async function viewTicket\([\s\S]*?\n}\n", APP).group(0)

# just enough DOM for h() and ticketTabs()
FAKE_DOM = r"""
class Node {}
class Text extends Node { constructor(t) { super(); this.data = String(t); } get textContent() { return this.data; } }
class El extends Node {
  constructor(tag) { super(); this.tagName = tag; this.attrs = {}; this.children = []; this.listeners = {}; this.hidden = false;
    this.tabIndex = 0; this.dataset = {}; this.className = "";
    const self = this;
    this.classList = { toggle(c, on) { const s = new Set(self.className.split(" ").filter(Boolean)); on ? s.add(c) : s.delete(c);
      self.className = [...s].join(" "); }, contains(c) { return self.className.split(" ").includes(c); } }; }
  setAttribute(k, v) { this.attrs[k] = String(v); if (k === "id") this.id = String(v); }
  getAttribute(k) { return this.attrs[k]; }
  addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); }
  fire(type, extra = {}) { const e = { target: this, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; }, ...extra };
    for (const fn of this.listeners[type] || []) fn(e); return e; }
  append(...c) { this.children.push(...c); }
  focus() { globalThis.focused = this; }
  get textContent() { return this.children.map((c) => c.textContent).join(""); }
  set textContent(v) { this.children = [new Text(v)]; }
}
globalThis.document = { createElement: (t) => new El(t), createTextNode: (t) => new Text(t), documentElement: { dir: "rtl" },
  addEventListener() {} };
const state = {};
"""


def run(body):
    script = FAKE_DOM + H_SRC + TABS_SRC + STREAM_SRC + "\n" + body
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")

BUILD = """
const card = (name) => h("section", { class: "card" }, name);
const tabs = ticketTabs("T07", { reply: [card("ticket"), card("answer")], activity: [card("activity")], helpers: [card("kb"), null] },
  { activity: 5 });
const [bar, ...panes] = tabs.nodes;
const btn = (i) => bar.children[i];
const snap = () => ({
  labels: bar.children.map((b) => b.textContent),
  selected: bar.children.map((b) => b.getAttribute("aria-selected")),
  tabindex: bar.children.map((b) => b.tabIndex),
  hidden: panes.map((p) => p.hidden),
  saved: state.ticketTab,
});
"""


@needs_node
def test_three_tabs_first_one_open_with_counts():
    s = run(BUILD + "process.stdout.write(JSON.stringify(snap()));")
    assert s["labels"] == ["פנייה ותשובה", "פעילות (5)", "עזרים"]
    assert s["selected"] == ["true", "false", "false"]
    assert s["tabindex"] == [0, -1, -1]          # one tab stop for the whole bar
    assert s["hidden"] == [False, True, True]
    assert s["saved"] == {"id": "T07", "tab": "reply"}


@needs_node
def test_tabs_and_panels_are_linked_for_screen_readers():
    out = run(BUILD + """process.stdout.write(JSON.stringify({
      bar: [bar.getAttribute("role"), bar.getAttribute("aria-label")],
      tabs: bar.children.map((b) => [b.getAttribute("role"), b.id, b.getAttribute("aria-controls"), b.getAttribute("type")]),
      panes: panes.map((p) => [p.getAttribute("role"), p.id, p.getAttribute("aria-labelledby"), p.children.length]),
    }));""")
    assert out["bar"] == ["tablist", "חלקי הפנייה"]
    assert out["tabs"] == [["tab", "tt-reply", "tp-reply", "button"], ["tab", "tt-activity", "tp-activity", "button"],
                           ["tab", "tt-helpers", "tp-helpers", "button"]]
    # a null card (similar tickets on a demo ticket) is left out, not rendered as text
    assert out["panes"] == [["tabpanel", "tp-reply", "tt-reply", 2], ["tabpanel", "tp-activity", "tt-activity", 1],
                            ["tabpanel", "tp-helpers", "tt-helpers", 1]]


@needs_node
def test_click_switches_tab_and_remembers_it():
    s = run(BUILD + "btn(2).fire('click'); process.stdout.write(JSON.stringify({ ...snap(), focus: focused.id }));")
    assert s["selected"] == ["false", "false", "true"]
    assert s["hidden"] == [True, True, False]
    assert s["tabindex"] == [-1, -1, 0]
    assert s["saved"] == {"id": "T07", "tab": "helpers"}
    assert s["focus"] == "tt-helpers"


@needs_node
def test_keyboard_follows_rtl():
    out = run(BUILD + """
    const seq = [];
    for (const key of ["ArrowLeft", "ArrowLeft", "ArrowLeft", "ArrowRight", "End", "Home", "Enter"]) {
      const e = bar.fire("keydown", { key });
      seq.push([state.ticketTab.tab, e.defaultPrevented]);
    }
    process.stdout.write(JSON.stringify(seq));""")
    assert out == [["activity", True], ["helpers", True], ["reply", True],   # left = next in RTL, wraps around
                   ["helpers", True], ["helpers", False], ["reply", True],   # End on the last tab changes nothing
                   ["reply", False]]                                         # other keys are left to the page


def test_next_tab_index_in_ltr_too():
    # the arrows flip on an LTR page (not used today, the UI is RTL)
    src = re.search(r"function nextTabIndex[\s\S]*?\n}\n", APP).group(0)
    if shutil.which("node") is None:
        pytest.skip("node not installed")
    out = subprocess.run(["node", "-e", src + "process.stdout.write(JSON.stringify([nextTabIndex(0,'ArrowRight',3,false),"
                          "nextTabIndex(0,'ArrowLeft',3,false),nextTabIndex(1,'Tab',3,false)]))"],
                         capture_output=True, text=True, check=True).stdout
    assert json.loads(out) == [1, 2, 1]


@needs_node
def test_same_ticket_keeps_its_tab_other_ticket_opens_on_first():
    out = run("""
    state.ticketTab = { id: "T07", tab: "activity" };
    const same = ticketTabs("T07", {}, {});
    const kept = state.ticketTab.tab;
    const other = ticketTabs("T08", {}, {});
    const reset = state.ticketTab;
    state.ticketTab = { id: "T09", tab: "nope" };
    const bad = ticketTabFor("T09");
    process.stdout.write(JSON.stringify({ kept, reset, bad, sameHidden: same.nodes.slice(1).map((p) => p.hidden) }));""")
    assert out["kept"] == "activity"
    assert out["sameHidden"] == [True, False, True]
    assert out["reset"] == {"id": "T08", "tab": "reply"}
    assert out["bad"] == "reply"


@needs_node
def test_count_updates_after_similar_tickets_load():
    out = run(BUILD + """tabs.setCount("helpers", 3); const a = btn(2).textContent;
    tabs.setCount("helpers", 0); const b = btn(2).textContent;
    tabs.select("reply", false); const c = state.ticketTab.tab;
    process.stdout.write(JSON.stringify([a, b, c, globalThis.focused === undefined]));""")
    assert out[:3] == ["עזרים (3)", "עזרים (0)", "reply"]
    assert out[3] is True    # a switch made by the page (after an insert) does not steal focus from the draft


@needs_node
def test_activity_count_matches_the_inner_all_count():
    t = {"notes": [{"at": "2026-12-20T10:00:00Z", "by": "a1", "text": "בדקתי", "kind": None}],
         "events": [{"at": "2026-12-20T09:00:00Z", "type": "created"},
                    {"at": "2026-12-20T09:01:00Z", "type": "analyzed"},
                    {"at": "2026-12-20T09:02:00Z", "type": "analyzed"},
                    {"at": "2026-12-20T09:03:00Z", "type": "analyzed"}]}
    out = run(f"const s = activityStream({json.dumps(t, ensure_ascii=False)});"
              "process.stdout.write(JSON.stringify(s.map((x) => [x.note, x.count])));")
    # newest first; three re-analyses in a row fold into one line
    assert out == [[True, 1], [False, 3], [False, 1]]
    assert run("process.stdout.write(JSON.stringify(activityStream({}).length));") == 0   # no notes, no events
    # activityCard and the tab label both count this same list
    card = re.search(r"function activityCard\(t, refresh\) \{[\s\S]*?\n}\n", APP).group(0)
    assert "const stream = activityStream(t);" in card
    assert "{ activity: activityStream(t).length }" in VIEW_SRC


def test_banners_and_details_stay_outside_the_tabs():
    panels = re.search(r"tabs = ticketTabs\(t\.id, \{([\s\S]*?)\}, \{", VIEW_SRC).group(1)
    for outside in ("complaintBox", "escalation", "clinical_question", "resolutionNotice", "details", "requesterCard"):
        assert outside not in panels, outside
    page = VIEW_SRC[VIEW_SRC.index("mount(root,"):]
    layout = page.index('h("div", { class: "ticket-layout" }')
    for banner in ("complaintBox(t, refresh)", "t.escalation &&", 't.category === "clinical_question"', "resolutionNotice(t, refresh)"):
        assert -1 < page.index(banner) < layout, banner
    assert "requesterCard(t, patch),\n        tabs.nodes" in page
    assert re.search(r'reply: \[ticketCard, answerCard\],\s*activity: \[activityCard\(t, refresh\)\],\s*helpers: \[kbCard, similar, analysisCard\]',
                     panels)


def test_failed_analysis_shows_next_to_the_draft_not_in_a_tab():
    answer_card = re.search(r"const answerCard = [\s\S]*?\n    feedback\);", VIEW_SRC).group(0)
    assert "t.analysis_error && h(\"div\", { class: \"notice warn\" }" in answer_card
    assert "modelNotice()" in answer_card
    analysis = re.search(r"const analysisCard = [\s\S]*?\n\n", VIEW_SRC).group(0)
    assert "modelNotice()" not in analysis and 'class: "notice warn"' not in analysis


def test_inserting_from_the_helpers_tab_jumps_to_the_draft():
    insert = re.search(r"const insert = \(r\) => \{[\s\S]*?\n  \};", VIEW_SRC).group(0)
    assert insert.index("toReply()") < insert.index("answer.focus()")
    similar = re.search(r'const similar = similarCard\([\s\S]*?setCount\("helpers", n\); \}\);', VIEW_SRC).group(0)
    assert similar.index("toReply()") < similar.index("answer.focus()")
    assert 'tabs.setCount("helpers", n)' in similar
    # similarCard reports how many it found, so the tab can show the count
    assert "if (onCount) onCount(d.items.length);" in APP


def test_css_hides_inactive_panels_and_keeps_the_phone_order():
    # .col is display:flex, which would beat the hidden attribute without this rule
    assert ".tab-panel[hidden] { display: none; }" in CSS
    assert 'grid-template-areas: "main details";' in CSS
    assert "area-side" not in CSS and "area-side" not in APP
    phone = next(m for m in re.findall(r"@media \(max-width: 900px\) \{([\s\S]*?)\n\}", CSS) if "ticket-layout" in m)
    assert ".ticket-layout .requester-card { order: 0; }" in phone
    assert ".ticket-layout .area-details { order: 1; }" in phone
    assert ".ticket-layout .area-main > :not(.requester-card) { order: 2; }" in phone


def test_header_shows_the_requester_only_in_the_requester_card():
    # Dec 26: the line under the subject repeated the name and site from the requester card. It keeps only when
    # the ticket came in; the exact time is on its title and in the details panel ("התקבלה").
    head = re.search(r'h\("header", \{ class: "page-head ticket-head" \}[\s\S]*?h\("div", \{ class: "head-buttons" \}',
                     VIEW_SRC).group(0)
    assert "t.requester" not in head and "requester_site" not in head and "פונה לא ידוע" not in head
    assert 'title: fmtTime(t.created_at) }, `התקבלה ${timeAgo(t.created_at)}`' in head
    card = re.search(r"function requesterCard\(t, patch\) \{[\s\S]*?\n}\n", APP).group(0)
    assert 'row("שם", t.requester)' in card and 'row("בית חולים / אתר", t.requester_site)' in card
