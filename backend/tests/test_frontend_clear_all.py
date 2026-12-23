"""Inbox: "ניקוי כל הסינונים" shows as soon as any filter is set from the filter bar (Idan, Dec 23: the button
often did not show at all). Every filter control calls load(), so load() redraws the chips."""
import re

from tests.test_frontend_tabs import APP

INBOX = re.search(r"async function viewInbox[\s\S]*?\n}\n", APP).group(0)


def test_load_redraws_the_chips_first():
    load = re.search(r"async function load\(\) \{([\s\S]*?)\n  \}\n", INBOX).group(1)
    first = [ln.strip() for ln in load.splitlines() if ln.strip() and not ln.strip().startswith("//")][0]
    assert first == "renderChips();"


def test_every_filter_control_goes_through_load():
    # selects, the search box and the sort menu change f and call load(), never a render of their own
    assert INBOX.count("f[key] = e.target.value; load();") == 1
    assert "f.q = e.target.value.trim(); load();" in INBOX and "f.sort = e.target.value; load();" in INBOX


def test_clear_all_counts_every_filter_but_the_sort():
    assert 'Object.entries(INBOX_DEFAULTS).some(([k, v]) => k !== "sort" && (f[k] || "") !== v)' in INBOX


def test_more_filters_count_follows_every_filter_change():
    # Dec 23, same cause: the "(N)" on "עוד מסננים" was drawn once, so a filter picked behind it never changed the count.
    render = re.search(r"function renderChips\(\) \{([\s\S]*?)\n  \}\n", INBOX).group(1)
    assert 'more.textContent = moreLabel();' in render
    assert "moreLabel())," in INBOX and "hiddenOn ? `עוד מסננים (${hiddenOn})`" not in INBOX
    assert 'n ? `עוד מסננים (${n})` : "עוד מסננים"' in INBOX
