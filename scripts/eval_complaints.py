"""Score the complaint flag on the labeled set (data/tickets/complaint_tickets.json) with the live model.

  GEMINI_API_KEY=... python scripts/eval_complaints.py [--gap 4] [--out results.json]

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


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gap", type=float, default=4.0, help="seconds between calls (free tier)")
    ap.add_argument("--out")
    args = ap.parse_args()
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        sys.exit("GEMINI_API_KEY is not set")
    from app import phi
    from app.llm import GeminiProvider, ModelError
    from app.rag import Pipeline

    p = Pipeline(GeminiProvider(key))
    cases = json.loads((ROOT / "data" / "tickets" / "complaint_tickets.json").read_text("utf-8"))
    rows, table = [], Counter()
    for i, c in enumerate(cases):
        if i:
            time.sleep(args.gap)
        try:
            got = p.classify(phi.masked(c["text"], c["language"]))["complaint"]
        except ModelError as e:
            got = {"level": "error", "error": str(e)}
        table[(c["level"], got["level"])] += 1
        rows.append({"id": c["id"], "expected": c["level"], "got": got})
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
    if args.out:
        Path(args.out).write_text(json.dumps(rows, ensure_ascii=False, indent=1), "utf-8")
    sys.exit(1 if missed else 0)


if __name__ == "__main__":
    main()
