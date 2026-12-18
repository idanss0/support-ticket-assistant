"""Score the complaint flag on the labeled set (data/tickets/complaint_tickets.json) with the live model.

  GEMINI_API_KEY=... python scripts/eval_complaints.py [--gap 4] [--out results.json]
  python scripts/eval_complaints.py --from-log logs.txt     score the COMPLAINT_JSON lines a deployed backend
                                                            logged (CLASSIFY_COMPLAINTS_ON_START=1)

Each ticket goes through the triage step only (one model call), with identifiers masked as in the app. The report
gives, per expected level, how many came out at each level, and the primary metric: reportable tickets the flag
missed (level "none"). That number must be 0. Over-flagging is the second metric: tickets expected "none" that got
a flag. The tests (backend/tests/test_complaint_set.py) check the code's half with the expected facts; this checks
the model's half.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

LEVELS = ["none", "possible_complaint", "potentially_reportable"]


def run_live(cases, gap):
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        sys.exit("GEMINI_API_KEY is not set")
    from app import phi
    from app.llm import GeminiProvider, ModelError
    from app.rag import Pipeline

    p = Pipeline(GeminiProvider(key))
    out = []
    for i, c in enumerate(cases):
        if i:
            time.sleep(gap)
        try:
            cls = p.classify(phi.masked(c["text"], c["language"]))
            out.append((c, {"complaint": cls["complaint"], "facts": {k: cls.get(k) for k in FACTS}}))
        except ModelError as e:
            out.append((c, {"error": str(e)}))
    return out


FACTS = ("alleges_deficiency", "clinical_data_affected", "patient_impact", "measurements_may_be_wrong")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gap", type=float, default=4.0, help="seconds between calls (free tier)")
    ap.add_argument("--out")
    ap.add_argument("--from-log")
    ap.add_argument("--set", choices=["tuning", "holdout"], default="tuning",
                    help="tuning: complaint_tickets.json (26); holdout: complaint_holdout.json (8, not used for tuning)")
    args = ap.parse_args()
    name = {"tuning": "complaint_tickets.json", "holdout": "complaint_holdout.json"}[args.set]
    cases = json.loads((ROOT / "data" / "tickets" / name).read_text("utf-8"))
    rows, table = [], Counter()
    if args.from_log:
        got_by_id = {}
        for line in Path(args.from_log).read_text("utf-8").splitlines():
            if "COMPLAINT_JSON " in line:
                rec = json.loads(line.split("COMPLAINT_JSON ", 1)[1])
                got_by_id[rec["id"]] = rec   # the last run wins
        results = [(c, got_by_id.get(c["id"], {"error": "not in the log"})) for c in cases]
    else:
        results = run_live(cases, args.gap)
    for c, rec in results:
        got = rec.get("complaint") or {"level": "error", "error": rec.get("error", "")}
        table[(c["level"], got["level"])] += 1
        rows.append({"id": c["id"], "expected": c["level"], "got": got, "facts": rec.get("facts"),
                     "expected_facts": c["facts"]})
        print(f"{c['id']}  expected {c['level']:<23} got {got['level']}")
    print("\nexpected \\ got".ljust(26) + "".join(f"{g:>24}" for g in LEVELS + ["error"]))
    for e in LEVELS:
        print(e.ljust(26) + "".join(f"{table[(e, g)]:>24}" for g in LEVELS + ["error"]))
    missed = [r["id"] for r in rows if r["expected"] == "potentially_reportable" and r["got"]["level"] in ("none", "error")]
    over = [r["id"] for r in rows if r["expected"] == "none" and r["got"]["level"] not in ("none", "error")]
    flagged = sum(1 for r in rows if r["got"]["level"] in LEVELS[1:])
    print(f"\nreportable missed: {len(missed)} {missed}")
    print(f"flagged although expected none: {len(over)} {over}")
    print(f"flag rate: {flagged}/{len(rows)}")
    print("\nfacts that differ from the label:")
    for r in rows:
        diff = {k: (r["expected_facts"][k], (r["facts"] or {}).get(k)) for k in FACTS
                if r["facts"] and r["expected_facts"][k] != r["facts"].get(k)}
        if diff:
            print(f"  {r['id']}: " + ", ".join(f"{k} expected {a} got {b}" for k, (a, b) in diff.items()))
    if args.out:
        Path(args.out).write_text(json.dumps(rows, ensure_ascii=False, indent=1), "utf-8")
    sys.exit(1 if missed else 0)


if __name__ == "__main__":
    main()
