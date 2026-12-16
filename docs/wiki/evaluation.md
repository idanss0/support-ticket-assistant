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

## Full flow (Gemini), 2026-12-16

Both runs used the deployed dev backend: the 20 seed tickets were analyzed on startup and scored from the backend logs with `scripts/eval.py --from-log`.

### Run 1 (commit 22376e0)

| Metric | Result |
|---|---|
| Category exact | 95% (n=20) |
| Category acceptable | 95% (n=20) |
| Urgency exact | 85% (n=20) |
| Urgency within one level | 95% (n=20) |
| Critical tickets marked critical | 100% (n=2) |
| Retrieval hit@6 | 100% (n=18) |
| Top chunk is on an expected page | 89% (n=18) |
| MRR (first expected page) | 94% (n=18) |
| Expected page recall@6 | 100% (n=18) |
| Answer vs escalate correct | 95% (n=20) |
| Cites an expected page | 94% (n=16) |
| Cited pages that were expected | 91% (n=16) |
| Model errors | 0 |

Problems found by reading the answers, not visible in the metrics:
- T06, T14: Hebrew tickets answered in English.
- T20: Thai and Korean characters inside Hebrew words.
- T16, T18: answer said the ticket was already passed to Tier 2 (our prompt asked it to).
- T04: pointed to "section 5.5" without giving the steps.
- T17 ("does the software read cardiac CT?"): routed as clinical. It is a product question; the manual answers it (only XA, CT rejected with AQ-302, p. 8).

Fixes in e0143de: language rule and a server check that rejects a draft in the wrong script and retries once; "a specialist team will check it" instead of "passed on"; steps instead of section references; a classify rule that "what does the software support" is not clinical.

### Run 2 (commit e0143de, gemini-3.5-flash-lite only, no fallback needed)

| Metric | Result |
|---|---|
| Category exact | 95% (n=20) |
| Category acceptable | 95% (n=20) |
| Urgency exact | 80% (n=20) |
| Urgency within one level | 100% (n=20) |
| Critical tickets marked critical | 100% (n=2) |
| Retrieval hit@6 | 100% (n=18) |
| Top chunk is on an expected page | 94% (n=18) |
| MRR (first expected page) | 96% (n=18) |
| Expected page recall@6 | 100% (n=18) |
| Answer vs escalate correct | 95% (n=20) |
| Cites an expected page | 94% (n=16) |
| Cited pages that were expected | 92% (n=16) |
| Model errors | 0 |

| Ticket | Category (exp) | Urgency (exp) | Status | Expected pages | Retrieved pages | Cited |
|---|---|---|---|---|---|---|
| T01 | performance_crash (performance_crash) | critical (critical) | answered | [14, 16] | [2, 3, 14, 16] | [14] |
| T02 | dicom_images (dicom_images) | high (high) | answered | [8, 14] | [8, 9, 11, 12, 14] | [14] |
| T03 | dicom_images (dicom_images) | high (medium) ✗ | answered | [8, 12] | [4, 8, 12, 14] | [8, 12] |
| T04 | licensing (licensing) | high (high) | answered | [6, 12, 15] | [4, 6, 12, 15] | [15] |
| T05 | licensing (licensing) | low (low) | answered | [4] | [4, 6, 12] | [4] |
| T06 | performance_crash (performance_crash) | medium (medium) | answered | [4, 13] | [4, 5, 13, 14] | [4, 13] |
| T07 | access (access) | high (medium) ✗ | answered | [7, 13] | [7, 13, 15] | [7, 13] |
| T08 | access (access) | high (high) | answered | [13, 15] | [2, 3, 7, 13, 15] | [13, 15] |
| T09 | analysis_reports (analysis_reports) | high (medium) ✗ | answered | [9, 13] | [2, 9, 12, 13, 15] | [9, 13] |
| T10 | clinical_question (clinical_question) | low (low) | clinical | [2] | [2, 3, 9, 15] | [] |
| T11 | dicom_images (dicom_images) | high (medium) ✗ | answered | [4, 13, 14] | [3, 4, 8, 12, 13, 14] | [4, 13, 14] |
| T12 | installation_update (installation_update) | low (low) | answered | [5, 5] | [2, 3, 4, 5] | [5] |
| T13 | analysis_reports (analysis_reports) | critical (critical) | answered | [9, 15, 16] | [9, 13, 14, 15, 16] | [9, 14, 15] |
| T14 | performance_crash (performance_crash) | high (high) | answered | [11, 13] | [4, 11, 12, 13] | [11, 13] |
| T15 | analysis_reports (analysis_reports) | medium (medium) | answered | [4, 13] | [3, 4, 13] | [4, 13] |
| T16 | licensing (licensing) | low (low) | not_in_docs | [12] | [3, 6, 12] | [] |
| T17 | clinical_question (other) ✗ | low (low) | clinical ✗ | [8] | [3, 4, 8, 12] | [] |
| T18 | other (other) | low (low) | not_in_docs | [] | [2, 4, 7, 16] | [] |
| T19 | performance_crash (performance_crash) | medium (medium) | answered | [14] | [4, 6, 9, 11, 14] | [14] |
| T20 | other (other) | low (low) | needs_more_info | [] | [2, 12, 13, 15, 16] | [16] |

What changed: T06, T14 now in Hebrew; T20 clean; T16, T18 say a specialist team will check; T13 opens with continuing the procedure.
Still wrong:
- T17 still classified clinical. Safe failure (it escalates to a physician instead of answering), but wrong. The prompt rule did not move it.
- T04 still says "see section 5.5" and cites only p. 15.
- Urgency: T03, T07, T09, T11 one level too high (expected medium, got high). The model leans high.
- T06 had one Greek letter inside a Hebrew word; the script check now covers Greek too.

### How much to trust this

The 20 tickets were written together with the manual, so their wording is close to the manual's. The keyword baseline alone gets hit@6 on 18/18. Retrieval at 100% here says nothing about real tickets with other wording. The category and routing numbers are more meaningful but n=20, so one ticket is 5 points. A held-out set written without looking at the manual is the next honest test.

### Free tier notes

- Embeddings: each text in a batch counts as one request (about 100 a minute). The first deploy hit 429 and re-embedded everything on each retry. Now: paced at 90 texts a minute, finished batches kept, keyword-only search while embeddings are unavailable.
- gemini-3.5-flash-lite often answered 503 (high demand) in run 1; one ticket took about 3 minutes. Now: on 503/500/504 it switches to gemini-3.1-flash-lite (GEMINI_FALLBACK_MODEL).
- The index lives in memory, and the free Railway plan sleeps the app, so every wake re-embeds 113 chunks. With ANALYZE_SEEDS_ON_START=1 every wake also re-analyzes the 20 tickets (about 40-60 calls).
