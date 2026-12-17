"""Make the PDFs of the documents marked "generated" in data/manuals/catalog.json, from their markdown.

    pip install -r scripts/requirements.txt && python scripts/build_pdfs.py

Why: the knowledge base needs a PDF per document (the UI opens it at the cited page) and the page number of every
section. The two original PDFs (guide, release notes) are never regenerated here, so their page numbers, which the
evaluation sets rely on, never move.

Hebrew: ReportLab has no right-to-left layout, so Hebrew lines are wrapped in logical order and each line is put
in display order with python-bidi before it is drawn. A pdf text extractor would read those lines backwards, so
this script also writes <name>.layout.json next to the PDF: the text of every page in logical order. build_kb.py
takes page text from there instead of from the PDF.

Font for Hebrew: the first that exists of $HEBREW_FONT, DejaVu Sans, Liberation Sans, Arial (Linux, macOS, Windows).
"""
import json
import os
import re
from pathlib import Path

from bidi.algorithm import get_display
from reportlab import rl_config
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import BaseDocTemplate, Flowable, Frame, PageTemplate, Paragraph, Spacer, Table, TableStyle
from xml.sax.saxutils import escape

rl_config.invariant = 1  # same input, same bytes: rebuilding does not change the PDFs in git

ROOT = Path(__file__).resolve().parent.parent
MANUALS = ROOT / "data" / "manuals"
MARGIN = 2 * cm

FONT_CANDIDATES = [
    (os.environ.get("HEBREW_FONT", ""), os.environ.get("HEBREW_FONT_BOLD", "")),
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    ("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
     "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"),
    ("/Library/Fonts/Arial.ttf", "/Library/Fonts/Arial Bold.ttf"),
    ("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/arialbd.ttf"),
]


def register_hebrew_font() -> tuple[str, str]:
    for regular, bold in FONT_CANDIDATES:
        if regular and Path(regular).exists():
            pdfmetrics.registerFont(TTFont("He", regular))
            pdfmetrics.registerFont(TTFont("He-Bold", bold if bold and Path(bold).exists() else regular))
            return "He", "He-Bold"
    raise SystemExit("No font with Hebrew letters found. Set HEBREW_FONT to a .ttf file (for example Arial).")


# ---------------------------------------------------------------- markdown -> blocks

