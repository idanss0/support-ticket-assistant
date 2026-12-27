"""Build the knowledge base files the backend and frontend ship with.

Why: Railway builds the backend from backend/ and the frontend from frontend/,
so neither can read data/ at run time. This script turns data/ into files inside
those folders. Run it after any change in data/manuals or data/tickets:

    python scripts/build_kb.py

Outputs:
  backend/app/kb/chunks.json   searchable chunks: one per section, one per table row, with page number
  backend/app/kb/pages.json    full text of every PDF page (for "show page")
  backend/app/kb/docs.json     document list (from data/manuals/catalog.json: language, rag, customer_ok, covers)
  backend/app/kb/seed_tickets.json  the 20 sample tickets, WITHOUT the expected answers (text, fictional requester and agents)
  backend/app/kb/holdout_tickets.json  the held-out test tickets, text only (analyzed only with ANALYZE_HOLDOUT_ON_START=1)
  backend/app/kb/fresh_tickets.json    the fresh set F01-F15, text only (analyzed only with ANALYZE_FRESH_ON_START=1)
  frontend/manuals/*.pdf       copies of the PDFs, so the UI can open a page

Text comes from the markdown source (clean), page numbers from the PDF (what a citation points to).
"""
import json
import re
import shutil
from pathlib import Path

import pypdf

ROOT = Path(__file__).resolve().parent.parent
MANUALS = ROOT / "data" / "manuals"
OUT = ROOT / "backend" / "app" / "kb"
PDF_OUT = ROOT / "frontend" / "manuals"

# every document, with its language and whether the AI answers from it: data/manuals/catalog.json
CATALOG = json.loads((MANUALS / "catalog.json").read_text(encoding="utf-8"))["docs"]


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


def pdf_pages(path: Path) -> list[str]:
    # a generated PDF has a sidecar with each page's text in reading order (pypdf reads Hebrew backwards)
    layout = path.with_suffix(".layout.json")
    if layout.exists():
        return json.loads(layout.read_text(encoding="utf-8"))["pages"]
    pages = []
    for p in pypdf.PdfReader(path).pages:
        lines = p.extract_text().splitlines()
        # drop the running header and the "Page N" line
        lines = [l for l in lines if "FICTIONAL, course project" not in l and not re.fullmatch(r"Page \d+", l.strip())]
        pages.append("\n".join(lines).strip())
    return pages


def md_chunks(md: str):
    """Yield (section, title, text, needles) in document order."""
    section = ""
    body: list[str] = []
    table_header: list[str] | None = None

    def flush():
        text = "\n".join(l for l in body if l.strip()).strip()
        if text and section:
            yield section, section, text, [section, text[:60]]

    for line in md.splitlines():
        if line.startswith("## ") or line.startswith("### "):
            yield from flush()
            body = []
            table_header = None
            section = line.lstrip("#").strip()
            yield section, None, None, [section]  # heading event, for the table of contents
            continue
        if line.startswith("|"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if all(re.fullmatch(r"-+", c) for c in cells):
                continue
            if table_header is None:
                table_header = cells
                continue
            title = f"{cells[0]} {cells[1]}" if len(cells) > 1 else cells[0]
            if re.fullmatch(r"\d+(\.\d+)+", cells[0]):  # version rows: title by the issue text
                title = f"{cells[0]}: {cells[1]}"
            text = ". ".join(f"{h}: {c}" for h, c in zip(table_header, cells))
            yield section, title, text, [f"{cells[0]} {cells[1]}"[:40], cells[1][:40], cells[0]]
            continue
        if not line.startswith("# "):
            body.append(line)
    yield from flush()


def locate(needles: list[str], pages_norm: list[str], cursor: int) -> int:
    for needle in needles:
        n = norm(needle)
        if not n:
            continue
        for i in range(cursor, len(pages_norm)):
            if n in pages_norm[i]:
                return i
    return cursor


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    PDF_OUT.mkdir(parents=True, exist_ok=True)
    chunks, pages_out, docs_out = [], {}, []
    for doc in CATALOG:
        pages = pdf_pages(MANUALS / doc["pdf"])
        pages_norm = [norm(p) for p in pages]
        pages_out[doc["id"]] = pages
        cursor = 0
        sections = []
        for section, title, text, needles in md_chunks((MANUALS / doc["md"]).read_text(encoding="utf-8")):
            cursor = locate(needles, pages_norm, cursor)
            if text is None:
                sections.append({"section": section, "page": cursor + 1})
                continue
            # a long section can run onto the next page: find where its last words are
            tail = re.sub(r"[|*]", " ", text.splitlines()[-1])[-35:]
            end = locate([tail], pages_norm, cursor) if norm(tail) else cursor
            if end > cursor + 1:  # not found nearby: keep the start page only
                end = cursor
            chunks.append({
                "id": f"{doc['id']}-{len(chunks)}",
                "doc_id": doc["id"], "doc": doc["title"], "language": doc["language"],
                "rag": doc["rag"], "customer_ok": doc["customer_ok"],
                "section": section, "title": title, "text": text,
                "page": cursor + 1, "page_end": end + 1,
            })
        docs_out.append({"id": doc["id"], "title": doc["title"], "short_he": doc["short_he"], "key": doc["key"],
                         "language": doc["language"], "kind": doc["kind"], "rag": doc["rag"],
                         "customer_ok": doc["customer_ok"], "covers": doc.get("covers", []),
                         "pages": len(pages), "pdf": f"manuals/{doc['pdf']}", "sections": sections})
        shutil.copyfile(MANUALS / doc["pdf"], PDF_OUT / doc["pdf"])

    tickets = json.loads((ROOT / "data" / "tickets" / "sample_tickets.json").read_text(encoding="utf-8"))
    # no expected answers; the fictional requester and agent details are copied so the inbox isn't blank
    seeds = [{"id": t["id"], "language": t["language"], "text": t["text"], "requester": t.get("requester", {}),
              "opened_by": t.get("opened_by", ""), "assigned_to": t.get("assigned_to", "")} for t in tickets]

    dump = lambda name, obj: (OUT / name).write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    dump("chunks.json", chunks)
    dump("pages.json", pages_out)
    dump("docs.json", docs_out)
    dump("seed_tickets.json", seeds)
    # the held-out test set (written by Idan): text only, never shown in the inbox, only analyzed on request
    holdout_path = ROOT / "data" / "tickets" / "holdout_tickets.json"
    holdout = json.loads(holdout_path.read_text(encoding="utf-8")) if holdout_path.exists() else []
    # the version-aware set (V01-V06) runs with the held-out set, each with its installed version
    version_path = ROOT / "data" / "tickets" / "version_tickets.json"
    holdout += json.loads(version_path.read_text(encoding="utf-8")) if version_path.exists() else []
    dump("holdout_tickets.json", [{"id": t["id"], "language": t["language"], "text": t["text"],
                                   **({"version": t["version"]} if t.get("version") else {})} for t in holdout])
    # the fresh set (F01-F15): text only, analyzed only with ANALYZE_FRESH_ON_START=1, once, on the final version
    fresh_path = ROOT / "data" / "tickets" / "fresh_tickets.json"
    fresh = json.loads(fresh_path.read_text(encoding="utf-8")) if fresh_path.exists() else []
    dump("fresh_tickets.json", [{"id": t["id"], "language": t["language"], "text": t["text"]} for t in fresh])
    print(f"{len(chunks)} chunks, {sum(len(p) for p in pages_out.values())} pages, {len(seeds)} seed tickets, "
          f"{len(holdout)} held-out tickets, {len(fresh)} fresh tickets")


if __name__ == "__main__":
    main()
