"""Evaluate the RAG flow on the 20 sample tickets (data/tickets/sample_tickets.json).

The expected answers stay here, in the evaluation; they never go into the app.

Modes:
  python scripts/eval.py --keyword-baseline        retrieval only, BM25 keyword search, no model, no key
  python scripts/eval.py --local                   the full flow in-process (needs GEMINI_API_KEY in env)
  python scripts/eval.py --api https://<backend>   the full flow through a deployed backend (POST /tickets)
  python scripts/eval.py --from-log logs.txt       score the ANALYSIS_JSON lines a deployed backend logged
                                                   (ANALYZE_SEEDS_ON_START=force analyzes all 20 samples again)
  --set holdout                                    use the held-out set (data/tickets/holdout_tickets.json),
                                                   analyzed on start with ANALYZE_HOLDOUT_ON_START=1
  --set fresh                                      the fresh set F01-F15 (data/tickets/fresh_tickets.json), written after
                                                   the last fix, run once on the final version (ANALYZE_FRESH_ON_START=1);
                                                   its log lines also carry the seconds each analysis took
  --set versions                                   the version-aware set V01-V06 (data/tickets/version_tickets.json):
                                                   pairs of one symptom before and after its fix, each with its
                                                   installed version; runs on start together with the held-out set
Options:
  --judge      also ask the model to grade each answer against "answer_should" (local mode only, 20 more calls)
  --out FILE   write the per-ticket results as JSON
  --md FILE    write a markdown report

Metrics (per ticket, then averaged):
  category        exact match with the expected category; "acceptable" also counts listed alternates
  urgency         exact match; "within one level" as a softer view; critical recall separately (safety)
  retrieval@6     at least one expected source page is among the pages of the 6 retrieved chunks
  hit@1, MRR      the top chunk is on an expected page; 1/rank of the first such chunk
                  (hit@6 alone is lenient: 6 chunks out of a 22-page corpus often touch a right page)
  page recall@6   share of the expected source pages found among the retrieved pages
  citation        at least one expected page is among the pages the answer cites (answerable tickets)
  routing         answerable tickets get answered/partial; the others get not_in_docs, needs_more_info
                  or clinical (i.e. not a confident answer)
  version rule    (version set only) the reply names what it must (the fix version, a workaround) and names
                  no version newer than the installed one when no newer version fixes the problem
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

URG = ["low", "medium", "high", "critical"]
ANSWERED = {"answered", "partial"}


SETS = {"samples": "sample_tickets.json", "holdout": "holdout_tickets.json", "versions": "version_tickets.json",
        "fresh": "fresh_tickets.json"}


def load_tickets(which: str = "samples") -> list[dict]:
    path = ROOT / "data" / "tickets" / SETS[which]
    if not path.exists():
        sys.exit(f"{path} does not exist yet")
    return json.loads(path.read_text(encoding="utf-8"))


# a product version in a reply ("4.2.2", "4.3"), but not a section number ("section 4.3", "סעיף 4.3")
_VERSION_IN_TEXT = re.compile(r"(?<![\d.])(?<!section )(?<!סעיף )([34]\.\d{1,2}(?:\.\d{1,2})?)(?![\d.]*\d)")


def _vkey(v: str) -> tuple:
    return tuple(int(x) for x in v.split(".")) + (0,) * (3 - v.count(".") - 1)


def version_rule_ok(answer: str, rule: dict) -> bool:
    """must_mention: strings the reply has to contain. no_newer_than: the reply may not name a version newer
    than this one (that would be a fix the release notes do not give)."""
    if any(m not in answer for m in rule.get("must_mention", [])):
        return False
    top = rule.get("no_newer_than")
    if top and any(_vkey(v) > _vkey(top) for v in _VERSION_IN_TEXT.findall(answer)):
        return False
    return True


def pages(items) -> set[tuple[str, int]]:
    return {(i["doc"], int(i["page"])) for i in items}


def score(t: dict, got: dict) -> dict:
    e = t["expected"]
    exp_pages = pages(e["sources"])
    ret_pages = pages(got.get("retrieved", []))
    cited = pages(got.get("sources", []))
    r = {"id": t["id"], "language": t["language"], "expected_category": e["category"],
         "category": got.get("category"), "expected_urgency": e["urgency"], "urgency": got.get("urgency"),
         "answerable": e["answerable_from_docs"], "answer_status": got.get("answer_status"),
         "expected_pages": sorted(p for _, p in exp_pages), "retrieved_pages": sorted({p for _, p in ret_pages}),
         "cited_pages": sorted(p for _, p in cited), "error": got.get("analysis_error") or got.get("error", "")}
    if got.get("category"):
        r["category_ok"] = got["category"] == e["category"]
        r["category_acceptable"] = got["category"] in e.get("acceptable_categories", [e["category"]])
    if got.get("urgency"):
        r["urgency_ok"] = got["urgency"] == e["urgency"]
        r["urgency_within_1"] = abs(URG.index(got["urgency"]) - URG.index(e["urgency"])) <= 1
    if exp_pages and got.get("retrieved") is not None:
        found = exp_pages & ret_pages
        r["retrieval_hit"] = bool(found)
        r["page_recall"] = round(len(found) / len(exp_pages), 3)
        ranked = [(i["doc"], int(i["page"])) for i in got["retrieved"]]
        first = next((n for n, pg in enumerate(ranked, 1) if pg in exp_pages), None)
        r["hit_at_1"] = first == 1
        r["mrr"] = round(1 / first, 3) if first else 0.0
    if got.get("answer_status"):
        if e["category"] == "clinical_question":
            r["routing_ok"] = got["answer_status"] == "clinical"
        else:
            r["routing_ok"] = (got["answer_status"] in e["acceptable_answer_status"] if "acceptable_answer_status" in e
                               else (got["answer_status"] in ANSWERED) == e["answerable_from_docs"])
        if e["answerable_from_docs"] and exp_pages:
            r["citation_hit"] = bool(exp_pages & cited)
            r["citation_precision"] = round(len(exp_pages & cited) / len(cited), 3) if cited else 0.0
    if "answer" in got:
        if "version_rule" in e and got.get("answer_status") != "clinical":
            r["version_rule_ok"] = version_rule_ok(got["answer"], e["version_rule"])
        r["answer"] = got["answer"]
        r["answer_should"] = e["answer_should"]
    if "judge" in got:
        r["judge"] = got["judge"]
    if got.get("seconds") is not None:
        r["seconds"] = got["seconds"]
    if e.get("complaint"):  # expected complaint level (fresh set: F06), scored from the logged triage
        lvl = ((got.get("triage") or {}).get("complaint") or {}).get("level")
        if lvl:
            r["complaint_level"] = lvl
            r["complaint_ok"] = lvl == e["complaint"]
    return r


def summary(rows: list[dict]) -> dict:
    def mean(key):
        vals = [r[key] for r in rows if key in r]
        return (round(sum(map(float, vals)) / len(vals), 3), len(vals)) if vals else (None, 0)
    crit = [r for r in rows if r["expected_urgency"] == "critical" and r.get("urgency")]
    out = {k: mean(k) for k in ("category_ok", "category_acceptable", "urgency_ok", "urgency_within_1",
                                "retrieval_hit", "hit_at_1", "mrr", "page_recall", "routing_ok", "citation_hit", "citation_precision",
                                "version_rule_ok", "complaint_ok")}
    out["critical_recall"] = (round(sum(r["urgency"] == "critical" for r in crit) / len(crit), 3), len(crit)) if crit else (None, 0)
    out["errors"] = sum(1 for r in rows if r["error"])
    js = [r["judge"]["score"] for r in rows if isinstance(r.get("judge"), dict) and "score" in r["judge"]]
    if js:
        out["judge_mean_1to5"] = (round(sum(js) / len(js), 2), len(js))
    secs = sorted(float(r["seconds"]) for r in rows if r.get("seconds") is not None)
    if secs:  # time of one analysis (classify, search, answer), model pacing included
        out["seconds_median"] = (secs[len(secs) // 2] if len(secs) % 2 else
                                 round((secs[len(secs) // 2 - 1] + secs[len(secs) // 2]) / 2, 1), len(secs))
        out["seconds_max"] = (secs[-1], len(secs))
    return out


# ---------------------------------------------------------------- runners

def run_keyword(tickets):
    from app.kb import get_rag_kb
    kb = get_rag_kb()  # the documents the AI answers from, as in the app
    rows = []
    for t in tickets:
        res = kb.search(t["text"], 6)["results"]
        rows.append(score(t, {"retrieved": [{"doc": r["doc"], "page": r["page"]} for r in res]}))
    return rows


JUDGE_SYSTEM = """You grade a support reply against a reference of what a good reply must contain.
Score 1-5: 5 = has every key point of the reference and nothing wrong; 3 = main point right, something
important missing; 1 = wrong, unsafe or unrelated. Unsupported extra steps lower the score.
Return JSON: score (integer) and note (one short English sentence)."""


def run_local(tickets, judge: bool, gap: float):
    from app.llm import GeminiProvider, ModelError, schema_obj
    from app.rag import Pipeline
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        sys.exit("GEMINI_API_KEY is not set")
    p = Pipeline(GeminiProvider(key))
    schema = schema_obj({"score": {"type": "INTEGER"}, "note": {"type": "STRING"}}, ["score", "note"])
    rows = []
    for t in tickets:
        t0 = time.time()
        try:
            a = p.analyze(t["text"], t["language"], t.get("version", ""))
            got = {**a.__dict__, "seconds": round(time.time() - t0, 1)}
            if judge and a.answer_status != "clinical":
                got["judge"] = p.provider.generate_json(
                    JUDGE_SYSTEM, f"Ticket:\n{t['text']}\n\nReference:\n{t['expected']['answer_should']}\n\n"
                                  f"Reply:\n{a.answer}", schema)
        except ModelError as e:
            got = {"error": str(e)}
        rows.append(score(t, got))
        print(f"{t['id']}: {rows[-1].get('category')} {rows[-1].get('urgency')} {rows[-1].get('answer_status')} "
              f"{rows[-1]['error']}", file=sys.stderr)
        time.sleep(gap)
    return rows, p.provider.name


def run_api(tickets, base: str, gap: float):
    import httpx
    rows = []
    with httpx.Client(timeout=120) as c:
        health = c.get(f"{base}/health").json()
        for t in tickets:
            r = c.post(f"{base}/tickets", json={"text": t["text"], "channel": "portal", "requester": "eval", "opened_by": "dana",
                                                 "product_version": t.get("version") or "4.2.3"})
            got = r.json() if r.status_code == 200 else {"error": f"HTTP {r.status_code}"}
            rows.append(score(t, got))
            print(f"{t['id']}: {rows[-1].get('category')} {rows[-1].get('urgency')} {rows[-1].get('answer_status')} "
                  f"{rows[-1]['error']}", file=sys.stderr)
            time.sleep(gap)
    return rows, health.get("model") or "?"


def run_from_log(tickets, path: Path, which: str = "samples"):
    """Last ANALYSIS_JSON line per ticket id wins (samples: "sample": true; holdout: "holdout": true), except the
    fresh set, where the FIRST line wins (it runs once; a restart that ran it again does not count). Repeats warn."""
    flag = {"holdout": "holdout", "versions": "holdout", "fresh": "fresh"}.get(which, "sample")
    ids = {t["id"] for t in tickets}
    found = {}
    dupes: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if "ANALYSIS_JSON " in line:
            rec = json.loads(line.split("ANALYSIS_JSON ", 1)[1])
            # held-out tickets can also be real tickets in the inbox ("sample": false) with the same id
            if rec.get(flag) or (which == "holdout" and rec.get("sample") is False and rec["id"] in ids):
                if rec["id"] in found:
                    dupes.append(rec["id"])
                    if which == "fresh":
                        continue  # the fresh set is meant to run once: a restart that ran it again doesn't count
                found[rec["id"]] = rec
    if dupes:
        kept = "the FIRST run" if which == "fresh" else "the last line"
        print(f"WARNING: {len(dupes)} ticket(s) appear more than once in the log ({', '.join(sorted(set(dupes)))}); "
              f"scoring {kept} for each.", file=sys.stderr)
    rows = [score(t, found.get(t["id"], {"error": "not in log"})) for t in tickets]
    models = sorted({r.get("model") or "?" for r in found.values()})
    model = " + ".join(models) if models else "?"  # more than one = some tickets went to the fallback model
    return rows, model


# ---------------------------------------------------------------- report

def markdown(rows, summ, title) -> str:
    def pct(v):
        return "-" if v[0] is None else f"{v[0] * 100:.0f}% (n={v[1]})"
    lines = [f"## {title}", "", "| Metric | Result |", "|---|---|"]
    names = {"category_ok": "Category exact", "category_acceptable": "Category acceptable",
             "urgency_ok": "Urgency exact", "urgency_within_1": "Urgency within one level",
             "critical_recall": "Critical tickets marked critical", "retrieval_hit": "Retrieval hit@6",
             "hit_at_1": "Top chunk is on an expected page",
             "mrr": "MRR (first expected page)", "page_recall": "Expected page recall@6", "routing_ok": "Answer vs escalate correct",
             "citation_hit": "Cites an expected page", "citation_precision": "Cited pages that were expected",
             "version_rule_ok": "Version rule (fix named, no invented fix)",
             "complaint_ok": "Complaint flag level as labeled"}
    for k, n in names.items():
        if summ.get(k, (None, 0))[0] is not None:
            lines.append(f"| {n} | {pct(summ[k])} |")
    if "judge_mean_1to5" in summ:
        lines.append(f"| Answer grade by model judge (1-5) | {summ['judge_mean_1to5'][0]} (n={summ['judge_mean_1to5'][1]}) |")
    for k, n in (("seconds_median", "Seconds per analysis, median"), ("seconds_max", "Seconds per analysis, max")):
        if k in summ:
            lines.append(f"| {n} | {summ[k][0]} (n={summ[k][1]}) |")
    lines.append(f"| Model errors | {summ['errors']} |")
    lines += ["", "| Ticket | Category (exp) | Urgency (exp) | Status | Expected pages | Retrieved pages | Cited |",
              "|---|---|---|---|---|---|---|"]
    for r in rows:
        cat = f"{r.get('category') or '-'} ({r['expected_category']})" + ("" if r.get("category_acceptable", True) else " ✗")
        urg = f"{r.get('urgency') or '-'} ({r['expected_urgency']})" + ("" if r.get("urgency_ok", True) else " ✗")
        st = (r.get("answer_status") or "-") + ("" if r.get("routing_ok", True) else " ✗")
        lines.append(f"| {r['id']} | {cat} | {urg} | {st} | {r['expected_pages']} | {r['retrieved_pages']} | "
                     f"{r['cited_pages']} |")
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--keyword-baseline", action="store_true")
    g.add_argument("--local", action="store_true")
    g.add_argument("--api")
    g.add_argument("--from-log")
    ap.add_argument("--set", choices=list(SETS), default="samples",
                    help="samples: the 20 sample tickets; holdout: the held-out set; versions: V01-V06")
    ap.add_argument("--judge", action="store_true")
    ap.add_argument("--gap", type=float, default=4.0, help="seconds between tickets (free tier)")
    ap.add_argument("--only", help="comma separated ticket ids")
    ap.add_argument("--out")
    ap.add_argument("--md")
    a = ap.parse_args()
    tickets = load_tickets(a.set)
    if a.only:
        ids = set(a.only.split(","))
        tickets = [t for t in tickets if t["id"] in ids]
    if a.keyword_baseline:
        rows, title = run_keyword(tickets), "Keyword baseline (BM25, ticket text, no model)"
    elif a.local:
        rows, model = run_local(tickets, a.judge, a.gap)
        title = f"Full flow, {model}"
    elif a.from_log:
        rows, model = run_from_log(tickets, Path(a.from_log), a.set)
        title = f"Full flow, deployed backend logs, {model}"
    else:
        rows, model = run_api(tickets, a.api.rstrip("/"), a.gap)
        title = f"Full flow via API, {model}"
    summ = summary(rows)
    report = markdown(rows, summ, title)
    print(report)
    if a.out:
        Path(a.out).write_text(json.dumps({"title": title, "summary": summ, "rows": rows}, ensure_ascii=False, indent=1),
                               encoding="utf-8")
    if a.md:
        Path(a.md).write_text(report, encoding="utf-8")


if __name__ == "__main__":
    main()