def md_blocks(md: str) -> list[tuple]:
    """("title"|"h2"|"h3"|"p"|"bullet"|"num", text[, marker]) and ("table", rows). Only what our docs use."""
    blocks, table = [], None
    for line in md.splitlines():
        if line.startswith("|"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if all(re.fullmatch(r"-+", c) for c in cells):
                continue
            table = table if table is not None else []
            table.append(cells)
            continue
        if table is not None:
            blocks.append(("table", table))
            table = None
        s = line.rstrip()
        if not s.strip():
            continue
        if s.startswith("# "):
            blocks.append(("title", s[2:].strip()))
        elif s.startswith("## "):
            blocks.append(("h2", s[3:].strip()))
        elif s.startswith("### "):
            blocks.append(("h3", s[4:].strip()))
        elif s.startswith("- "):
            blocks.append(("bullet", s[2:].strip(), "•"))
        elif m := re.match(r"^(\d+)\. (.*)$", s):
            blocks.append(("num", m.group(2).strip(), f"{m.group(1)}."))
        else:
            blocks.append(("p", s.strip()))
    if table is not None:
        blocks.append(("table", table))
    return blocks


# ---------------------------------------------------------------- right-to-left paragraph

# A run of Latin letters and digits ("3.x", "Help > About", "TCP 11112") is wrapped in LRE ... PDF, so the bidi
# algorithm keeps it in one piece: without it "3.x" came out as "x.3".
_LTR_RUN = re.compile(r"[A-Za-z0-9][A-Za-z0-9.\-_/:>@ ]*[A-Za-z0-9]|[A-Za-z0-9]")


def visual(line: str) -> str:
    return get_display(_LTR_RUN.sub(lambda m: "\u202a" + m.group(0) + "\u202c", line), base_dir="R")

def cell_text(cell) -> str:
    """A table cell's text in reading order (reportlab may copy cells when a table splits across pages)."""
    if isinstance(cell, (list, tuple)):
        return " ".join(cell_text(c) for c in cell)
    if getattr(cell, "_logical", ""):
        return cell._logical
    if hasattr(cell, "getPlainText"):
        return cell.getPlainText()
    return str(cell or "")


class RTLPara(Flowable):
    """A right-aligned Hebrew paragraph. Wraps in logical order, draws each line in display order.
    marker ("1.", "•") is drawn at the right edge and the text is indented next to it."""

    def __init__(self, text: str, font: str, size: float, leading: float, marker: str = "",
                 space_before: float = 0, space_after: float = 4, keep_with_next: bool = False,
                 lines: list[str] | None = None):
        super().__init__()
        self.text, self.font, self.size, self.leading = text, font, size, leading
        self.marker, self.space_before, self.space_after = marker, space_before, space_after
        self.keepWithNext = keep_with_next
        self.indent = 16 if marker else 0
        self._lines = lines
        self._logical = (f"{marker} {text}" if marker else text)

    def _wrap_lines(self, width: float) -> list[str]:
        avail = width - self.indent
        lines, cur = [], ""
        # keep a short English run ("Help > Collect diagnostics") on one line
        def glue(m):
            run = m.group(0)
            if pdfmetrics.stringWidth(run, self.font, self.size) > avail * 0.6:
                return run
            return run.replace(" ", "\x00")
        text = _LTR_RUN.sub(glue, self.text)
        for word in text.split(" "):
            word = word.replace("\x00", " ")
            trial = f"{cur} {word}" if cur else word
            if cur and pdfmetrics.stringWidth(trial, self.font, self.size) > avail:
                lines.append(cur)
                cur = word
            else:
                cur = trial
        if cur:
            lines.append(cur)
        return lines

    def wrap(self, avail_width, avail_height):
        self.width = avail_width
        if self._lines is None:
            self._lines = self._wrap_lines(avail_width)
        self.height = len(self._lines) * self.leading
        return self.width, self.height

    def getSpaceBefore(self):
        return self.space_before

    def getSpaceAfter(self):
        return self.space_after

    def split(self, avail_width, avail_height):
        self.wrap(avail_width, avail_height)
        n = int(avail_height // self.leading)
        if n <= 0 or n >= len(self._lines):
            return []
        first = RTLPara(self.text, self.font, self.size, self.leading, self.marker, self.space_before, 0,
                        lines=self._lines[:n])
        rest = RTLPara(self.text, self.font, self.size, self.leading, "", 0, self.space_after,
                       lines=self._lines[n:])
        rest.indent = self.indent
        first._logical = " ".join(([self.marker] if self.marker else []) + self._lines[:n])
        rest._logical = " ".join(self._lines[n:])
        return [first, rest]

    def draw(self):
        c = self.canv
        c.setFont(self.font, self.size)
        y = self.height - self.size
        for i, line in enumerate(self._lines):
            c.drawRightString(self.width - self.indent, y, visual(line))
            if i == 0 and self.marker:
                c.drawRightString(self.width, y, self.marker)
            y -= self.leading


# ---------------------------------------------------------------- document

class Doc(BaseDocTemplate):
    """Records the logical text of every flowable on the page it was drawn on."""

    def __init__(self, path: Path, header: str, **kw):
        super().__init__(str(path), pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN,
                         topMargin=MARGIN, bottomMargin=MARGIN, **kw)
        self.header = header
        self.page_text: list[list[str]] = []
        frame = Frame(MARGIN, MARGIN, A4[0] - 2 * MARGIN, A4[1] - 2 * MARGIN, id="body")
        self.addPageTemplates([PageTemplate(id="page", frames=[frame], onPage=self._decorate)])

    def _decorate(self, canv, doc):
        canv.saveState()
        canv.setFont("Helvetica", 8)
        canv.setFillColor(colors.grey)
        canv.drawString(MARGIN, A4[1] - MARGIN + 14, self.header)
        canv.drawCentredString(A4[0] / 2, MARGIN - 20, f"Page {doc.page}")
        canv.restoreState()

    def afterFlowable(self, flowable):
        text = getattr(flowable, "_logical", "")
        if not text and isinstance(flowable, Table):
            text = "\n".join(" | ".join(cell_text(cell) for cell in row) for row in flowable._cellvalues)
        if text:
            while len(self.page_text) < self.page:
                self.page_text.append([])
            self.page_text[self.page - 1].append(text)


def en_story(blocks) -> list:
    base = ParagraphStyle("body", fontName="Helvetica", fontSize=10, leading=13.5, spaceAfter=4, alignment=TA_LEFT)
    st = {
        "title": ParagraphStyle("title", parent=base, fontName="Helvetica-Bold", fontSize=17, leading=21, spaceAfter=10),
        "h2": ParagraphStyle("h2", parent=base, fontName="Helvetica-Bold", fontSize=13.5, leading=17,
                             spaceBefore=10, spaceAfter=5, keepWithNext=1),
        "h3": ParagraphStyle("h3", parent=base, fontName="Helvetica-Bold", fontSize=11, leading=14,
                             spaceBefore=7, spaceAfter=3, keepWithNext=1),
        "p": base,
        "item": ParagraphStyle("item", parent=base, leftIndent=16, bulletIndent=4, spaceAfter=2),
        "cell": ParagraphStyle("cell", parent=base, fontSize=8.5, leading=11, spaceAfter=0),
        "head": ParagraphStyle("head", parent=base, fontName="Helvetica-Bold", fontSize=8.5, leading=11, spaceAfter=0),
    }
    story = []
    for b in blocks:
        kind, text = b[0], b[1]
        if kind == "table":
            rows = []
            for r, cells in enumerate(text):
                row = []
                for cell in cells:
                    p = Paragraph(escape(cell), st["head" if r == 0 else "cell"])
                    p._logical = cell
                    row.append(p)
                rows.append(row)
            t = Table(rows, repeatRows=1, hAlign="LEFT", colWidths=[(A4[0] - 2 * MARGIN) / len(rows[0])] * len(rows[0]))
            t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                                   ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8edf3")),
                                   ("VALIGN", (0, 0), (-1, -1), "TOP")]))
            story += [t, Spacer(1, 6)]
            continue
        if kind in ("bullet", "num"):
            p = Paragraph(escape(text), st["item"], bulletText=b[2])
            p._logical = f"{b[2]} {text}"
        else:
            p = Paragraph(escape(text), st[kind])
            p._logical = text
        story.append(p)
    return story


