# Evaluation

Set: the 20 sample tickets in data/tickets/sample_tickets.json (16 Hebrew, 4 English; 4 not answerable from the
manuals, 1 clinical). Script: scripts/eval.py. Expected answers stay in the script, never in the app.

## Limits of this set (read before quoting numbers)
- The manuals, the tickets and the Hebrew glossary in kb.py were all written in the same session, by the same
  AI. Most tickets also quote the error code or the on-screen text. So retrieval on this set is easy: keyword
  search alone already finds an expected page for all 18 tickets that have one. These numbers say the plumbing
  works, not that retrieval generalizes. A harder held-out set (paraphrases, no error codes, typos) is the next
  step before claiming quality.
- 20 tickets: one ticket is 5 percentage points. Differences of one or two tickets are noise.
- Page-level hit@6 is lenient (6 chunks out of a 22-page corpus). hit@1 and MRR are the stricter views.

## Keyword baseline (BM25, ticket text, no model)

| Metric | Result |
|---|---|
| Retrieval hit@6 | 100% (n=18) |
| Top chunk is on an expected page | 94% (n=18) |
| MRR (first expected page) | 96% (n=18) |
| Expected page recall@6 | 100% (n=18) |
| Model errors | 0 |

| Ticket | Category (exp) | Urgency (exp) | Status | Expected pages | Retrieved pages | Cited |
|---|---|---|---|---|---|---|
| T01 | - (performance_crash) | - (critical) | - | [14, 16] | [3, 5, 14, 16] | [] |
| T02 | - (dicom_images) | - (high) | - | [8, 14] | [4, 8, 9, 11, 14] | [] |
| T03 | - (dicom_images) | - (medium) | - | [8, 12] | [4, 8, 12, 14] | [] |
| T04 | - (licensing) | - (high) | - | [6, 12, 15] | [2, 3, 4, 6, 12, 15] | [] |
| T05 | - (licensing) | - (low) | - | [4] | [3, 4, 6, 12] | [] |
| T06 | - (performance_crash) | - (medium) | - | [4, 13] | [4, 5, 13, 14] | [] |
| T07 | - (access) | - (medium) | - | [7, 13] | [7, 13, 15] | [] |
| T08 | - (access) | - (high) | - | [13, 15] | [2, 3, 7, 13, 15] | [] |
| T09 | - (analysis_reports) | - (medium) | - | [9, 13] | [3, 9, 13, 15] | [] |
| T10 | - (clinical_question) | - (low) | - | [2] | [2, 3, 6, 9, 15] | [] |
| T11 | - (dicom_images) | - (medium) | - | [4, 13, 14] | [3, 4, 8, 13, 14] | [] |
| T12 | - (installation_update) | - (low) | - | [5, 5] | [2, 3, 4, 5] | [] |
| T13 | - (analysis_reports) | - (critical) | - | [9, 15, 16] | [3, 9, 15, 16, 17] | [] |
| T14 | - (performance_crash) | - (high) | - | [11, 13] | [4, 11, 12, 13, 14] | [] |
| T15 | - (analysis_reports) | - (medium) | - | [4, 13] | [3, 4, 5, 9, 12, 13] | [] |
| T16 | - (licensing) | - (low) | - | [12] | [3, 6, 12] | [] |
| T17 | - (other) | - (low) | - | [8] | [3, 4, 8, 11, 12, 14] | [] |
| T18 | - (other) | - (low) | - | [] | [] | [] |
| T19 | - (performance_crash) | - (medium) | - | [14] | [4, 7, 9, 11, 14] | [] |
| T20 | - (other) | - (low) | - | [] | [] | [] |

## Full flow (Gemini)

Not run yet: needs GEMINI_API_KEY on the dev backend. See log.md.
