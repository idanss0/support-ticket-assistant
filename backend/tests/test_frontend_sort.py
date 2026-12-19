"""Inbox table (Dec 19): headers sit above their columns, and a click on a header sorts by that column,
flipping the order on the next click. Runs sortTickets / colSort / nextColSort from frontend/app.js with Node;
the Node tests are skipped where Node is not installed."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
APP = (FRONTEND / "app.js").read_text(encoding="utf-8")
CSS = (FRONTEND / "style.css").read_text(encoding="utf-8")

# the sort code, from STATUS_ORDER up to the table itself
SORT_SRC = re.search(r"const STATUS_ORDER[\s\S]*?(?=\n// The inbox as a table)", APP).group(0)
PRELUDE = """
const URGENCY_RANK = { critical: 0, high: 1, medium: 2, low: 3 };
const AGENTS = { a1: "דנה כהן", a2: "יוסי מזרחי", a3: "אבי לוי" };
const agentName = (id) => AGENTS[id] || id;
"""

TICKETS = [
    {"id": "T36", "created_at": "2026-12-15T10:00:00Z", "subject": "התמונות לא מגיעות", "urgency": "high", "status": "new", "assigned_to": "a2",
     "updated_at": "2026-12-17T10:00:00Z", "sla": {"next": "response", "left_min": -2880}},
    {"id": "D023", "created_at": "2026-12-14T09:00:00Z", "subject": "איפה מוצאים את המדריך", "urgency": "medium", "status": "open", "assigned_to": "a1",
     "updated_at": "2026-12-17T12:00:00Z", "sla": {"next": "resolution", "left_min": 180}},
    {"id": "T5", "created_at": "2026-12-19T08:00:00Z", "subject": "Export fails", "urgency": None, "status": "pending", "assigned_to": None,
     "updated_at": "2026-12-19T09:00:00Z", "sla": None},
    {"id": "D213", "created_at": "2026-11-30T08:00:00Z", "subject": "השירות ברקע לא עולה", "urgency": "critical", "status": "resolved", "assigned_to": "a3",
     "updated_at": "2026-12-16T08:00:00Z", "sla": {"next": "resolution", "left_min": 30}},
    {"id": "T10", "created_at": "2026-12-18T07:00:00Z", "subject": "בעיה בהתחברות", "urgency": "low", "status": "escalated", "assigned_to": "a2",
     "updated_at": "2026-12-18T08:00:00Z", "sla": {"next": "resolution", "left_min": -39}},
]


def run(expr):
    script = PRELUDE + SORT_SRC + f"\nconst T = {json.dumps(TICKETS, ensure_ascii=False)};\n" \
        f"process.stdout.write(JSON.stringify({expr}));"
    return json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)


def ids(key, dir):
    return run(f'sortTickets(T, "{key}", "{dir}").map((t) => t.id)')


needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")


@needs_node
def test_text_columns_sort_alphabetically_both_ways():
    assert ids("id", "asc") == ["D023", "D213", "T5", "T10", "T36"]          # numeric: T5 before T10
    assert ids("id", "desc") == ["T36", "T10", "T5", "D213", "D023"]
    # Hebrew א to ת; the Hebrew collation puts Hebrew subjects before English ones
    assert ids("subject", "asc") == ["D023", "T10", "D213", "T36", "T5"]
    assert ids("subject", "desc") == ["T5", "T36", "D213", "T10", "D023"]


@needs_node
def test_empty_values_stay_last_in_both_directions():
    assert ids("urgency", "asc") == ["D213", "T36", "D023", "T10", "T5"]      # critical first, unclassified last
    assert ids("urgency", "desc") == ["T10", "D023", "T36", "D213", "T5"]
    assert ids("assigned_to", "asc") == ["D213", "D023", "T36", "T10", "T5"]  # not assigned last
    assert ids("assigned_to", "desc") == ["T36", "T10", "D023", "D213", "T5"]
    # SLA: no running clock (none, or resolved) last; most over first
    assert ids("sla", "asc") == ["T36", "T10", "D023", "T5", "D213"]
    assert ids("sla", "desc") == ["D023", "T10", "T36", "T5", "D213"]


@needs_node
def test_status_and_updated_orders():
    assert ids("status", "asc") == ["T36", "D023", "T5", "T10", "D213"]       # new, open, pending, escalated, resolved
    assert ids("updated", "desc") == ["T5", "T10", "D023", "T36", "D213"]
    assert ids("updated", "asc") == ["D213", "T36", "D023", "T10", "T5"]
    assert ids("created", "desc") == ["T5", "T10", "T36", "D023", "D213"]
    assert ids("created", "asc") == ["D213", "D023", "T36", "T10", "T5"]


@needs_node
def test_equal_values_keep_server_order():
    # T36 and T10 are both Yossi: the one the server sent first stays first in both directions
    asc, desc = ids("assigned_to", "asc"), ids("assigned_to", "desc")
    assert asc.index("T36") < asc.index("T10") and desc.index("T36") < desc.index("T10")


@needs_node
def test_header_clicks_toggle_and_match_the_menu():
    # first click: the column's first order; second click on the same header flips it
    assert run('nextColSort("newest", "subject")') == "col:subject:asc"
    assert run('nextColSort("col:subject:asc", "subject")') == "col:subject:desc"
    assert run('nextColSort("col:subject:desc", "subject")') == "col:subject:asc"
    assert run('nextColSort("col:subject:desc", "id")') == "col:id:asc"
    # orders the menu already names come back as the menu's name, so the menu shows them
    assert run('nextColSort("newest", "urgency")') == "urgency"
    assert run('nextColSort("urgency", "urgency")') == "col:urgency:desc"
    assert run('nextColSort("newest", "updated")') == "updated"
    assert run('nextColSort("updated", "updated")') == "col:updated:asc"
    assert run('nextColSort("col:sla:desc", "sla")') == "sla"
    # and a menu name shows as an arrow on its header
    assert run('colSort("urgency")') == {"key": "urgency", "dir": "asc", "label": "דחיפות"}
    # the menu's default "newest first" is the opened-date column, newest first
    assert run('colSort("newest")') == {"key": "created", "dir": "desc", "label": "נפתחה"}
    assert run('nextColSort("newest", "created")') == "col:created:asc"
    assert run('nextColSort("col:created:asc", "created")') == "newest"
    assert run('colSort("")') is None
    assert run('colSort("col:nope:asc")') is None
    assert run('colSort("col:id:sideways")') is None


def test_header_row_keeps_the_rows_font_size():
    # Column widths are in em: a smaller font on the header row made its columns narrower than the rows' columns,
    # and the labels drifted off their columns. The smaller font belongs on the labels only.
    assert re.search(r"\.trow \{ display: grid; grid-template-columns: [^;]*em", CSS)
    thead = re.search(r"\.trow\.thead \{([^}]*)\}", CSS).group(1)
    assert "font-size" not in thead
    assert '.trow.thead > [role="columnheader"] { font-size: .8rem;' in CSS


def test_headers_are_sort_buttons():
    table = re.search(r"function ticketTable\([\s\S]*?\n}\n", APP).group(0)
    assert 'h("button", { type: "button", class: `sort-btn' in table
    assert '"aria-sort"' in table
    assert "TABLE_COLS.map" in table
    # one cell per column: the header and the rows have the same count, and the grid has that many tracks
    labels = re.findall(r'\{ key: "(\w+)", label: "([^"]+)"', APP)
    assert [k for k, _ in labels] == ["id", "subject", "urgency", "status", "sla", "assigned_to", "created", "updated"]
    assert table.count('role: "cell"') == len(labels)
    tracks = re.search(r"\.trow \{ display: grid; grid-template-columns: ([^;]*);", CSS).group(1)
    assert len(re.findall(r"minmax\([^)]*\)|[\d.]+em", tracks)) == len(labels)
    # sorting runs over every ticket, before the first 100 are cut
    load = re.search(r"async function load\(\) \{[\s\S]*?const shown", APP).group(0)
    assert "sortTickets(items, col.key, col.dir)" in load