def he_story(blocks, font: str, bold: str) -> list:
    story = []
    for b in blocks:
        kind, text = b[0], b[1]
        if kind == "title":
            story.append(RTLPara(text, bold, 16, 21, space_after=10))
        elif kind == "h2":
            story.append(RTLPara(text, bold, 13, 17, space_before=10, space_after=5, keep_with_next=True))
        elif kind == "h3":
            story.append(RTLPara(text, bold, 11, 14, space_before=7, space_after=3, keep_with_next=True))
        elif kind in ("bullet", "num"):
            story.append(RTLPara(text, font, 10.5, 15, marker=b[2], space_after=2))
        elif kind == "p":
            story.append(RTLPara(text, font, 10.5, 15))
        else:
            raise SystemExit("tables are not supported in Hebrew documents")
    return story


def build(doc: dict, fonts: tuple[str, str] | None) -> int:
    md = (MANUALS / doc["md"]).read_text(encoding="utf-8")
    blocks = md_blocks(md)
    number = re.search(r"NCI-AQ-[A-Z0-9.-]*[A-Z0-9]", md)
    header = f"ArteriQ Workstation 4.2 - {number.group(0) if number else doc['id']} - FICTIONAL, course project"
    pdf = Doc(MANUALS / doc["pdf"], header, title=f"{doc['title']} - FICTIONAL, course project",
              author="(anonymous)", creator="scripts/build_pdfs.py")
    pdf.build(he_story(blocks, *fonts) if doc["language"] == "he" else en_story(blocks))
    pages = ["\n".join(t) for t in pdf.page_text]
    layout = {"_about": "Text of every page in logical order, written by scripts/build_pdfs.py.", "pages": pages}
    (MANUALS / doc["pdf"].replace(".pdf", ".layout.json")).write_text(
        json.dumps(layout, ensure_ascii=False, indent=1), encoding="utf-8")
    return len(pages)


def main() -> None:
    catalog = json.loads((MANUALS / "catalog.json").read_text(encoding="utf-8"))["docs"]
    todo = [d for d in catalog if d.get("generated")]
    fonts = register_hebrew_font() if any(d["language"] == "he" for d in todo) else None
    for d in todo:
        print(f"{d['pdf']}: {build(d, fonts)} pages")


if __name__ == "__main__":
    main()
