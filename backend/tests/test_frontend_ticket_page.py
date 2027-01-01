"""Ticket page fixes from the Jan 1 review: the status menu's "Tier 2" opens the escalation dialog, the "who" menus
start only on an active agent, a refresh keeps unsaved edits in the answer box and a close saves them, a late load
never draws over another page, and a failed /meta or /health is asked again by the next view.
Reads frontend/app.js as text and runs small helpers with Node (skipped where Node is not installed)."""
import json
import re
import shutil
import subprocess

import pytest

from tests.test_frontend_tabs import APP, VIEW_SRC

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")

RESOLVE_SRC = re.search(r"function resolveDialog\([\s\S]*?\n}\n", APP).group(0)
ESCALATE_SRC = re.search(r"function escalateDialog\([\s\S]*?\n}\n", APP).group(0)
ACTIVITY_SRC = re.search(r"function activityCard\([\s\S]*?\n}\n", APP).group(0)
ACTIVE_SRC = re.search(r"const activeAgentOr = .*\n", APP).group(0)
META_SRC = re.search(r"const META_PARTS[\s\S]*?(?=\n// On a form that needs the agents)", APP).group(0)


def node(script):
    return json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)


# A. the status menu never sends status "escalated": it opens the escalation dialog, and a cancel puts it back
def test_status_menu_escalated_opens_the_escalation_dialog():
    handler = re.search(r'const statusSelect = h\("select", \{ "aria-label": "סטטוס", onchange: \(e\) => \{([\s\S]*?)\n  \} \}',
                        VIEW_SRC).group(1)
    branches = [ln.strip() for ln in handler.splitlines() if ln.strip().startswith(("if (", "else"))]
    assert branches[0] == 'if (to === "escalated") escalateDialog(t, refresh, back);'
    assert branches[-1] == 'else patch({ status: to }, "נשמר");'


def test_escalation_dialog_cancel_calls_back_but_success_does_not():
    assert "function escalateDialog(t, done, cancelled)" in ESCALATE_SRC
    assert "const close = () => { root.replaceChildren(); if (cancelled) cancelled(); };" in ESCALATE_SRC
    assert 'root.replaceChildren(); toast("הפנייה הועברה לדרג 2"); done();' in ESCALATE_SRC


# B. "closed by" and "written by" start only on an active agent
@needs_node
def test_active_agent_or():
    out = node("const state = { agents: [{ id: 'a1', active: true }, { id: 'a2', active: false }, { id: 'a3' }] };\n"
               + ACTIVE_SRC + "process.stdout.write(JSON.stringify(['a1', 'a2', 'a3', 'zz', '', null].map(activeAgentOr)));")
    assert out == ["a1", "", "a3", "", "", ""]


def test_who_menus_never_default_to_an_inactive_agent():
    assert "const who = keep || activeAgentOr(t.assigned_to || t.opened_by);" in RESOLVE_SRC
    assert "agentOptions(keep)" in RESOLVE_SRC and 'const keep = editing ? t.resolved_by : "";' in RESOLVE_SRC
    assert 'if (!editing && !by.value) { err.textContent = "צריך לבחור מי סגר/ה את הפנייה"' in RESOLVE_SRC
    assert "const who = activeAgentOr(t.assigned_to || t.opened_by);" in ACTIVITY_SRC
    assert "agentOptions()" in ACTIVITY_SRC and "agentOptions(who)" not in ACTIVITY_SRC
    assert 'if (!by.value) { toast("מי כותב/ת את ההערה?", "err")' in ACTIVITY_SRC
    for src in (RESOLVE_SRC, ACTIVITY_SRC):
        assert 'h("option", { value: "", disabled: true, selected: !who }, "בחירת נציג/ה")' in src


# C. a refresh keeps unsaved edits; a close sends them with the same request
def test_refresh_keeps_unsaved_draft():
    assert "async function viewTicket(root, id, keepScroll = false, draft = null)" in VIEW_SRC
    assert 'const unsaved = () => (answer.value !== (t.answer || "") ? answer.value : null);' in VIEW_SRC
    assert "const refresh = () => viewTicket(root, id, true, unsaved());" in VIEW_SRC
    assert "const keptDraft = draft !== null && draft !== answer.value;" in VIEW_SRC
    assert "if (keptDraft) answer.value = draft;" in VIEW_SRC


def test_close_saves_the_unsaved_draft():
    assert "resolveDialog(t, refresh, back, unsaved)" in VIEW_SRC
    assert "resolveDialog(t, refresh, null, unsaved)" in VIEW_SRC
    assert "const draft = unsaved ? unsaved() : null;" in RESOLVE_SRC
    assert "if (draft !== null) body.answer = draft;" in RESOLVE_SRC


# D. every await in viewTicket is followed by the "still on this ticket" check
def test_view_ticket_checks_the_page_after_every_await():
    head = VIEW_SRC[:VIEW_SRC.index("const unsaved")]
    lines = [ln.strip() for ln in head.splitlines()]
    awaits = [i for i, ln in enumerate(lines) if "await " in ln]
    assert len(awaits) == 2
    for i in awaits:
        after = " ".join(lines[i + 1:i + 6])
        assert "stillHere()" in after
    assert "if (stillHere()) root.replaceChildren(errorBox(" in head
    assert "keepScroll &&" not in head


# E. a failed /meta (or /health, /kb/docs) is asked again by the next view
@needs_node
def test_ensure_meta_retries_a_failed_part():
    script = r"""
const state = {};
let metaCalls = 0, healthCalls = 0, failMeta = true;
const loadMeta = () => { metaCalls += 1; if (failMeta) return Promise.reject(new Error("down"));
  state.agents = [{ id: "a1" }]; return Promise.resolve(); };
const api = (p) => p === "/health" ? (healthCalls += 1, Promise.resolve({ model_connected: true })) : Promise.resolve([]);
""" + META_SRC + r"""
(async () => {
  await ensureMeta();
  const first = { failed: state.metaFailed, agents: state.agents || [] };
  failMeta = false;
  await ensureMeta();
  const second = { failed: state.metaFailed, agents: state.agents };
  await ensureMeta();
  process.stdout.write(JSON.stringify({ first, second, metaCalls, healthCalls }));
})();
"""
    out = node(script)
    assert out["first"] == {"failed": True, "agents": []}
    assert out["second"] == {"failed": False, "agents": [{"id": "a1"}]}
    assert out["metaCalls"] == 2          # asked again after the failure, then kept
    assert out["healthCalls"] == 1        # a part that worked is not asked again


def test_views_wait_on_ensure_meta_and_forms_show_the_retry_line():
    assert "metaReady" not in APP
    assert APP.count("await ensureMeta();") == 6
    assert "metaNotice()," in VIEW_SRC
    new = re.search(r"async function viewNew\([\s\S]*?\n}\n", APP).group(0)
    assert "metaNotice()," in new
