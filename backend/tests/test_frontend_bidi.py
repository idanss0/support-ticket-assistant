"""Mixed Hebrew/English text in the RTL UI (Dec 17): bidiDir in frontend/app.js picks each text's direction,
because the browser's dir="auto" goes by the first letter only ("DICOM ותמונות" came out flipped and on the left).
Runs the function itself with Node; skipped where Node is not installed."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
APP = (FRONTEND / "app.js").read_text(encoding="utf-8")
CSS = (FRONTEND / "style.css").read_text(encoding="utf-8")

CASES = {
    "DICOM ותמונות": "rtl",                      # category label: Hebrew wins though it starts in English
    "ArteriQ לא נפתח אחרי עדכון 4.2.1": "rtl",
    "ה-DICOM export נכשל ב-PACS server של בית החולים": "rtl",
    "לא ידועה": "rtl",
    "": "rtl",                                    # empty field follows the page
    "4.2.0": "ltr",                               # version, digits only
    "03-555-1234": "ltr",
    "T01": "ltr",
    "name@hospital.org": "ltr",
    "ArteriQ User and Service Guide": "ltr",
    "Export to PACS fails after upgrade": "ltr",
    "Hi Dana, ArteriQ crashes on launch. תודה": "ltr",
}


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_bidi_dir_cases():
    src = re.search(r"const RTL_LETTERS[\s\S]*?\n}\n", APP).group(0)
    script = src + f"\nconst cases = {json.dumps(list(CASES), ensure_ascii=False)};\n" \
        "process.stdout.write(JSON.stringify(cases.map(bidiDir)));"
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout
    assert dict(zip(CASES, json.loads(out))) == CASES


def test_no_native_dir_auto_left():
    # h() turns dir: "auto" into bidiDir; nothing may set the browser's own dir="auto" behind its back
    assert 'setAttribute("dir", "auto")' not in APP and "dir=\"auto\"" not in (FRONTEND / "index.html").read_text()
    assert 'else if (k === "dir" && v === "auto") continue;' in APP


def test_ltr_items_sit_on_the_right_edge():
    assert '#view [dir="ltr"], #modal-root [dir="ltr"] { text-align: right; }' in CSS
    assert "#view .prose[dir=\"ltr\"]" in CSS


def test_answer_direction_ignores_hebrew_page_chips():
    # An English answer with two "הערות גרסה · עמ' 4" chips came out RTL (".the banner stays" at the line start),
    # because the chips' Hebrew counted toward the paragraph. The answer's direction comes from its own words.
    body = re.search(r"function answerView\([\s\S]*?\n}\n", APP).group(0)
    assert 'dir: "auto"' not in body
    assert "bidiDir(String(text" in body and "CITE_RE.source" in body
    assert 'class: "cite", type: "button", dir: "rtl"' in APP
